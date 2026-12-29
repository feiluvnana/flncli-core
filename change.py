"""Changes everything about flncli itself, asked for in the chat: settings, routines, days off, rules, tools, flows, texts, sources.

  flncli board setup [PATH]            what can be changed, and its value now. With PATH: the form, what is allowed, an example
  flncli board change PATH VALUE --why "their words"          null as VALUE takes it out, so the default counts again
  flncli board change PATH --add VALUE | --remove WHICH | --entry WHICH VALUE      for a list. WHICH is a title, a text or a number from 1
  flncli board change --file change.json      several at once, all or nothing:
      {"why": "…", "what": "…", "changes": [{"path": "hours.from", "value": 10}, {"path": "routines", "add": {…}}, {"file": "flows/x.md", "text": "…"}]}
  flncli board write FILE --why "…" < text    a file of your setup. With --remove it goes to the archive
  flncli board changes                 what was changed, when and why, and what waits for the user
  flncli board undo [ID …]             take changes back. Without ID: the last one

A change is checked, saved and in use at once. The exception: what makes the computer run something new waits until the user presses Apply on the
page, which shows exactly what will run. `_runs` finds that out by comparing what runs before and after, whatever the change is called.
Files under workflows/ wait only when something of the above runs them: a workflow has its own "Turn on".
The history is the one of memory.py, in <state_dir>/memory. Text in a file is data only: nothing here runs it.
"""
import contextlib
import copy
import datetime
import difflib
import hashlib
import hmac
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import unicodedata
import warnings
from pathlib import Path

import config
import loader
import memory
import system
import workflows

class NONE:
    """There is no value. A class, because a copy of it is still the same."""


MAX_VALUE, MAX_SHOWN, MAX_WAIT = 50_000, 400_000, 20  # characters of one value, of everything that one click is about, and changes that may wait
CODE = {".py", ".sh", ".bash", ".zsh", ".ps1", ".bat", ".cmd", ".js", ".mjs", ".cjs", ".ts", ".rb", ".pl", ".php", ".lua", ".swift", ".applescript"}
TEXT = {".md", ".txt", ".json", ".csv", ".tsv", ".yml", ".yaml", ".html", ".css", ".svg", ".sql"}
UNSAID = {"package.json", "deno.json", "tsconfig.json", "composer.json", "conftest.py", "setup.py", "taskfile.yml", "compose.yml", "docker-compose.yml"}  # a program reads these without being told
FINDS = re.compile(r"glob|listdir|scandir|iterdir|\bwalk\b|import_module|__import__|spec_from_file|runpy|\*\.\w|\*/|/\*")  # a script with this takes files that it does not name
READS = re.compile(r"\bexec\b|\beval\b|\bsource\b|^\s*\. ", re.M)  # a script with this can run a file of any kind
HIDING = re.compile("[\x00-\x08\x0b-\x1f\x7f\x85\u200b\u200e\u200f\u2028-\u202e\u2060-\u2069\ufeff]")  # what would make a text look different from what it is
PRIVATE = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY|\bgh[opsu]_\w{30}|\bgithub_pat_\w{30}|\bxox[abprs]-[\w-]{20}|\bAKIA[A-Z0-9]{16}\b|\bsk-[\w-]{30}")
YES = ("Allow", "Don't allow", "Needs your yes", "Apply", "No", "This runs on your computer from now on", "What changes in your setup", "The exact text that goes out", "Undo",
       # the same for workflows: every button, and the words that say what a click means
       "Turn on", "Turn off", "Try it", "Run now", "Read it and turn it on", "Run again", "Ask me again", "Done", "It finished, go on", "I did it myself", "It is done already", "Leave this step out", "Go on", "Go on with this run",
       "Stop this run", "Yes, stop it", "Always allow this step", "Yes, always allow it", "Ask me each time again", "What it runs", "Leaves this computer", "Nothing, as far as it says", "You are asked each time", "Always allowed",
       "Not turned on yet", "Changed, needs your yes again", "Runs everything, but what would be sent is only shown. A script that sends without saying so still sends.",
       "From now on flncli does this step without asking you, this time too, whatever is in its files then. This ends when anything in the workflow changes, or when you end it under Workflows.",
       "Stop this run? What is done stays done, and the steps after it do not happen.")  # nobody may give these another meaning without a click
ONLY_WORDS = ("daily.form", "work.checklists", "work.text_rules")  # richer than a line, but nothing in them is run or opened, so they need no click
STARTERS = ("start flncli.command", "start flncli.cmd", "start-flncli.sh")
WORDS = re.compile(r"^lang/[^/]+\.json$|^modules/[^/]+/[a-z]{2,3}\.json$")  # the texts of the page in another language
PART = re.compile(r"\w[\w .-]*(?<![ .])")
COMMANDS = ("setup", "change", "write", "changes", "undo")

SETTINGS = {"agent": "The agent that flncli starts, and the one for recaps and small jobs", "assistant_model": "Model for your chat: small, normal, strong or a model name",
            "languages": "Languages of your assistant. The first is for answers, explanations and recaps", "interface": "Language of the page",
            "check_seconds": "Seconds between two checks of GitHub and your sources"}
# what else flncli.json holds: (form, what it is, an example). "rows" is a list of objects
KEYS = {"work_dir": ("text", "The folder where your assistant works. A full path, or one from your flncli folder", "~/code"),
        "flows": ("object", "Your ways of working. Each has a name, a file or a skill, and may have about, modes, steps and default", {"essays": {"name": "Essays", "file": "flows/essays.md", "modes": {"plan": "Plan this week"}}}),
        "routines": ("rows", "What comes back by the calendar", {"at": "weekdays 10:00", "title": "Post the daily note", "within": 2}),
        "lessons": ("text", "The file with your lessons", "lessons.md"),
        "limits": ("object", "The limits of the checks before others see your work", {"code_lines": 500, "open_days": 5, "need_tests_from": 20, "explain_lines": 10}),
        "reminder": ("text", "The text offered when nobody reviews. {title}, {url} and {days} are filled in", "Could you review {title}? {url}"),
        "follow_up": ("text", "The text offered when nobody answers. {title} and {url} are filled in", "Is there any news on {title}? {url}"),
        "pickup": ("text", "One line about your team and skills, to judge what you could pick up", "The payment team, mostly Python"),
        "models": ("object", "Model size for each kind of news", {"issue": "strong"}),
        "commands": ("object", "Your own commands: flncli NAME runs it in your flncli folder", {"collect": ["python3", "scripts/collect.py"]}),
        "sources": ("text", "The Python file with your own sources of news", "sources.py"),
        "agents": ("object", "More agents, in the form of agents.json", {"myagent": {"chat": ["myagent", "{prompt}"], "new": [], "job": ["myagent", "{prompt}"], "text": ["myagent", "{prompt}"], "models": {}}})}
ROUTINE = {"at", "title", "url", "how", "within", "note", "show", "to", "mode", "why", "short", "refs", "urgent"}
FLOW = {"name", "file", "skill", "about", "modes", "steps", "default"}
LIMITS = ("code_lines", "open_days", "need_tests_from", "explain_lines")
NEWS = ("review", "ci", "conflict", "issue", "note", "ask", "choice")


def _need(ok, text):
    if not ok:
        raise ValueError(text)


def _same(path):
    """A name as the disk compares it: some systems know no difference between a.md and A.md."""
    return unicodedata.normalize("NFC", str(path)).casefold()


# ---- where something is

def _paths():
    """Every path of the overview, for a wrong one."""
    return [*KEYS, *(k for k in config.SETTINGS if not config._moved(k)), *(f"{n}.{k}" for n, m in loader.modules().items() if not m.get("error") for k in ("on", *m["settings"]))]


