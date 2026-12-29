"""The environment of a test: the assistant declares commands on an item, and only a click of the user on the page runs one.

The page sends ids and a hash, never a command. Everything started here is in a process group of its own, and only those
groups are ever stopped: never by port, never by name. Nothing of a run is written to disk except that it runs."""
import contextlib
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import unicodedata

import config
import system

ID = re.compile(r"[A-Za-z0-9][\w-]{0,39}", re.A)
NET = re.compile(r"[\\/]{2}")  # a folder or program on another computer
CMD = re.compile(r'["&|<>^%!]')  # Windows gives these a meaning in the arguments of a .cmd file
SERVICES, ACTIONS, ARGS, LONG = 6, 5, 40, 500
KEEP, LINES, WIDE, GRACE = 8000, 20, 300, 2
NOTE = config.STATE / ".services"  # what runs now, by id only. What is still here at the next start was not stopped by flncli
TURN, LOCK = threading.Lock(), threading.RLock()  # one start or stop at a time; and nobody signals a process that was just reaped
RUNS, LOST, CUT = {}, set(), set()  # {(item, service, action): run}, those that a crash left behind, and those that a restart of flncli stopped
closed = False
ESC = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x9b[0-?]*[ -/]*[@-~]|\x1b[\]PX^_][^\x07\x1b\n]*(?:\x07|\x1b\\)?|\x1b.?")
NAME = r"(?:token|secret|passw(?:or)?d|passphrase|pwd|api[_-]?key|private[_-]?key|credentials?)"
QUOTED = r"""\\".*?(?:\\"|$)|"(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?"""  # up to its closing quote, or to the end of the line
HIDE = [(re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----.*?(?:-----END [A-Z ]*-----|\Z)", re.S), "***"),
        (re.compile(r"\A.*-----END [A-Z ]*PRIVATE KEY(?: BLOCK)?-----", re.S), "***"),  # its first lines were cut off
        (re.compile(rf"""((?:authorization|cookie)[\w-]*\\?["']?\s*[:=]\s*)(?:{QUOTED}|[^\n]+)""", re.I | re.M), r"\1***"),  # the whole line: the word before the secret can be any
        (re.compile(rf"""({NAME}[\w-]*\\?["']?\s*[:=]\s*)(?:(?:bearer|basic)\s+)?(?:{QUOTED}|[^\s,;]+)""", re.I | re.M), r"\1***"),
        (re.compile(rf"""((?<![\w-])--?[\w-]{{0,40}}?{NAME}[\w-]*[ \t]+)(?:{QUOTED}|\S+)""", re.I | re.M), r"\1***"),
        (re.compile(r"\b(bearer|basic)\s+[\w.~+/=-]{8,}", re.I), r"\1 ***"), (re.compile(r"://[^/\s@]+@"), "://***@"),
        (re.compile(r"\b(?:gh[pousr]_|github_pat_|glpat-|xox[a-z]-|sk-|AKIA|eyJ)[\w.-]{8,}"), "***")]


# characters that show nothing although Python calls them printable, and those that only change the sign before them
BLANK = re.compile("[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2800\u3164\ufe00-\ufe0f\uffa0\ufffc\U0001d159\U000e0100-\U000e01ef]")
_EMOJI = "\u00a9\u00ae\u203c\u2049\u2122\u2139\u2190-\u21ff\u2300-\u27bf\u2900-\u297f\u2b00-\u2bff\u3030\u303d\u3297\u3299\U0001f000-\U0001faff"
_HAN = "\u3400-\u9fff\uf900-\ufaff\U00020000-\U0003ffff"
# what they are for: joined and coloured emoji, keycaps, flags of regions, and the written form of a Japanese name
GOOD = re.compile(f"\r\n|(?<=[{_EMOJI}\ufe0f])\u200d(?=[{_EMOJI}])|(?<=[{_EMOJI}])[\ufe0e\ufe0f]|(?<=[0-9#*])\ufe0f(?=\u20e3)|(?<=[{_HAN}])[\ufe00-\ufe0f\U000e0100-\U000e01ef]"
                  "|(?<=\U0001f3f4)[\U000e0030-\U000e0039\U000e0061-\U000e007a]{1,6}\U000e007f")


def unseen(text):
    """The first character that nobody can see or that turns the text around, such as "U+202E", or "". New lines, tabs and wide spaces are fine."""
    new = re.compile(f"[{_EMOJI}]")  # an emoji may be newer than this Python
    return next((f"U+{ord(x):04X}" for x in GOOD.sub("", text) if BLANK.match(x) or not (x.isprintable() or x in "\n\t" or unicodedata.category(x) == "Zs" or new.match(x))), "")


def _shown(text):
    """A link can lead to a folder with any name."""
    return "".join(x if x.isprintable() and not BLANK.match(x) else f"\\u{ord(x):04x}" for x in text)


def wrong(x):
    """What is wrong with the field `services`, or "". Everything the user reads before a click must be one line of visible text."""
    line = lambda t, n: isinstance(t, str) and bool(t.strip()) and len(t) <= n and t.isprintable() and not unseen(t)
    listed = lambda xs, n: isinstance(xs, list) and 0 < len(xs) <= n and all(isinstance(i, dict) and isinstance(i.get("id"), str) and ID.fullmatch(i["id"]) for i in xs) and len({i["id"] for i in xs}) == len(xs)
    if x == []:
        return ""
    if not listed(x, SERVICES):
        return f"services must be a list of at most {SERVICES} objects, each with its own id (letters, digits, - and _)"
    for s in x:
        name, port = f"service {s['id']}: ", s.get("port", 1)
        if odd := set(s) - {"id", "label", "dir", "port", "actions"}:
            return name + f"unknown field {', '.join(sorted(map(repr, odd)))}"
        if not line(s.get("label"), 60):
            return name + "label must be one line of at most 60 characters"
        if not line(s.get("dir"), LONG) or not os.path.isabs(s["dir"]) or NET.match(s["dir"]):
            return name + "dir must be the full path of a folder on this computer"
        if type(port) is not int or not 0 < port < 65536:
            return name + "port must be a number from 1 to 65535"
        if not listed(s.get("actions"), ACTIONS):
            return name + f"actions must be a list of 1 to {ACTIONS} objects, each with its own id (letters, digits, - and _)"
        for a in s["actions"]:
            name, run = f"service {s['id']}, action {a['id']}: ", a.get("run")
            if set(a) != {"id", "label", "run"}:
                return name + "it needs exactly id, label and run"
            if not line(a["label"], 60):
                return name + "label must be one line of at most 60 characters"
            if not isinstance(run, list) or not 0 < len(run) <= ARGS or not all(isinstance(i, str) and len(i) <= LONG and i.isprintable() and not BLANK.search(i) for i in run) or not run[0].strip() or NET.match(run[0]):
                return name + f'run must be a list such as ["npm", "run", "mock"], never one text: at most {ARGS} parts, each one line of at most {LONG} characters'
    return ""


def _find(c, sid, aid):
    s = next((s for s in c.get("services") or [] if s["id"] == sid), {})
    return s, next((a for a in s.get("actions") or [] if a["id"] == aid), None)


def _command(key, s, a):
    """(folder, arguments, hash) of what a click runs now: links are followed, so a link that points elsewhere later gives another hash."""
    folder, first = os.path.realpath(s["dir"]), a["run"][0]
    path = os.path.join(folder, first) if re.search(r"[\\/]" if system.WINDOWS else "/", first) else first
    args = [shutil.which(path) or path, *a["run"][1:]]
    return folder, args, hashlib.sha256(json.dumps([key, s["id"], a["id"], folder, args, os.path.realpath(args[0])]).encode()).hexdigest()[:32]


def _answers(port):
    with contextlib.suppress(OSError), socket.create_connection(("localhost", port), timeout=0.3):
        return True
    return False


def clean(raw):
    """The last lines of an output as plain text. Escape codes and invisible characters go, and what looks like a secret is hidden."""
    text = ESC.sub("", raw.decode("utf-8", "replace")).replace("\r\n", "\n").replace("\r", "\n").replace("\t", "  ")
    if len(raw) >= KEEP:  # the first line was cut, so a secret in it would not be seen as one
        text = text.partition("\n")[2]
    text = "".join(x for x in text if x == "\n" or x.isprintable())
    for find, put in HIDE:
        text = find.sub(put, text)
    return "\n".join([x[:WIDE] for x in text.split("\n") if x.strip()][-LINES:])


def view(c):
    """`services` of one item as the page shows them: the exact command, its hash and the real state."""
    out = []
    for s in (c.get("services") or []) if c.get("stage") != "done" else []:
        row = {"id": s["id"], "label": s["label"], "dir": _shown(os.path.realpath(s["dir"])), "actions": []}
        if s.get("port"):
            row.update(port=s["port"], answers=_answers(s["port"]))
        for a in s["actions"]:
            id_, (_, args, mark) = (c["key"], s["id"], a["id"]), _command(c["key"], s, a)
            r = RUNS.get(id_)
            state = _state(r) if r else "unknown" if id_ in LOST else "cut" if id_ in CUT else ""
            row["actions"].append({"id": a["id"], "label": a["label"], "cmd": _shown(subprocess.list2cmdline(args) if system.WINDOWS else shlex.join(args)), "hash": mark, "state": state,
                                   **({"at": r["at"]} if r else {}), **({"code": r["code"], "out": clean(r["out"])} if state == "failed" else {})})
        out.append(row)
    return out


def _state(r):
    return "running" if not _over(r) else "stopped" if r["stopped"] else "failed" if r["code"] else "ended"


def _signal(r, hard=False):
    """To the group of this run only. Its first process is not reaped yet, so its number can't belong to anybody else."""
    with LOCK, contextlib.suppress(ProcessLookupError, PermissionError):
        if r["code"] is None and system.WINDOWS:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(r["p"].pid)], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        elif r["code"] is None:
            os.killpg(r["p"].pid, signal.SIGKILL if hard else signal.SIGTERM)