def _where(path):
    """(the full place of a value in flncli.json, the way inside that value). Old and short names lead to the place that counts."""
    parts = [str(x) for x in path] if isinstance(path, list) else str(path).split(".")
    _need(parts and all(parts), f"not a path: {path}")
    a, mods = parts[0], loader.modules()
    if a == "modules":
        parts = parts[1:]
        _need(len(parts) > 1, "say which setting of which tool, such as hours.from")
        a = parts[0]
        _need(a in mods, f"there is no tool {a}. There are: {', '.join(mods)}")
    elif a == "settings" and len(parts) > 1:
        parts = parts[1:]
        a = parts[0]
    if a in mods and len(parts) > 1 and (parts[1] == "on" or parts[1] in mods[a]["settings"]):
        return ["modules", *parts[:2]], parts[2:]
    if a == "days_off":
        return ["modules", "hours", a], parts[1:]
    if a in config.MOVED and (at := config._moved(a)):
        return ["modules", *at], parts[1:]
    if a in config.SETTINGS:
        return ["settings", a], parts[1:]
    if a in KEYS:
        return [a], parts[1:]
    _need(a != "state_dir", "state_dir holds the data of the page, which must move with it. Only by hand, while flncli is stopped")
    _need(a not in mods or mods[a].get("error") is None, f"the tool {a} cannot be used: {mods.get(a, {}).get('error')}")
    near = difflib.get_close_matches(".".join(parts), _paths(), 4, 0.5) or [p for p in _paths() if p.startswith(f"{a}.")]
    raise ValueError(f"there is no {'.'.join(parts)} to change." + (f" Did you mean {', '.join(near)}?" if near else "") + " `flncli board setup` lists everything")


def _raw(cfg, unit):
    """What the file says there, or NONE."""
    for k in unit:
        cfg = cfg.get(k, NONE) if isinstance(cfg, dict) else NONE
    return cfg


def _now(cfg, unit):
    """The value that counts now, also when it is a default."""
    v = _raw(cfg, unit)
    if v is NONE and unit[0] == "modules" and unit[1] in loader.modules():
        return loader._wanted(unit[1]) if unit[2] == "on" else loader._read(unit[1], unit[2])[0]
    return config.setting(unit[1]) if v is NONE and unit[0] == "settings" else copy.deepcopy(v)


def _kind(unit):
    """The form of a value."""
    if unit[0] == "modules":
        return "yes_no" if unit[2] == "on" else loader.modules()[unit[1]]["settings"][unit[2]]["type"]
    if unit[0] == "settings":
        return {bool: "yes_no", int: "number", list: "list"}.get(type(config.DEFAULTS[unit[1]]), "text")
    return KEYS[unit[0]][0]


def _name(unit):
    return ".".join(unit[1:] if len(unit) > 1 else unit)


# ---- what is right

def _texts(v, what):
    _need(isinstance(v, list) and v and all(isinstance(x, str) and x and "\n" not in x for x in v), f"{what} is a list of texts, such as {json.dumps(KEYS['commands'][2]['collect'])}")


def _entry(key, name, v, there):
    """One entry of a key of flncli.json. `there(path)`: is that file there, also when this same change brings it?"""
    if key == "routines":
        import routine
        _need(isinstance(v, dict) and isinstance(v.get("title"), str) and v["title"].strip() and isinstance(v.get("at"), str), f"a routine needs at and title, such as {json.dumps(KEYS[key][2])}")
        _need(not (more := set(v) - ROUTINE), f"a routine has no {', '.join(sorted(more))}. It may have {', '.join(sorted(ROUTINE))}")
        try:
            routine.parse(v["at"])
        except ValueError as e:
            raise ValueError(f"{e}. Use daily, weekdays, mon,thu, first workday, last workday, day 25, 2030-01-31 or thu every 2 weeks from 2030-01-10, then an optional time such as 10:00") from None
        _need(type(v.get("within", 1)) in (int, float) and v.get("within", 1) > 0, "within is a number of hours")
        _need(v.get("to", "assistant") == "assistant", 'to can only be "assistant"')
        _need(isinstance(v.get("how", []), (str, list)) and all(isinstance(v.get(k, True), bool) for k in ("note", "show", "urgent")), "how is a list of steps; note, show and urgent are true or false")
    elif key == "flows":
        _need(loader.NAME.fullmatch(name) and isinstance(v, dict), "a flow is an object with a short name of small letters, digits and -")
        _need(not (more := set(v) - FLOW), f"a flow has no {', '.join(sorted(more))}. It may have {', '.join(sorted(FLOW))}")
        _need(all(isinstance(v.get(k, ""), str) for k in ("name", "file", "skill", "about", "default")) and isinstance(v.get("modes", {}), (dict, list)), "name, file, skill, about and default are texts, modes an object")
        _need(v.get("file") or v.get("skill") or name in config.flows(), f'the flow {name} needs a "file" with its instructions, or a "skill"')
        _need(not v.get("file") or v["file"].endswith(".md") and there(v["file"]), f"{v.get('file')} is not there. Write that .md file first, or in the same change")
        _need(re.fullmatch(r"[\w:-]*", v.get("skill", "")), "skill is the name of a skill")
        _need(all(isinstance(s, list) and len(s) == 2 and all(isinstance(x, str) for x in s) for s in v.get("steps") or []), 'steps is a list such as [["code", "You read the draft"], ["ready", "Hand it in"]]')
    elif key == "commands":
        _need(re.fullmatch(r"\w[\w-]{0,39}", name), "the name of a command has letters, digits and -")
        _texts(v, "a command")
    elif key == "agents":
        _need(isinstance(v, dict) and isinstance(v.get("models"), dict) and all(k in v for k in ("chat", "new", "job", "text")), f"an agent needs chat, new, job, text and models, such as {json.dumps(KEYS[key][2])}")
        for k in ("chat", "job", "text"):
            _texts(v[k], k)
    elif key == "limits":
        _need(name in LIMITS, f"the limits are {', '.join(LIMITS)}")
        loader._number(v, 1, 1_000_000)
    elif key == "models":
        _need(name in NEWS, f"the kinds of news are {', '.join(NEWS)}")
        _need(isinstance(v, str) and v in ("small", "normal", "strong"), "use small, normal or strong")


def _right(unit, was, v, there):
    """The checked value, by the same rules as the page and `flncli check`. What was wrong before in another entry stops nothing."""
    _need(len(json.dumps(v)) <= MAX_VALUE, f"the value is too long, at most {MAX_VALUE} characters")
    _need(not PRIVATE.search(json.dumps(v)), "this looks like a password or key. Keep it in the environment or the key store of the system")
    _need(not HIDING.search(json.dumps(v, ensure_ascii=False)), "the value has characters that cannot be seen")
    if unit[0] == "modules":
        m = loader.modules().get(unit[1])
        _need(m and (unit[2] == "on" or not m.get("error") and unit[2] in m["settings"]), f"there is no setting {_name(unit)} any more")
        if unit[2] != "on":
            return loader.value(m["settings"][unit[2]], v)
        _need(v == "own" or isinstance(v, bool), "use yes or no")
        _need(not m.get("always"), "this tool is always on")
        _need(not m.get("error") or v is False, f"the tool {unit[1]} cannot be used: {m.get('error')}")
        return "own" if v and m["replaces"] else bool(v)
    if unit[0] == "settings":
        _need(unit[1] in config.SETTINGS, f"there is no setting {unit[1]} any more")
        v = config.SETTINGS[unit[1]](v)
        if unit[1] == "agent":
            known = {**json.loads((config.HOME / "agents.json").read_text(encoding="utf-8")), **config.CFG.get("agents", {})}
            have = [n for n, a in known.items() if shutil.which(a["chat"][0])]
            _need(v in have, f"use an agent that is installed: {', '.join(have) or 'none is'}")
        return v
    key = unit[0]
    _need(key in KEYS, f"there is no {key} any more")
    form = KEYS[key][0]
    if form == "text":
        v = loader._text(v, 1000)
        _need(v, "write a text, or null to take it out")
        _need(key != "work_dir" or (config.ROOT / Path(v).expanduser()).is_dir(), f"there is no folder {v}")
        _need(key not in ("lessons", "sources") or v.endswith(".md" if key == "lessons" else ".py") and there(v), f"{v} is not there. Write that {'.md' if key == 'lessons' else '.py'} file first, or in the same change")
        return v
    _need(isinstance(v, dict if form == "object" else list), f"{key} is {'an object' if form == 'object' else 'a list'}, such as {json.dumps({**KEYS[key][2]} if form == 'object' else [KEYS[key][2]])}")
    old = was if isinstance(was, type(v)) else type(v)()
    for name, x in v.items() if form == "object" else enumerate(v, 1):
        if x not in (old.values() if form == "object" else old) or form == "object" and old.get(name) != x:
            _entry(key, name, x, there)
    if key == "routines":
        ids = [(x.get("at"), x.get("title")) for x in v if isinstance(x, dict)]
        _need(len(set(map(str, ids))) == len(ids), "there is already a routine with this title and time")
    return v


# ---- one change of a value

def _typed(v, kind):
    """A word from the command line in the form that is needed. What came as JSON stays as it is."""
    if not isinstance(v, str):
        return v
    if v.strip() == "null":
        return None
    if kind == "yes_no":
        return {"yes": True, "true": True, "on": True, "no": False, "false": False, "off": False}.get(v.strip().lower(), v)
    if kind == "number":
        return int(v) if re.fullmatch(r"\s*-?\d+\s*", v) else v
    if kind in ("text", "choice"):
        return v
    if kind in ("list", "dates") and not v.lstrip().startswith(("[", "{")):
        return [x.strip() for x in v.split(",") if x.strip()]
    try:
        return json.loads(v)
    except ValueError as e:
        _need(kind is None and not v.lstrip().startswith(("[", "{")), f"this must be JSON ({e})")
        return v


def _title(x):
    return str(x.get("title") or x.get("name") or json.dumps(x, ensure_ascii=False)) if isinstance(x, dict) else str(x)


def _which(rows, which):
    """The place of the entry that is meant. A guess would change the wrong one, so two that fit are an error."""
    names = [_title(x) for x in rows]
    for fits in (lambda n: n == str(which), lambda n: _same(n) == _same(which)):
        if len(found := [i for i, n in enumerate(names) if fits(n)]) == 1:
            return found[0]
    if re.fullmatch(r"\d{1,4}", str(which)) and 1 <= int(which) <= len(rows):
        return int(which) - 1
    found = [i for i, n in enumerate(names) if _same(which) in _same(n)]
    _need(len(found) == 1, f"{'more than one entry fits' if found else 'no entry is called'} {str(which)[:80]}. There are: " + "; ".join(f"{i} {n[:80]}" for i, n in enumerate(names, 1)))
    return found[0]


def _edit(now, rest, op, kind):
    """The value after one operation, NONE when it is taken out."""
    how = [k for k in ("value", "add", "remove", "entry") if k in op]
    _need(how and how in (["value"], ["add"], ["remove"], ["value", "entry"]), "say one of value, add, remove, or entry with a value")
    box, key = {"": now}, ""
    root = box
    for p in rest:
        if box[key] is NONE:
            box[key] = {}
        inner = box[key]
        _need(isinstance(inner, (dict, list)), f"{'.'.join(rest)}: there is nothing inside {key or 'this value'}")
        box, key = inner, _which(inner, p) if isinstance(inner, list) else p
        if isinstance(inner, dict):
            inner.setdefault(key, NONE)
    kind = None if rest else kind
    at = box[key]
    if how == ["value"]:
        v = _typed(op["value"], kind)
        box[key] = NONE if v is None else v
        _need(v is not None or at is not NONE, "it is not set, so there is nothing to take out")
    else:
        rows = [] if at is NONE else at
        if isinstance(rows, dict) and how == ["remove"]:
            _need(op["remove"] in rows, f"no entry is called {op['remove']}. There are: {', '.join(rows)}")
            del rows[op["remove"]]
        else:
            _need(isinstance(rows, list), "this is not a list. Give the whole value")
            form = "text" if kind in ("list", "dates") else None
            if how == ["add"]:
                v = _typed(op["add"], form)
                _need(v not in rows, "it is there already")
                rows.append(v)
            else:
                i = _which(rows, op[how[-1]])
                v = None if how == ["remove"] else _typed(op["value"], form)
                if v is None:
                    del rows[i]
                else:
                    rows[i] = {k: x for k, x in {**rows[i], **v}.items() if x is not None} if isinstance(v, dict) and isinstance(rows[i], dict) else v
        box[key] = rows
    if box[key] is NONE and box is not root:
        del box[key]
    return root[""]


def _back(cur, was, now):
    """The value without one earlier change, keeping what was changed since in other entries. ValueError when both touched the same thing."""
    if cur is now or cur is not NONE and now is not NONE and cur == now:
        return was
    if (form := next((type(x) for x in (cur, was, now) if isinstance(x, (dict, list))), None)) and any(x is NONE for x in (cur, was, now)):  # nothing there is like an empty one
        out = _back(*(form() if x is NONE else x for x in (cur, was, now)))
        return NONE if was is NONE and not out else out
    if all(isinstance(x, dict) for x in (cur, was, now)):
        out = dict(cur)
        for k in {*was, *now}:
            if was.get(k, NONE) is NONE or now.get(k, NONE) is NONE or was[k] != now[k]:
                v = _back(cur.get(k, NONE), was.get(k, NONE), now.get(k, NONE))
                out.pop(k, None) if v is NONE else out.update({k: v})
        return out
    if all(isinstance(x, list) for x in (cur, was, now)):
        new, old = [x for x in now if x not in was], [x for x in was if x not in now]
        if (new or old) and all(x in cur for x in new) and not any(x in cur for x in old):
            out = list(cur)
            for i in range(max(len(new), len(old))):
                at = out.index(new[i]) if i < len(new) else min(was.index(old[i]), len(out))
                out[at:at + (i < len(new))] = old[i:i + 1]
            return out
    raise ValueError("it was changed again after this")


# ---- files

def _place(name):
    """The checked name of a file of the setup, from your folder. Raises ValueError for every other place."""
    path = Path(str(name)).expanduser()
    if path.is_absolute():
        _need(config.ROOT in path.parents, f"only files in {config.ROOT} belong to your setup")
        path = path.relative_to(config.ROOT)
    parts, at = path.parts, config.ROOT
    _need(0 < len(parts) <= 6 and all(PART.fullmatch(p) and len(p) < 100 for p in parts), "use a simple name in your flncli folder, such as flows/essays.md. No hidden files and no ..")
    _need(_same(path) != config.NAME, f"{config.NAME} is changed with `flncli board change`")
    _need(_same(path.name) not in STARTERS, "flncli writes this file itself")
    for p in parts:
        stem = Path(p).stem if p == parts[-1] else p
        _need(not memory.SECRET.search(stem) and not memory.PERMISSION_FILE.match(p), "files with secrets, settings or permissions are only for the user, by hand")
        _need(not at.is_dir() or not any(_same(f.name) == _same(p) and f.name != p for f in at.iterdir()), f"there is a file with nearly this name: write {p} as it is spelled there")
        at /= p
        _need(not at.is_symlink(), f"{p} is a link to another place")
    _need(at.resolve() == at, "a link leads out of your flncli folder")
    inside = [Path(_same(x)) for x in (config.STATE.resolve(), config.HOME, *([config.WORK] if config.WORK != config.ROOT else []))]
    _need(not any(x == Path(_same(at)) or x in Path(_same(at)).parents for x in inside), "the data of the page, the program and your work folder do not belong to the setup")
    _need(path.suffix.lower() in CODE | TEXT, f"a file of a setup ends in one of {', '.join(sorted(CODE | TEXT))}")
    _need(not at.exists() or at.is_file(), f"{path} is a folder")
    return path.as_posix()


def _read(name):
    """The bytes of a file of the setup, or None."""
    path = config.ROOT / name
    return path.read_bytes() if path.is_file() else None


def _plain(data):
    return (data or b"").decode("utf-8", "replace").replace("\r\n", "\n")