def _over(r):
    """Did it end? Then what it left in its group ends too: nobody would know about it any more."""
    with LOCK:
        if r["code"] is None:
            if hasattr(os, "waitid"):  # look without reaping, so the group is still ours when it gets the signal
                if os.waitid(os.P_PID, r["p"].pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is None:
                    return False
                _signal(r, hard=True)
                r["code"] = r["p"].wait()
            elif r["p"].poll() is None:
                return False
            else:
                _signal(r, hard=True) if not system.WINDOWS else None
                r["code"] = r["p"].returncode
            _note()
        return True


def _end(runs):
    """Ask, wait a moment, then force."""
    runs = [r for r in runs if not _over(r)]
    for hard in (False, True):
        for r in runs:
            r["stopped"] = True
            _signal(r, hard)
        end = time.monotonic() + GRACE
        while (runs := [r for r in runs if not _over(r)]) and time.monotonic() < end:
            time.sleep(0.05)
    return not runs


def _note():
    with LOCK, contextlib.suppress(OSError):  # with a full disk the processes must still be watched and stopped
        system.save(NOTE, json.dumps(sorted([*LOST, *(k for k, r in RUNS.items() if r["code"] is None), *((*k, "cut") for k in CUT)])))


def _read(r):
    """Only the end of the output is kept, in memory: it may hold secrets, and it must not fill the disk."""
    with contextlib.suppress(OSError, ValueError), r["p"].stdout as f:
        while part := f.read(65536):
            r["out"] = (r["out"] + part)[-KEEP:]


def _watch(r, still):
    n = gone = 0
    while not _over(r):
        time.sleep(0.2)
        n += 1
        if n % 5 == 0:
            gone = 0 if still() else gone + 1  # twice, because a file that is being replaced can't be read for a moment
        if gone > 1:
            _end([r])


def run(key, item, sid, aid, mark):
    """Start one action, or start it again. What the same service ran before is stopped first. `item` reads the saved item: the command comes from there and from nowhere else."""
    with TURN:
        c = item()
        s, a = _find(c, sid, aid)
        if not a or c.get("stage") == "done":
            raise ValueError("this command is not there any more")
        folder, args, now = _command(key, s, a)
        if not isinstance(mark, str) or mark != now:
            raise ValueError("this command changed. Read it again")
        if closed:
            raise ValueError("flncli is stopping")
        if not os.path.isdir(folder):
            raise ValueError("the folder of this command is not there")
        if system.WINDOWS and args[0].lower().endswith((".cmd", ".bat")) and any(map(CMD.search, args[1:])):
            raise ValueError("Windows would read signs in this command as another command")
        id_, was = (key, sid, aid), (s["dir"], a["run"])
        if not _end([r for k, r in RUNS.items() if k[:2] == id_[:2]]):  # a service does one thing at a time, so "mock off" replaces "mock on"
            raise ValueError("the old one does not stop")

        def still():
            """It runs only as long as the item is open and shows exactly this command."""
            c = item()
            s, a = _find(c, sid, aid)
            return c.get("stage") != "done" and bool(a) and (s["dir"], a["run"]) == was
        try:
            p = system.background(args, subprocess.PIPE, stderr=subprocess.STDOUT, cwd=folder, bufsize=0)
        except OSError as e:
            raise ValueError(f"it did not start: {e.strerror}") from None
        with LOCK:
            r = RUNS[id_] = {"p": p, "at": time.time(), "code": None, "out": b"", "stopped": False}
            LOST.discard(id_)
            CUT.difference_update({k for k in CUT if k[:2] == id_[:2]})
            _note()
        threading.Thread(target=_read, args=(r,), daemon=True).start()
        threading.Thread(target=_watch, args=(r, still), daemon=True).start()


def stop(key, sid, aid):
    with TURN:
        r = RUNS.get((key, sid, aid))
        if not r:
            raise ValueError("flncli did not start this, so it does not stop it")
        if not _end([r]):
            raise ValueError("the old one does not stop")


def begin():
    """The page starts. What the last one left running is not known: a number of a process may belong to somebody else by now."""
    with contextlib.suppress(OSError, ValueError, TypeError):
        for x in json.loads(NOTE.read_text()):
            LOST.add(tuple(x)) if len(x) == 3 else CUT.add(tuple(x[:3])) if x[3:] == ["cut"] else None
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # so `end` also runs when the computer shuts down


def end():
    """The page stops, and with it everything it started."""
    global closed
    closed = True
    with TURN:
        cut = [k for k, r in RUNS.items() if not _over(r)]
        _end(list(RUNS.values()))
        with LOCK:
            CUT.update(k for k in cut if RUNS[k]["code"] is not None)
            _note()