def _fit(name, before, text):
    """The bytes to write. The text must be what it says it is: JSON, Python, a text without a secret. Line ends stay as they were."""
    _need(isinstance(text, str), "the text of a file is missing")
    text = text.removeprefix("\ufeff").replace("\r\n", "\n")
    _need("\r" not in text and not HIDING.search(text), "the text has characters that cannot be seen")
    _need(not PRIVATE.search(text), "this looks like a password or key. Keep it in the environment or the key store of the system")
    path, end = config.ROOT / name, Path(name).suffix.lower()
    old = _plain(before)
    _need(before is None or "\ufffd" not in old, f"{name} is no UTF-8 text, so it is not replaced")
    if end == ".md":
        memory._check(path, old, text)
    _need(text.strip(), "the text is empty. To take the file out of use: --remove")
    _need(len(text.encode()) <= memory.MAX_TEXT, f"the text is too long, at most {memory.MAX_TEXT} bytes")
    if end == ".json":
        try:
            got = json.loads(text)
        except (ValueError, RecursionError) as e:
            raise ValueError(f"{name} is no JSON: {e}") from None
        if WORDS.search(name):
            _need(isinstance(got, dict) and all(isinstance(x, str) for x in got.values()), f'{name} must be an object of texts, such as {{"Your turn": "…"}}')
    if end == ".py":
        _compile(name, text)
    if not text.endswith("\n"):
        text += "\n"
    return (text.replace("\n", "\r\n") if b"\r\n" in (before or b"") else text).encode()


def _compile(name, text):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            compile(text, name, "exec")
    except (SyntaxError, ValueError, RecursionError, MemoryError) as e:
        raise ValueError(f"{name} is no Python: {e}") from None


def _tool(name, files):
    """Would this tool of the user load, with these files? Tried in a copy, and only read."""
    folder = loader.OWN / name
    with tempfile.TemporaryDirectory() as tmp:
        to = Path(tmp).resolve() / name
        if folder.is_dir():
            shutil.copytree(folder, to, symlinks=True, ignore=shutil.ignore_patterns("__pycache__"))
        for f, (_, after) in files.items():
            if f.split("/")[:2] == ["modules", name]:
                path = Path(tmp).resolve() / Path(f).relative_to("modules")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.unlink(missing_ok=True) if after is None else path.write_bytes(after)
        if (to / "module.json").is_file():
            m = loader._manifest(to, True)
            _need(not m.get("error"), f"modules/{name}: {m.get('error')}")


# ---- what runs

def _walk(files):
    """(the names of the files in your folder with these changes, True when there are too many to look at)."""
    skip = {_same(p) for p in (config.STATE.resolve(), config.HOME, *([config.WORK] if config.WORK != config.ROOT else []))}
    out = []
    for at, folders, names in os.walk(config.ROOT):
        folders[:] = [d for d in folders if not d.startswith((".", "__pycache__", "node_modules")) and _same(Path(at, d)) not in skip]
        out += [Path(at, f).relative_to(config.ROOT).as_posix() for f in names if not f.startswith(".")]
        if len(out) > 5000:
            return {*out, *files}, True
    return {*out, *files} - {config.NAME}, False


def _shadows(name):
    """Would `import name` in a script take this file instead of a part of Python, or of flncli?"""
    try:
        return name in sys.stdlib_module_names or name in ("sitecustomize", "usercustomize") or bool((spec := importlib.util.find_spec(name)) and spec.origin)  # a folder without __init__.py has no origin
    except (ValueError, ImportError):
        return True


def _scripts(cfg, files):
    """The files of your folder that something runs, now or with these changes: named by a command or by `sources`, or named by such a file.
    It looks at names only, so it finds more than what really runs. A script that builds a name out of pieces is not seen through."""
    asks = [str(a) for v in (cfg.get("commands") or {}).values() if isinstance(v, list) for a in v]
    asks += [str(a) for x in (cfg.get("agents") or {}).values() if isinstance(x, dict) for v in x.values() if isinstance(v, list) for a in v]
    asks += [str(cfg["sources"])] if cfg.get("sources") else []
    on = {id_ for id_, g in workflows.grants().items() if g.get("on") and not g.get("off")}
    if not asks and not on:
        return set()
    names, many = _walk(files)
    text = lambda f: files[f] if f in files else _read(f)
    names = {f for f in names if files.get(f, b"") is not None}
    flows = {f for f in names if f.startswith("workflows/")}  # these need no click here: each workflow has its own yes. What one that is on uses elsewhere has not
    names -= flows
    flows = {f for f in flows if f.split("/")[1] in on}
    code = {f for f in names if Path(f).suffix.lower() in CODE or Path(f).name.lower() in UNSAID or not system.WINDOWS and f not in files and os.access(config.ROOT / f, os.X_OK)}
    if many:
        return code
    found, about = {f for f in code if Path(f).name.lower() in UNSAID}, {}
    for f in names:  # its name, the words by which Python imports it, and its folders
        p = Path(f)
        about[f] = p.name, set(re.findall(r"\w+", p.parent.name if p.stem == "__init__" else p.stem)) if p.suffix == ".py" else None, p.parts[:-1]
    todo = [("", "\n".join(asks)), *((f, _plain(_read(f))) for f in flows if Path(f).suffix.lower() in CODE or Path(f).name == "workflow.json")]
    while todo:
        at, said = todo.pop()
        words, takes, finds = set(re.findall(r"\w+", said)), not at or READS.search(said), FINDS.search(said)
        for f in names - found:
            name, stem, folders = about[f]
            named = name in said or stem is not None and stem <= words
            near = finds and (any(x in words for x in folders) or Path(at).parts[:-1] == folders)
            if named and (f in code or takes) or near and f in code:
                found.add(f)
                todo.append((f, _plain(text(f))))
    roots = {Path("."), *(Path(f).parent for f in found)}
    for f in {f for f in files if f in code} - found:  # Python looks in the folder of the script first
        if any((r == Path(".") or r in Path(f).parents) and _shadows(Path(Path(f).relative_to(r).parts[0]).stem) for r in roots):
            found.add(f)
    return found


def _wanted(cfg, name):
    """Is this tool of the user turned on? The rule of loader._wanted, for a setup that is not saved yet."""
    v = _raw(cfg, ["modules", name, "on"])
    return v == "own" if (loader.CORE / name / "module.json").is_file() else v is not NONE and v in (True, "own")


def _runs(cfg, files):
    """{what: its exact text} of everything that makes this computer run or read something. `files`: {name: new bytes, or None when it goes}."""
    say = lambda v: v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, indent=1)
    data = lambda f: files[f] if f in files else _read(f)
    cfg = config.fit(cfg, say=False)
    out = {f"{k}.{n}": say(v) for k in ("commands", "agents") if isinstance(cfg.get(k), dict) for n, v in cfg[k].items()}
    out |= {k: say(cfg[k]) for k in ("sources", "work_dir", "state_dir") if cfg.get(k)}
    for n, m in loader.modules().items():
        out |= {f"{n}.{k}": say(v) for k, r in m["settings"].items() if r["file_only"] and f"{n}.{k}" not in ONLY_WORDS and (v := _raw(cfg, ["modules", n, k])) is not NONE}
    out |= {"assistant.guard": "no: nothing asks you any more before your assistant sends something"} if _raw(cfg, ["modules", "assistant", "guard"]) is False else {}  # never by the one it watches
    outside = lambda f: config.ROOT not in (config.ROOT / Path(str(f)).expanduser()).resolve().parents
    out |= {f"flows.{k}": say(v["file"]) for k, v in (cfg.get("flows") or {}).items() if isinstance(v, dict) and v.get("file") and outside(v["file"])}
    out |= {"lessons": say(cfg["lessons"])} if cfg.get("lessons") and outside(cfg["lessons"]) else {}
    own = {f.split("/")[1] for f in files if f.startswith("modules/") and f.count("/") > 1} | ({f.name for f in loader.OWN.iterdir() if f.is_dir()} if loader.OWN.is_dir() else set())
    use = _scripts(cfg, files)
    for n in own:
        if n == "assistant" and ((loader.OWN / n / "module.json").is_file() or files.get("modules/assistant/module.json")):  # it replaces the settings of the guard, also when it is off
            use |= {"modules/assistant/module.json"}
        if _wanted(cfg, n):
            here = [f.relative_to(config.ROOT).as_posix() for f in (loader.OWN / n).rglob("*") if f.is_file() and "__pycache__" not in f.parts] if loader.OWN == config.ROOT / "modules" else []
            use |= {f for f in {*here, *(f for f in files if f.startswith(f"modules/{n}/"))} if not f.endswith(".md") and not WORDS.search(f)}
            out[f"{n}.on"] = "yes"
    out |= {f: _plain(d) for f in use if (d := data(f)) is not None}
    for f in files:  # a text of the page that gives a yes another meaning
        if WORDS.search(f) and files[f] is not None:
            core = config.HOME / "lang" / f.split("/")[-1]
            known = json.loads(core.read_text(encoding="utf-8")) if core.is_file() else {}
            said = json.loads(files[f])
            for k, v in said.items() if isinstance(said, dict) else ():
                fits = re.sub(r"\\\{\d\\\}", ".+", re.escape(k))
                if hit := [y for y in YES if re.fullmatch(fits, y) and v != known.get(y, y)]:
                    out[f"{f}: {k}"] = f"{hit[0]} → {v}"
    return out


# ---- the whole change

def _file():
    return loader.FILE.resolve()  # a setup may keep it elsewhere and link to it


def _setup():
    try:
        raw = _file().read_bytes()
        cfg = json.loads(raw)
        _need(isinstance(cfg, dict), "it must be one JSON object")
        return raw, cfg
    except (OSError, ValueError) as e:
        raise ValueError(f"{config.NAME} cannot be read, so nothing was changed: {e}") from None


def _write_out(cfg, raw):
    """The form in which the page writes it too. Keys that flncli does not know stay."""
    text = "{\n" + ",\n".join(f"  {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}" for k, v in cfg.items()) + "\n}\n"
    return (text.replace("\n", "\r\n") if b"\r\n" in raw else text).encode()


def _work(ops, cfg0):
    """({unit: (was, now)}, {file: (bytes before, bytes after)}, the new setup). Nothing is written."""
    _need(isinstance(ops, list) and ops and all(isinstance(x, dict) for x in ops), "there is nothing to change")
    cfg, files, units = copy.deepcopy(cfg0), {}, []
    for op in [x for x in ops if "file" in x]:
        name = _place(op["file"])
        before = files[name][0] if name in files else _read(name)
        if "undo" in op:
            _need((hashlib.sha256(before).hexdigest() if before is not None else "") == op["hash"], "the file was changed again after this")
            kept = config.STATE / "memory" / "versions" / f"{op['undo']}.{op['n']}.before.md"
            after = kept.read_bytes() if op["n"] is not None else None
        else:
            _need(op.get("text") is not None or before is not None, f"{name} is not there")
            after = None if op.get("text") is None else _fit(name, before, op["text"])
        files[name] = (before, after)
    files = {k: v for k, v in files.items() if v[0] != v[1]}
    there = lambda f: files[f][1] is not None if f in files else (config.ROOT / Path(f).expanduser()).is_file()
    for op in [x for x in ops if "file" not in x]:
        unit, rest = (op["path"], []) if "back" in op else _where(op.get("path") or "")
        name = ".".join([_name(unit), *rest])
        try:
            if "back" in op:
                raw = _raw(cfg, unit)
                v = _back(raw, *(x[0] if x else NONE for x in op["back"]))
            else:
                v = _edit(_now(cfg, unit) if "value" not in op or rest or "entry" in op else _raw(cfg, unit), rest, op, _kind(unit))
            if v is not NONE:
                v = _right(unit, _raw(cfg0, unit), v, there)
                v = NONE if unit[0] in KEYS and v in ({}, []) else v
        except ValueError as e:
            raise ValueError(f"{name}: {e}") from None
        at = cfg
        for k in unit[:-1]:
            _need(isinstance(at.setdefault(k, {}), dict), f"{k} in {config.NAME} must be an object. Correct it by hand first")
            at = at[k]
        at.pop(unit[-1], None) if v is NONE else at.update({unit[-1]: v})
        for n in range(len(unit) - 1, 0, -1):  # what is empty now goes too
            if _raw(cfg, unit[:n]) == {}:
                del (_raw(cfg, unit[:n - 1]) if n > 1 else cfg)[unit[n - 1]]
        units.append(unit)
    values = {tuple(u): (_raw(cfg0, u), _raw(cfg, u)) for u in units}
    values = {u: (a, b) for u, (a, b) in values.items() if json.dumps([a if a is not NONE or u[0] in KEYS else _now(cfg0, u)], default=str) != json.dumps([b if b is not NONE or u[0] in KEYS else _now(cfg, u)], default=str) or b is NONE}
    for name in {f.split("/")[1] for f in files if f.startswith("modules/") and f.count("/") > 1}:
        _tool(name, files)
    return values, files, cfg


def _lines(before, after):
    rows = lambda t: t.split("\n") if t else []
    return "\n".join(list(difflib.unified_diff(rows(before), rows(after), lineterm=""))[2:])


def _show(values, files):
    """[{"name", "diff"}]: the exact difference, one part for each value and file."""
    say = lambda v: "" if v is NONE else v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, indent=1)
    return [{"name": _name(u), "diff": _lines(say(a), say(b))} for u, (a, b) in values.items()] + [{"name": f, "diff": _lines(_plain(a), _plain(b))} for f, (a, b) in files.items()]


def _said(values, files, cfg0, old=None):
    """One line in plain words, for when nobody wrote a better one. `old`: what counted before, when it is saved already."""
    cut, out = lambda x: x if len(x) < 60 else x[:57] + "…", []
    for u, (a, b) in values.items():
        name, a = _name(u), (old[u] if old else _now(cfg0, u)) if a is NONE and u[0] in ("settings", "modules") else a
        if b is NONE:
            out.append(f"{name}: taken out")
        elif isinstance(b, (list, dict)):
            old = [] if a is NONE or not isinstance(a, type(b)) else a
            new, gone = ([k for k in b if k not in old or isinstance(b, dict) and old[k] != b[k]], [k for k in old if k not in b])
            new, gone = [cut(_title(x)) for x in new], [cut(_title(x)) for x in gone]
            out.append(f"{name}: " + (", ".join([*(f"{x} changed" if x in gone or isinstance(b, dict) and x in old else f"+ {x}" for x in new), *(f"- {x}" for x in gone if x not in new)]) or "another order"))
        else:
            out.append(f"{name}: {'' if a is NONE else cut(str(a)) + ' → '}{cut(str(b))}")
    for f, (a, b) in files.items():
        out.append(f"{f}: {'new' if a is None else 'removed, kept in the archive' if b is None else 'changed'}")
    return "; ".join(out)[:500]


def _problems(cfg):
    """What `flncli check` finds without the network and without running anything of the user."""
    import pre
    import routine
    out = []
    if not (config.ROOT / Path(cfg.get("work_dir", ".")).expanduser()).is_dir():
        out.append(f"work_dir: there is no folder {cfg.get('work_dir')}")
    for k, f in config.flows().items():
        if not f.get("file") and not f.get("skill") or f.get("file") and not Path(f["file"]).is_file():
            out.append(f"flow {k}: its file is not there")
    out += [f"{n}: {text}" for ok, n, text in loader.check(ask=False) if not ok and loader.state(n)[0] != "needs"]  # a program that is missing is something to do next, no mistake
    out += routine.read()[1]
    try:
        pre.sections()
    except ValueError as e:
        out.append(str(e))
    if cfg.get("sources"):
        try:
            _compile(cfg["sources"], (config.ROOT / cfg["sources"]).read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            out.append(f"sources: {e}")
    return out


def _put(name, data):
    path = config.ROOT / name
    mode = path.stat().st_mode if path.exists() else None
    system.save(path, data)
    if mode is not None:
        os.chmod(path, mode)


def _use(cfg):
    config.take(cfg)
    loader.refresh()


def _commit(raw, cfg0, values, files, cfg, what, why, by, of):
    """Write everything, or nothing. What the check finds afterwards takes it back at once."""
    _use(cfg0)
    before, change, rows, old = _problems(cfg0), memory._new_change(), [], {u: _now(cfg0, u) for u in values}
    for n, (f, (a, b)) in enumerate(files.items()):
        if a is not None:
            memory._keep(change, f"{n}.before", a)
        rows.append({"file": f, "n": n if a is not None else None, "hash": hashlib.sha256(b).hexdigest() if b is not None else ""})
    try:
        for f, (a, b) in files.items():
            memory._move(config.ROOT / f, config.STATE / "memory" / "archive" / f"{change}.{Path(f).name}") if b is None else _put(f, b)
        if values:
            system.save(_file(), _write_out(cfg, raw))
        _use(cfg)
        if bad := [x for x in _problems(cfg) if x not in before]:
            raise ValueError("taken back at once, because the check found: " + "; ".join(bad)[:1000])
        row = memory._add(change, "setup", {"id": "setup", "by": "you" if by == "page" else by, "file": ", ".join([*([config.NAME] if values else []), *files]), "what": what, "why": why, "hash": "",
                          "diff": "\n".join(f"--- {p['name']}\n{p['diff']}" for p in _show(values, files)), "files": rows,
                          "values": _kept(values, old, cfg), **({"of": of} if of else {}), **({"page": True} if by == "page" else {})})
    except BaseException:
        for f, (a, _) in files.items():
            (config.ROOT / f).unlink(missing_ok=True) if a is None else _put(f, a)
        if values:
            system.save(_file(), raw)
        _use(cfg0)
        raise
    system.save(config.STATE / ".changed", change)
    return row


def _kept(values, old, cfg):
    """The values of a change for the history. `before` and `after`: the default that counted while flncli.json said nothing."""
    out = []
    for u, (a, b) in values.items():
        more = {k: v for k, x, v in (("before", a, old[u]), ("after", b, _now(cfg, u))) if x is NONE and v is not NONE}
        out.append({"path": list(u), "was": [] if a is NONE else [a], "now": [] if b is NONE else [b], **more})
    return out


def _again(values):
    """What works only after a restart of the page. Sources are loaded again by the click that allowed them."""
    return [u[0] for u in values if u[0] in config.RESTART and u[0] != "sources"]


def _locked():
    config.STATE.mkdir(parents=True, exist_ok=True)
    return system.lock(config.STATE / ".settings.lock")  # the one of the page. Two chats and the user can change something at the same moment


PAGE = threading.Lock()


def saved(paths, save):
    """Save what the user changed on the page, and write it into the same list, so it is seen there and can be taken back like any other change."""
    with PAGE:
        try:
            cfg0 = _setup()[1]
        except ValueError:
            return save()  # it says what is wrong
        units = [tuple(u) for u in paths if u[0] == "settings" or u[1] in loader.modules() and (u[2] == "on" or u[2] in loader.modules()[u[1]]["settings"])]
        old = {u: _now(cfg0, u) for u in units}
        save()
        cfg = _setup()[1]
        values = {u: (_raw(cfg0, u), _raw(cfg, u)) for u in units if _now(cfg, u) != old[u]}
        if values:
            with contextlib.suppress(OSError), memory._lock():  # the setting is saved, also when the list cannot be written
                memory._add(memory._new_change(), "setup", {"id": "setup", "by": "you", "file": config.NAME, "what": _said(values, {}, cfg0, old), "why": "", "hash": "",
                            "diff": "\n".join(f"--- {p['name']}\n{p['diff']}" for p in _show(values, {})), "files": [], "values": _kept(values, old, cfg), "page": True})


def make(ops, why, what="", of=None, by="agent"):
    """Do it now, or keep it for the click of the user. {"change" or "waiting", "what", …}"""
    why, what = " ".join(str(why).split())[:2000], " ".join(str(what).split())[:500]
    _need(why, 'say why, in the words of the user: --why "…"')
    with _locked(), memory._lock():
        raw, cfg0 = _setup()
        _use(cfg0)
        values, files, cfg = _work(ops, cfg0)
        _need(values or files, "nothing changed: it is like that already")
        what = what or _said(values, files, cfg0)
        if new := _new(cfg0, cfg, files):
            return {"waiting": _wait(ops, what, why, of, values, files, new), "what": what, "runs": list(new)}
        row = _commit(raw, cfg0, values, files, cfg, what, why, by, of)
    return {"change": row["change"], "what": what, "restart": _again(values), "notes": _notes(values), "undid": bool(of)}


def _notes(values):
    """What is still missing for a tool that was turned on."""
    states = {u[1]: loader.state(u[1]) for u in values if u[0] == "modules" and u[2] == "on"}
    return [f"{n} is on, but it {why}" for n, (now, why) in states.items() if now == "needs"]


def _new(cfg0, cfg, files):
    """What would run or be read that does not today, or not with this text."""
    old, new = _runs(cfg0, {f: a for f, (a, _) in files.items()}), _runs(cfg, {f: b for f, (_, b) in files.items()})
    return {k: v for k, v in new.items() if old.get(k) != v}


# ---- what waits for the click

def _waiting():
    return config.STATE / "memory" / "waiting"


def _wait(ops, what, why, of, values, files, new):
    _need(sum(map(len, new.values())) + sum(len(p["diff"]) for p in _show(values, files)) <= MAX_SHOWN, "this is too much to read before a yes. Make it smaller, or do it in parts")
    about = [*files]
    for u, (a, b) in values.items():  # of commands, agents and the like only the entry: two new commands are two proposals
        a, b = (x if isinstance(x, dict) else None if x is NONE else x for x in (a, b))
        parts = [k for k in {**(a or {}), **(b or {})} if (a or {}).get(k) != (b or {}).get(k)] if all(isinstance(x, (dict, type(None))) for x in (a, b)) else []
        about += [".".join(map(str, [*u, k])) for k in parts] or [".".join(map(str, u))]
    about.sort()
    for f in _waiting().glob("*.json"):
        if json.loads(f.read_text(encoding="utf-8")).get("about") == about:  # a better version of the same change
            f.unlink()
    _need(len(list(_waiting().glob("*.json"))) < MAX_WAIT, "too many changes wait already. The user answers those first")
    id_ = memory._new_change()
    system.save(_waiting() / f"{id_}.json", json.dumps({"id": id_, "at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "what": what, "why": why, "about": about, "ops": ops, "of": of}, ensure_ascii=False).encode())
    system.save(config.STATE / ".changed", id_)
    return id_


def _pending(id_):
    path = _waiting() / f"{id_}.json"
    _need(re.fullmatch(r"[\w-]{1,60}", str(id_)) and path.is_file(), "this change does not wait any more")
    return path, json.loads(path.read_text(encoding="utf-8"))


def _view(x):
    """What the page shows, made from the files as they are now, with a sign of exactly that. (view, what to write)"""
    raw, cfg0 = _setup()
    values, files, cfg = _work(x["ops"], cfg0)
    new = _new(cfg0, cfg, files)
    shown = {"what": x["what"], "why": x["why"], "parts": _show(values, files), "runs": [{"name": k, "text": v} for k, v in sorted(new.items())]}
    return {**shown, "id": x["id"], "at": x["at"], "mark": hashlib.sha256(json.dumps([x["id"], shown]).encode()).hexdigest()}, (raw, cfg0, values, files, cfg)


SEEN = {}  # what `waiting` said last: every look compares the files, and the page asks every few seconds


def waiting():
    """Every change that waits, as the page shows it. The oldest first."""
    files = sorted(_waiting().glob("*.json"))
    if not files:
        return []
    def mark(rows):
        shown = {config.ROOT / x["name"] for r in rows for x in r["runs"] + r["parts"]}  # a file among them may be edited by hand meanwhile
        return [(str(f), f.stat().st_mtime_ns, f.stat().st_size) if f.exists() else str(f) for f in [*files, _file(), config.STATE / ".changed", *sorted(shown)]]
    if not SEEN or SEEN["mark"] != mark(SEEN["rows"]) or time.monotonic() - SEEN["at"] > 15:
        rows = _all_waiting(files)
        SEEN.update(mark=mark(rows), at=time.monotonic(), rows=rows)
    return copy.deepcopy(SEEN["rows"])


def _all_waiting(files):
    out = []
    for f in files:
        try:
            x = json.loads(f.read_text(encoding="utf-8"))
            x = {"at": "", "what": "", "why": "", **x, "id": f.stem}
        except (OSError, ValueError, TypeError):  # answered in this moment, or damaged
            continue
        try:
            out.append(_view(x)[0])
        except Exception as e:  # said beside this one, and the page goes on
            out.append({k: x[k] for k in ("id", "at", "what", "why")} | {"parts": [], "runs": [], "mark": "", "error": str(e)[:300]})
    return out


def apply(id_, mark):
    """The click on Apply. Only the process of the page calls this, with the sign of what it showed. No command does."""
    with _locked(), memory._lock():
        path, x = _pending(id_)
        view, (raw, cfg0, values, files, cfg) = _view(x)
        _need(isinstance(mark, str) and hmac.compare_digest(mark.encode(), view["mark"].encode()), "this changed. Read it again")
        _need(values or files, "nothing changed: it is like that already")
        row = _commit(raw, cfg0, values, files, cfg, x["what"], x["why"], "you", x.get("of"))
        path.unlink()
        if ("sources",) in values or cfg.get("sources") and any(f.endswith(".py") for f in files):
            config.renew(cfg)
    return {"change": row["change"], "restart": _again(values)}


def refuse(id_, by="you"):
    """The click on No, or the assistant takes its own proposal back. It stays in the list."""
    with memory._lock():
        path, x = _pending(id_)
        memory._add(x["id"], "no", {"id": "setup", "by": by, "file": ", ".join(x["about"]), "what": x["what"], "why": x["why"], "diff": "", "hash": ""})
        path.unlink()
    system.save(config.STATE / ".changed", x["id"])


# ---- the list, and back

def _undo_ops(row):
    return [{"path": v["path"], "back": [v["was"], v["now"]]} for v in reversed(row["values"])] + [{"file": f["file"], "undo": row["change"], "n": f["n"], "hash": f["hash"]} for f in row["files"]]


def _blocked(row, undone, cfg):
    """Why this change can't be taken back now. Empty when it can."""
    if row["kind"] == "no":
        return "it was never applied"
    if row["change"] in undone:
        return "already undone"
    if row.get("of") or row["kind"] == "undo":
        return "an undo stays"
    if row["kind"] != "setup":
        return "" if not (why := memory._blocked(row, undone)) else why
    try:
        values, files, _ = _work(_undo_ops(row), cfg)
        return "" if values or files else "it is already like before"
    except (ValueError, OSError) as e:
        return str(e)[:300]


def _shown(row):
    """The settings of a change with their values before and after, for the page. Empty when a value is more than a line."""
    out = []
    for v in row.get("values") or []:
        u = v["path"]
        if u[0] not in ("settings", "modules"):
            return []
        try:
            usual = config.DEFAULTS[u[1]] if u[0] == "settings" else loader.modules()[u[1]]["on"] if u[2] == "on" else loader.modules()[u[1]]["settings"][u[2]]["default"]
        except KeyError:  # that tool is gone
            return []
        a, b = (v[k][0] if v[k] else v.get(more, usual) for k, more in (("was", "before"), ("now", "after")))
        if any(isinstance(x, dict) or isinstance(x, list) and any(isinstance(y, (dict, list)) for y in x) for x in (a, b)):
            return []
        out.append({"name": _name(u), "before": a, "after": b, "usual": [k for k, x in (("before", v["was"]), ("after", v["now"])) if not x]})
    return out


def _again_ops(row, why_not, cfg):
    """The way back for a change that cannot be undone because its settings were changed again: its old values, where they are not there already."""
    if not why_not.endswith("it was changed again after this") or row["kind"] != "setup" or row.get("files") or not _shown(row):
        return []
    return [{"path": v["path"], "value": v["was"][0] if v["was"] else None} for v in row["values"] if _raw(cfg, v["path"]) != (v["was"][0] if v["was"] else NONE)]


def listing(limit=100):
    """Everything that was changed in your setup and in the memory, the newest first."""
    rows, out = memory._rows(), []
    undone = memory.undone_by(rows)
    try:
        cfg = _setup()[1]
    except ValueError:
        cfg = {}
    for r in reversed(rows[-limit:]):
        why_not = _blocked(r, undone, cfg)
        out.append({**{k: v for k, v in r.items() if k not in ("hash", "kept", "values", "files")}, "diff": r["diff"][:20_000], "cut": len(r["diff"]) > 20_000,
                    "undone": r["change"] in undone, "can_undo": not why_not, "why_not": why_not, "set": _shown(r) if r["kind"] == "setup" else [], "settable": bool(_again_ops(r, why_not, cfg))})
    return out


def set_again(id_):
    """The click that sets the values from before a change again, although they were changed since."""
    rows, cfg = memory._rows(), _setup()[1]
    row = next((r for r in rows if r["change"] == id_), None)
    ops = row and _again_ops(row, _blocked(row, memory.undone_by(rows), cfg), cfg)
    _need(ops, "this change cannot be set back any more")
    return make(ops, "You asked for it", of=[id_], by="page")


def undo(ids=()):
    """Take changes back, the newest first and all in one step. When that would start something, it waits for the click like any other change.
    Without ids it is the last one, but never what the user set on the page: a command is not about that."""
    rows = memory._rows()
    undone, cfg = memory.undone_by(rows), _setup()[1]
    if not ids:
        last = next((r for r in reversed(rows) if r["change"] not in undone and r["kind"] not in ("no", "undo") and not r.get("of") and not r.get("page")), None)
        _need(last, "there is nothing to undo")
        ids = [last["change"]]
    if len(ids) == 1 and (_waiting() / f"{ids[0]}.json").is_file():
        x = _pending(ids[0])[1]
        refuse(ids[0], "agent")
        return {"change": x["id"], "what": f"Taken back before it was applied: {x['what']}", "undid": True}
    known = {r["change"]: r for r in rows}
    _need(not (lost := [i for i in ids if i not in known]), f"there is no change {', '.join(lost)}")
    chosen = [r for r in reversed(rows) if r["change"] in ids]
    ours, others = [r for r in chosen if r["kind"] == "setup"], [r for r in chosen if r["kind"] != "setup"]
    _need(not ours or not others or len(chosen) == 1, "undo changes of the memory one by one")
    for r in chosen if len(chosen) == 1 else [r for r in chosen if r["change"] in undone or r.get("of")]:
        _need(not (why := _blocked(r, undone, cfg)), f"cannot undo \"{r['what']}\": {why}")
    if others:
        return {"change": [memory.undo(r["change"])["change"] for r in others][-1], "what": "Undid: " + "; ".join(r["what"] for r in others), "undid": True}
    return make(_joined(ours), "You asked for it", f"Undid: {'; '.join(r['what'] for r in ours)}", of=[r["change"] for r in ours])


def _joined(rows):
    """One step back over several changes, the newest first: of a file only its oldest text counts."""
    ops, files = [], {}
    for r in rows:
        for op in _undo_ops(r):
            if "file" not in op:
                ops.append(op)
            elif op["file"] in files:
                newer = files[op["file"]]
                kept = config.STATE / "memory" / "versions" / f"{newer['undo']}.{newer['n']}.before.md"
                _need((hashlib.sha256(kept.read_bytes()).hexdigest() if newer["n"] is not None else "") == op["hash"], f"cannot undo all at once: {op['file']} was also changed in between")
                files[op["file"]] |= {"undo": op["undo"], "n": op["n"]}
            else:
                files[op["file"]] = op
    return ops + list(files.values())


# ---- the commands

def setup(path=""):
    """What can be changed. Read from the real definitions, so it is never out of date."""
    _use(cfg := _setup()[1])
    short = lambda v: "-" if v is NONE or v in ("", [], {}) else v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
    cut = lambda v, n: v if len(v) <= n else f"{v[:n]}…"
    if path:
        return _details(cfg, path, short)
    out = ["# Change one: flncli board change PATH VALUE --why \"their words\". More about one: flncli board setup PATH", "", "General"]
    out += [f"  {k} = {cut(short(_now(cfg, ['settings', k])), 80)}" for k in SETTINGS if not config._moved(k)]
    for k, (form, *_) in KEYS.items():
        v = _raw(cfg, [k])
        out.append(f"  {k} = " + (cut(", ".join(map(str, v)), 100) if isinstance(v, dict) and v else "; ".join(f"{i} {_title(x)} ({x.get('at')})" for i, x in enumerate(v, 1) if isinstance(x, dict)) if k == "routines" and v is not NONE and v else cut(short(v), 80)))
    out += ["", "Tools (TOOL.on is the switch)"]
    for n, m in loader.modules().items():
        rows = [f"{k}={cut(short(_now(cfg, ['modules', n, k])), 50)}" for k in m["settings"]]
        out.append(f"  {n}: {'your own, ' if m['own'] else ''}{loader.state(n)[0]}{' | ' if rows else ''}{'  '.join(rows)}")
    names, many = _walk({})
    mine = sorted(f for f in names if Path(f).suffix.lower() in CODE | TEXT and f.split("/")[0] != config.STATE.name)
    out += ["", "Files, changed with flncli board write FILE", "  " + ", ".join(mine[:60]) + (f" and {len(mine) - 60} more" if len(mine) > 60 else "") if mine else "  none yet: flows/NAME.md, lang/vi.json, learned.md, modules/NAME/, workflows/NAME/, sources.py"]
    return "\n".join(out)


def _details(cfg, path, short):
    mods = loader.modules()
    try:
        unit, rest = _where(path)
    except ValueError:
        if path in mods:
            return "\n\n".join([f"{path}: {mods[path]['title']}. {mods[path].get('about', '')} State: {' '.join(loader.state(path))}", *(_details(cfg, f"{path}.{k}", short) for k in mods[path]["settings"])])
        words = _same(path).split()
        about = {**{k: v for k, v in SETTINGS.items()}, **{k: v[1] for k, v in KEYS.items()}, **{f"{n}.{k}": f"{m['title']}: {r['label']}. {r.get('help', '')}" for n, m in mods.items() for k, r in m["settings"].items()}, **{f"{n}.on": f"{m['title']}. {m.get('about', '')}" for n, m in mods.items()}}
        if found := [f"  {k}: {v}" for k, v in about.items() if all(w in _same(f"{k} {v}") for w in words)]:
            return "\n".join(["This may be it:", *found[:12]])
        raise
    kind, name = _kind(unit), _name(unit)
    v = _now(cfg, unit)
    r = mods[unit[1]]["settings"].get(unit[2], {}) if unit[0] == "modules" else {}
    about = KEYS[unit[0]][1] if unit[0] in KEYS else SETTINGS.get(unit[1], "") if unit[0] == "settings" else f"{r['label']}. {r.get('help', '')}".strip() if r else f"Turn the tool {mods[unit[1]]['title']} on or off"
    allowed = {"yes_no": "yes or no", "number": f"a whole number from {r['min']} to {r['max']}" if "min" in r else "a whole number", "choice": f"one of {', '.join(map(str, r.get('options', [])))}", "text": "one line of text",
               "list": f"a list of {', '.join(r['options'])}" if r.get("options") else "a list", "dates": "a list of 2030-01-31 or 2030-01-31..2030-02-02", "object": "an object of NAME: value", "rows": "a list of objects", "json": "JSON, a list or an object"}[kind]
    if name == "agent":
        allowed = "an installed agent"
    if name == "interface":
        allowed = f"one of {', '.join(config.interfaces())}"
    out = [f"{name}: {about}", f"  form: {allowed}", f"  now: {json.dumps(v, ensure_ascii=False) if v is not NONE else 'not set'}"]
    if unit[0] in KEYS:
        out.append(f"  example: {json.dumps(KEYS[unit[0]][2], ensure_ascii=False)}")
    if isinstance(v, list) and v and not r.get("options"):
        out.append("  entries: " + "; ".join(f"{i} {_title(x)}" for i, x in enumerate(v, 1)))
    if unit[0] in ("commands", "agents", "sources", "work_dir") or r.get("file_only") or unit[-1] == "on" and mods[unit[1]]["own"]:
        out.append("  needs one click of the user on the page")
    if unit[0] in config.RESTART and unit[0] != "sources":
        out.append("  works after a restart of the page")
    how = {"list": "--add VALUE, --remove WHICH, --entry WHICH VALUE", "rows": "--add '{…}', --remove TITLE, --entry TITLE '{\"at\": \"…\"}'", "dates": "--add 2030-01-31, --remove 2030-01-31", "object": f"{name}.NAME VALUE"}.get(kind)
    return "\n".join([*out, *([f"  one entry: flncli board change {how if kind == 'object' else f'{name} {how}'}"] if how else [])])


def _tell(got):
    if "waiting" in got:
        return "\n".join([f"waits  {got['what']}", f"Nothing is changed yet. It makes this computer run or read something new ({', '.join(got['runs'])[:300]}), so the user must press Apply on the page: Settings, Changes",
                          f"To take the proposal back: flncli board undo {got['waiting']}"])
    out = [f"ok  {got['what']}", *(f"LOOK  {x}" for x in got.get("notes", []))]
    if got.get("restart"):
        out.append(f"{', '.join(got['restart'])} works after `flncli board restart`")
    return "\n".join([*out, *([] if got.get("undid") else [f"undo: flncli board undo {got['change']}"])])


def _given(file):
    """The whole input. A forgotten `<` must not wait for ever."""
    _need(file or not sys.stdin.isatty(), "send the text on standard input, or name a file with --file")
    try:
        return (Path(file).read_bytes() if file else sys.stdin.buffer.read()).decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("the text is not UTF-8") from None


def command(cmd, args, a):
    """The answer of one of COMMANDS. `a` has why, what, add, remove, entry and file."""
    try:
        if cmd == "setup":
            return setup(" ".join(args))
        if cmd == "changes":
            wait = [f"{x['id']} | waits for the user | {x['what']}{' | cannot be applied: ' + x['error'] if x.get('error') else ''}" for x in waiting()]
            done = [f"{x['change']} | {x['at'][:16]} | {'not applied: ' if x['kind'] == 'no' else ''}{x['what']} | why: {x['why'][:120]}{' | undone' if x['undone'] else ''}" for x in listing(30)]
            return "\n".join(wait + done) or "Nothing was changed yet"
        if cmd == "undo":
            return _tell(undo(args))
        if cmd == "write":
            _need(len(args) == 1, "write takes one file: flncli board write flows/essays.md --why \"…\" < text")
            return _tell(make([{"file": args[0], "text": None if a.remove else _given(a.file)}], a.why, a.what))
        if not args:
            try:
                got = json.loads(_given(a.file))
            except ValueError as e:
                raise ValueError(f"send one JSON object with why and changes ({e})") from None
            _need(isinstance(got, dict) and isinstance(got.get("changes"), list) and not (more := set(got) - {"why", "what", "changes"}), 'send {"why": "…", "changes": [{"path": "hours.from", "value": 10}]}')
            _need(all(isinstance(x, dict) and not set(x) - {"path", "value", "add", "remove", "entry", "file", "text"} and ("path" in x) != ("file" in x) for x in got["changes"]), "each change has a path with value, add, remove or entry, or a file with its text")
            return _tell(make(got["changes"], got.get("why") or a.why, got.get("what") or a.what))
        op = {"path": args[0]}
        if a.remove is True:
            op["value"] = None
        for k in ("add", "remove", "entry"):
            if isinstance(getattr(a, k), str):
                op[k] = getattr(a, k)
        if len(args) == 2:
            op["value"] = args[1]
        _need(len(args) <= 2 and set(op) != {"path"}, "say what to change: flncli board change PATH VALUE --why \"…\". `flncli board setup PATH` shows what is allowed")
        return _tell(make([op], a.why, a.what))
    except OSError as e:
        raise ValueError(f"nothing was changed: {e}") from None
