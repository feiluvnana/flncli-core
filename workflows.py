"""Workflows of the user: what they are, whether they are right, and what the user turned on. runner.py runs them.

One folder for each: <your flncli folder>/workflows/<id>/workflow.json, with its scripts beside it. docs/WORKFLOWS.md describes every field.

What makes the computer run something needs one click of the user on the page: `turn_on`. The click is kept as a signed line with the hash of
exactly what was shown: the definition and every file in its folder. When one letter of it changes, the yes is over.
"""
import datetime
import difflib
import hashlib
import hmac
import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import config
import routine
import services
import system

DIR, FILE = config.ROOT / "workflows", "workflow.json"
GRANTS, KEY = config.STATE / ".grants.json", config.STATE / ".grant-key"
ID = re.compile(r"[a-z][a-z0-9-]{0,39}")
STEP = re.compile(r"[a-z][a-z0-9_]{0,29}")
HOLE = re.compile(r"\{\{|\}\}|\{([a-z][\w-]*(?:\.[\w-]+)?)\}")  # {name}, {step.name}. {{ and }} are the signs themselves
MAX_FILES, MAX_BYTES, MAX_STEPS = 200, 5_000_000, 40
TIMES = ("today", "yesterday", "month", "last_month", "year")
PLACES = ("run", "flow")  # the folder of this run, and the one with the scripts
EVENT = {"news": ("title", "url", "ref", "from", "by"), "file": ("file",), "after": ("before",)}
TOP = {"name", "about", "when", "inputs", "steps", "secrets"}
WHEN = {"at": {"at", "within"}, "news": {"news"}, "file": {"file"}, "after": {"after"}}
ANY = {"id", "name", "do", "if"}
FAILS = ("ask", "skip", "stop", "assistant")
AUTO = {"retry", "minutes", "fails", "safe", "gives"}
KINDS = {"run": {"run", "sends", "secrets", *AUTO}, "write": {"ask", "reads", "to", "size", *AUTO}, "assistant": {"job", "size", "gives", "file"},
         "you": {"how", "choices", "text", "shows"}, "wait": {"until", "minutes"}}
TESTS = ("is", "not", "over", "under")
OUT = re.compile(r"\b(git\W+push|gh\W+(pr|issue|release)\W+(create|merge|comment|edit|close|upload)|curl\b.*(-X\W*(POST|PUT|PATCH|DELETE)|--data|-d\b|-F\b|-T\b|--upload)|rsync|scp|sendmail|rclone\W+(copy|sync|move)|aws\W+s3\W+(cp|sync|mv)|upload|publish|deploy)", re.I)


# ---- what is there

def ids():
    return sorted(p.parent.name for p in DIR.glob(f"*/{FILE}") if ID.fullmatch(p.parent.name)) if DIR.is_dir() else []


def folder(id_):
    if not ID.fullmatch(str(id_)):
        raise ValueError("the name of a workflow has small letters, digits and -, at most 40")
    return DIR / id_


def read(where):
    """The definition in a folder. ValueError says in words why it cannot be used."""
    try:
        text = (where / FILE).read_text(encoding="utf-8-sig")
    except OSError:
        raise ValueError(f"there is no {where.name}/{FILE}") from None
    try:
        d = json.loads(text)
    except ValueError as e:
        raise ValueError(f"{FILE} is not valid JSON: {e}") from None
    if not isinstance(d, dict):
        raise ValueError(f"{FILE} must be one JSON object")
    return d


def files(where):
    """Every file of a workflow. A link could lead to something that changes without a new yes, so none is allowed."""
    out, size = [], 0
    for f in sorted(where.rglob("*")):
        part = f.relative_to(where)
        if any(p.startswith(".") or p == "__pycache__" for p in part.parts):
            continue
        if f.is_symlink():
            raise ValueError(f"{part.as_posix()} is a link. Put the file itself there")
        if f.is_file():
            size += f.stat().st_size
            out.append(f)
    if len(out) > MAX_FILES or size > MAX_BYTES:
        raise ValueError(f"the folder is too large: at most {MAX_FILES} files and {MAX_BYTES // 1_000_000} MB. Keep data somewhere else")
    return out


def outside(d):
    """Files elsewhere on this computer that a step names. They belong to what the user says yes to."""
    out = set()
    for s in d.get("steps") or []:
        for x in s.get("run") or [] if isinstance(s, dict) and isinstance(s.get("run"), list) else []:
            if isinstance(x, str) and x.startswith(("~", "/")) or isinstance(x, str) and re.match(r"[A-Za-z]:[\\/]", x):
                p = Path(x).expanduser()
                if not HOLE.search(x) and p.is_file() and p.stat().st_size <= MAX_BYTES:
                    out.add(p)
    return sorted(out)


def digest(where):
    """The hash of everything that this workflow would run. The user's yes is for exactly this."""
    h = hashlib.sha256()
    for name, f in [*((f.relative_to(where).as_posix(), f) for f in files(where)), *((p.as_posix(), p) for p in outside(read(where)))]:
        data = f.read_bytes()
        h.update(f"{name}\0{len(data)}\0".encode() + data)
    return h.hexdigest()[:32]


# ---- is it right?

def near(word, known):
    got = difflib.get_close_matches(str(word), list(known), 1)
    return f". Did you mean {got[0]}?" if got else f". Possible: {', '.join(sorted(known))}"


def holes(x):
    """The names in {…} of a text, or of every text inside a list or object."""
    if isinstance(x, str):
        return [m[1] for m in HOLE.finditer(x) if m[1]]
    return [n for i in (x.values() if isinstance(x, dict) else x if isinstance(x, list) else ()) for n in holes(i)]


def triggers(d):
    """[(kind, the entry)]. A broken entry has the kind ""."""
    return [(next((k for k in WHEN if isinstance(w, dict) and k in w), ""), w) for w in d.get("when") or []] if isinstance(d.get("when") or [], list) else []


def asked(d):
    """What a start by hand must fill in: the inputs, and what else would come from the event."""
    own = [x for x in d.get("inputs") or [] if isinstance(x, dict)]
    names, used = {x.get("id") for x in own}, set(holes(d.get("steps") or []))
    return own + [{"id": n, "label": n} for kind in EVENT for n in EVENT[kind] if n in used and n not in names and any(k == kind for k, _ in triggers(d))]


def _line(v, most=200):
    return isinstance(v, str) and bool(v.strip()) and len(v) <= most and "\n" not in v and not services.unseen(v)


def _when(d, bad):
    if not isinstance(d.get("when", []), list):
        return bad.append('when must be a list such as [{"at": "weekdays 09:00"}]')
    need = [x["id"] for x in d.get("inputs") or [] if isinstance(x, dict) and "id" in x and "default" not in x]
    for n, (kind, w) in enumerate(triggers(d), 1):
        name = f"when {n}: "
        if not kind:
            bad.append(name + 'needs one of at, news, file or after, such as {"at": "last workday 14:00"}')
            continue
        if odd := set(w) - WHEN[kind]:
            bad.append(f"{name}unknown {', '.join(sorted(odd))}{near(sorted(odd)[0], WHEN[kind])}")
        if need:
            bad.append(f"{name}it starts by itself, so the input {need[0]} needs a default")
        if kind == "at":
            try:
                routine.parse(w["at"])
            except (ValueError, AttributeError, TypeError) as e:
                bad.append(f'{name}{e}. Such as "weekdays 09:00", "last workday 14:00", "mon,thu 10:00", "day 25 09:00", "2030-01-15 09:00"')
            if not isinstance(w.get("within", 1), (int, float)) or isinstance(w.get("within"), bool) or not 0 < w.get("within", 1) <= 720:
                bad.append(name + "within is a number of hours, up to 720")
        elif kind == "news":
            f = w["news"]
            if not isinstance(f, dict) or not f or set(f) - {"from", "kind", "title", "ref"} or not all(isinstance(v, str) and v for v in f.values()):
                bad.append(name + 'news needs at least one of from, kind, title or ref, such as {"from": "GitHub", "kind": "issue", "title": "invoice"}')
                continue
            for k in ("title", "ref"):
                try:
                    re.compile(f.get(k, ""))
                except re.error as e:
                    bad.append(f"{name}{k} is not a valid pattern: {e}")
        elif kind == "file" and (not isinstance(w["file"], str) or not w["file"].startswith(("~", "/")) and not re.match(r"[A-Za-z]:[\\/]", w["file"])):
            bad.append(name + 'file is a full path, such as "~/Inbox/*.csv"')
        elif kind == "after" and (not isinstance(w["after"], str) or not ID.fullmatch(w["after"])):
            bad.append(name + "after is the name of another workflow")


def _condition(c, ready, bad, name):
    if not isinstance(c, dict) or "value" not in c or len(tests := [t for t in TESTS if t in c]) != 1 or set(c) - {"value", *TESTS}:
        return bad.append(name + 'if must be such as {"value": "check.found", "is": "yes"}, with one of is, not, over, under')
    if c["value"] not in ready:
        bad.append(f"{name}if looks at {c['value']}, which no earlier step gives{near(c['value'], ready)}")
    if tests[0] in ("over", "under") and (isinstance(c[tests[0]], bool) or not isinstance(c[tests[0]], (int, float))):
        bad.append(f"{name}{tests[0]} needs a number")


def _run(s, where, bad, warn, name):
    run = s.get("run")
    if isinstance(run, str):
        return bad.append(f"{name}run is a list, one entry for each word: {json.dumps(shlex.split(run) if run.count(chr(39)) % 2 == 0 and run.count(chr(34)) % 2 == 0 else run.split())}. No shell reads it, so |, > and && do nothing. Put such things in a script")
    if not isinstance(run, list) or not run or len(run) > 60 or not all(isinstance(x, str) and x and len(x) <= 1000 and not services.unseen(x) for x in run):
        return bad.append(name + 'run is a list such as ["python3", "collect.py", "{month}"]')
    if holes(run[0]):
        bad.append(name + "the program itself cannot be a value. Only what comes after it")
    if any(x in ("|", "||", "&&", ">", ">>", "<", ";", "&") for x in run):
        bad.append(name + "no shell reads this, so |, > and && do nothing. Put such things in a script")
    elif not command(s, where, where)[1]:
        bad.append(f"{name}the program {run[0]} is not on this computer, and not in the folder of the workflow")
    if any(holes(x) and re.fullmatch(r"-\w*c|-e|/c|-command|--eval", run[n], re.I) for n, x in enumerate(run[1:])):
        bad.append(name + "a value inside code would be read as code. Put the code in a script, and give it the value as an argument of its own")
    for x in run[1:]:
        if re.search(r"\.(py|sh|js|mjs|ts|rb|ps1)$", x) and not holes(x) and not (where / x).is_file() and not Path(x).expanduser().is_file():
            bad.append(f"{name}there is no file {x} in the folder of the workflow")
    if "sends" in s:
        x = s["sends"]
        if not isinstance(x, dict) or not all(_line(x.get(k)) for k in ("do", "to")) or set(x) - {"do", "to", "why", "shows"}:
            bad.append(name + 'sends needs do and to: {"do": "Upload the report", "to": "the shared folder", "shows": ["report.md"]}')
        elif not isinstance(x.get("shows", []), list) or not all(isinstance(i, str) and i for i in x.get("shows", [])):
            bad.append(name + "shows is a list of files of this run that the user reads before the yes")
        if s.get("retry") and not s.get("safe"):
            bad.append(name + 'it sends something, so a second try could send it twice. Leave out retry, or say "safe": true when a repeat does no harm')
    elif m := OUT.search(" ".join(run)):
        warn.append(f'{name}"{m[0][:40]}" looks as if it sends something out of this computer. Then it needs sends, so that the user is asked first')
    if (x := s.get("secrets")) is not None and (not isinstance(x, list) or not all(isinstance(i, str) and re.fullmatch(r"[A-Z][A-Z0-9_]*", i) for i in x)):
        bad.append(name + 'secrets is a list of names such as ["REPORT_TOKEN"]')


def _step(s, n, d, where, ready, bad, warn):
    name = f"step {s.get('id') or n}: "
    kind = s.get("do")
    if kind not in KINDS:
        return bad.append(f"{name}do says who does it{near(kind, KINDS)}")
    if odd := set(s) - ANY - KINDS[kind]:
        bad.append(f"{name}unknown {', '.join(sorted(odd))}{near(sorted(odd)[0], ANY | KINDS[kind])}")
    if not _line(s.get("name"), 80):
        bad.append(name + "name is one short line for the page")
    if "if" in s:
        _condition(s["if"], ready, bad, name)
    if unknown := sorted(set(holes({k: v for k, v in s.items() if k != "if"})) - ready):
        x = unknown[0]
        why = f"it comes from a step that is not before this one, or that does not say it in gives{near(x, ready)}" if "." in x else f"nothing gives it{near(x, ready)}"
        bad.append(f"{name}{{{x}}} is empty: {why}. To write the signs themselves, use {{{{ and }}}}")
    if s.get("fails", "ask") not in FAILS:
        bad.append(f"{name}fails must be one of {', '.join(FAILS)}")
    for k, low, high in (("retry", 0, 10), ("minutes", 1, 1440)):
        if k in s and (type(s[k]) is not int or not low <= s[k] <= high):
            bad.append(f"{name}{k} must be a whole number from {low} to {high}")
    if type(s.get("safe", False)) is not bool:
        bad.append(name + "safe is true or false: does a second run do no harm?")
    if not isinstance(s.get("gives", []), list) or not all(isinstance(x, str) and re.fullmatch(r"[\w./ -]{1,120}", x) and ".." not in x for x in s.get("gives", [])):
        bad.append(name + 'gives is a list of names of values, or of files, such as ["total", "report.md"]')
    if s.get("size", "small") not in ("small", "normal", "strong"):
        bad.append(name + "size must be small, normal or strong")
    if kind == "run":
        _run(s, where, bad, warn, name)
    elif kind == "write":
        if not isinstance(s.get("ask"), str) or not s["ask"].strip():
            bad.append(name + "ask says what to write")
        if not isinstance(s.get("to"), str) or not re.fullmatch(r"[\w./ -]{1,120}", s["to"]) or ".." in s["to"] or s["to"].startswith("/"):
            bad.append(name + "to is the file of this run that gets the text, such as summary.md")
        if not isinstance(s.get("reads", []), list) or not all(isinstance(x, str) and x for x in s.get("reads", [])):
            bad.append(name + "reads is a list of files")
    elif kind == "assistant":
        if not isinstance(s.get("job"), str) or not s["job"].strip():
            bad.append(name + "job says what your assistant must do, and when it is done")
        if "file" in s and not (isinstance(s["file"], str) and ((where / s["file"]).is_file() or (config.ROOT / s["file"]).is_file())):
            bad.append(name + "file names instructions that are not there")
    elif kind == "you":
        texts = lambda x: isinstance(x, list) and all(isinstance(i, str) and i.strip() for i in x)
        if not texts(s.get("how", [])):
            bad.append(name + "how is a list of short lines")
        if "choices" in s and not (texts(s["choices"]) and 2 <= len(set(s["choices"])) == len(s["choices"]) <= 6):
            bad.append(name + "choices is a list of 2 to 6 different texts")
        if not texts(s.get("shows", [])):
            bad.append(name + 'shows is a list of files of this run that the page shows, such as ["summary.md"]')
        if "text" in s and not _line(s["text"]):
            bad.append(name + "text is the question above the field, one line")
    elif kind == "wait":
        if ("until" in s) == ("minutes" in s):
            bad.append(name + 'needs until, such as "09:00", or minutes')
        elif "until" in s and not re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", str(s["until"])):
            bad.append(name + "until is a time such as 09:00")


def problems(d, where):
    """(what must be corrected before it can run, what looks wrong). Everything at once, so one correction is enough."""
    bad, warn = [], []
    if odd := set(d) - TOP:
        bad.append(f"unknown {', '.join(sorted(odd))}{near(sorted(odd)[0], TOP)}")
    if not _line(d.get("name"), 60):
        bad.append("name is one short line")
    if not isinstance(d.get("about", ""), str) or len(d.get("about", "")) > 400:
        bad.append("about is a text of at most 400 characters")
    try:
        text = " ".join(f.read_text(errors="replace") for f in files(where) if f.stat().st_size < 200_000)
        if re.search(r"\b(?:gh[pousr]_\w{20,}|github_pat_\w{20,}|glpat-[\w-]{20,}|xox[a-z]-[\w-]{20,}|AKIA\w{16})|-----BEGIN [A-Z ]*PRIVATE KEY", text):
            bad.append("there is a password or key in a file. Name it in secrets and keep it in the key store of this computer")
    except (ValueError, OSError) as e:
        bad.append(str(e))
    inputs = d.get("inputs", [])
    if not isinstance(inputs, list) or not all(isinstance(x, dict) and STEP.fullmatch(str(x.get("id"))) and _line(x.get("label")) and isinstance(x.get("default", ""), str) and not set(x) - {"id", "label", "default"} for x in inputs):
        bad.append('inputs is a list such as [{"id": "place", "label": "Which place?", "default": "north"}]')
        inputs = []
    _when({**d, "inputs": inputs}, bad)
    steps = d.get("steps")
    if not isinstance(steps, list) or not steps or len(steps) > MAX_STEPS or not all(isinstance(s, dict) for s in steps):
        bad.append(f"steps is a list of 1 to {MAX_STEPS} objects")
        return bad, warn
    ready = {*TIMES, *PLACES, *(x["id"] for x in inputs), *(n for k, _ in triggers(d) for n in EVENT.get(k, ()))}
    if unknown := sorted({n for x in inputs for n in holes(x.get("default", ""))} - {*TIMES}):
        bad.append(f"the default of an input can only use {', '.join('{' + t + '}' for t in TIMES)}, not {{{unknown[0]}}}")
    seen = set()
    for n, s in enumerate(steps, 1):
        id_ = s.get("id")
        if not isinstance(id_, str) or not STEP.fullmatch(id_) or id_ in seen or id_ in ready:
            bad.append(f"step {n}: id must be its own short word of small letters, digits and _" + (f". {id_} is used already" if id_ in seen or id_ in ready else ""))
            continue
        _step(s, n, d, where, ready, bad, warn)
        seen.add(id_)
        ready |= {f"{id_}.{x}" for x in s.get("gives") or [] if isinstance(x, str) and "/" not in x} | ({f"{id_}.choice"} if s.get("choices") else set()) | ({f"{id_}.text"} if s.get("do") == "write" or s.get("text") else set())
    return bad, warn


# ---- from the definition to a command

def fill(x, values):
    """Put values into a text. What is missing stops the step: an empty place in a command is worse than a failure."""
    def one(m):
        if not m[1]:
            return m[0][0]
        if m[1] not in values:
            raise ValueError(f"{{{m[1]}}} has no value")
        return str(values[m[1]])
    return HOLE.sub(one, x)


def command(s, where, run, values=None):
    """([program, arguments], is the program there?). Without values the places stay visible, for the page."""
    out = []
    for n, x in enumerate(s["run"]):
        y = fill(x, values) if values is not None else x
        if n and values is not None and holes(x) and y.startswith("-") and not x.startswith("-"):
            raise ValueError(f"the value {y[:40]!r} begins with - and would be read as an option")
        there = where / y
        out.append(str(there) if y and not os.path.isabs(y) and ".." not in Path(y).parts and there.is_file() else str(Path(y).expanduser()) if y.startswith("~") else y)
    if out[0].endswith(".py") and Path(out[0]).is_file():
        out.insert(0, sys.executable)
    elif out[0] in ("python", "python3"):  # the one that runs flncli: Windows has no python3
        out[0] = sys.executable
    path = shutil.which(out[0])
    return [path or out[0], *out[1:]], bool(path)


def times(day=None):
    day = day or datetime.date.today()
    return {"today": day.isoformat(), "yesterday": (day - datetime.timedelta(days=1)).isoformat(), "month": f"{day:%Y-%m}", "last_month": f"{day.replace(day=1) - datetime.timedelta(days=1):%Y-%m}", "year": f"{day:%Y}"}


def said(w):
    """A trigger in words, for the page."""
    kind = next((k for k in WHEN if k in w), "")
    if kind == "news":
        return "New: " + ", ".join(f"{k} {v}" for k, v in w["news"].items())
    return {"at": w.get("at"), "file": f"New file: {w.get('file')}", "after": f"After {w.get('after')}"}.get(kind, "?")


def coming(d, now=None, days=62):
    """When it starts next by the calendar, or ""."""
    now, found = now or datetime.datetime.now(), []
    for kind, w in triggers(d):
        try:
            test, at = routine.parse(w["at"]) if kind == "at" else (None, None)
        except (ValueError, AttributeError, TypeError):
            continue
        for n in range(days) if test else ():
            day = datetime.datetime.combine(now.date() + datetime.timedelta(days=n), at)
            if day > now and test(day.date()):
                found.append(day)
                break
    return min(found).isoformat(timespec="minutes") if found else ""


# ---- what the user turned on

def _key():
    try:
        return bytes.fromhex(KEY.read_text())
    except (OSError, ValueError):
        KEY.parent.mkdir(parents=True, exist_ok=True)
        KEY.unlink(missing_ok=True)
        with open(os.open(KEY, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            f.write(secrets.token_hex(32))
        return bytes.fromhex(KEY.read_text())


def _sign(rows):
    return hmac.new(_key(), json.dumps(rows, sort_keys=True).encode(), "sha256").hexdigest()


def grants():
    """{id: {"on": [hashes], "off": bool, "always": {step: hash}}}. A file that somebody else wrote counts as empty: only a click makes a line."""
    try:
        d = json.loads(GRANTS.read_text())
        return d["rows"] if hmac.compare_digest(d["sign"], _sign(d["rows"])) else {}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def _change(id_, change):
    config.STATE.mkdir(parents=True, exist_ok=True)
    with system.lock(config.STATE / ".grants.lock"):
        rows = grants()
        change(rows.setdefault(id_, {"on": [], "off": False, "always": {}}))
        system.save(GRANTS, json.dumps({"rows": rows, "sign": _sign(rows)}))
        if not system.WINDOWS:
            GRANTS.chmod(0o600)


def turn_on(id_, shown):
    """Only the page calls this, for a click of the user. `shown` is the hash of what the page showed."""
    where = folder(id_)
    if bad := problems(read(where), where)[0]:
        raise ValueError("correct this first: " + "; ".join(bad[:3]))
    now = digest(where)
    if not isinstance(shown, str) or not hmac.compare_digest(shown.encode(), now.encode()):
        raise ValueError("this workflow changed. Read it again")

    def change(g):
        g.update(on=[*[h for h in g["on"] if h != now], now][-5:], off=False, always={k: h for k, h in g["always"].items() if h == now})
    _change(id_, change)


def turn_off(id_):
    folder(id_)
    _change(id_, lambda g: g.update(on=[], off=True, always={}))


def always(id_, step, shown, yes=True):
    """The user allows this step for every run, as long as nothing of the workflow changes. Only the page calls this."""
    def change(g):
        g["always"].pop(step, None)
        if yes:
            if shown not in g["on"]:
                raise ValueError("turn the workflow on first")
            g["always"][step] = shown
    _change(id_, change)


def is_on(id_, hash_):
    return hash_ in grants().get(id_, {}).get("on", [])


def is_always(id_, step, hash_):
    g = grants().get(id_, {})
    return hash_ in g.get("on", []) and g.get("always", {}).get(step) == hash_


# ---- for the page and the terminal

def describe(id_, text=False):
    """One workflow as the page shows it. `text`: also what is in its files, because the user must be able to read it before the yes."""
    where, g = folder(id_), grants().get(id_, {})
    out = {"id": id_, "name": id_, "about": "", "when": [], "next": "", "steps": [], "bad": [], "warn": [], "hash": "", "on": "broken", "inputs": []}
    try:
        d = read(where)
        out["bad"], out["warn"] = problems(d, where)
        out["hash"] = digest(where)
    except (ValueError, OSError) as e:
        return {**out, "bad": [str(e)]}
    out.update(name=str(d.get("name") or id_), about=str(d.get("about") or ""), on="broken" if out["bad"] else "on" if out["hash"] in g.get("on", []) else "changed" if g.get("on") else "off" if g.get("off") else "new")
    if out["bad"]:
        return out
    out.update(when=[said(w) for _, w in triggers(d)], next=coming(d) if out["on"] == "on" else "", inputs=[{**x, "default": fill(x.get("default", ""), times())} for x in asked(d)],
               runs=any(s["do"] == "run" for s in d["steps"]))
    for s in d["steps"]:
        row = {k: s[k] for k in ("id", "name", "do", "if", "fails", "retry", "minutes", "how", "choices", "size", "safe", "gives", "until", "reads", "to") if k in s}
        row.update(text=s.get("job") or s.get("ask") or "", always=g.get("always", {}).get(s["id"]) == out["hash"])
        if s["do"] == "run":
            line, _ = command(s, where, where)
            row["cmd"] = subprocess.list2cmdline(line) if system.WINDOWS else shlex.join(line)
            row["sends"] = {k: s["sends"].get(k, "") for k in ("do", "to", "why")} if s.get("sends") else None
        out["steps"].append(row)
    if text:
        show = lambda f: f.read_text(errors="replace")[:60_000]
        out["files"] = [{"name": f.relative_to(where).as_posix(), "text": show(f)} for f in files(where)] + [{"name": p.as_posix(), "text": show(p)} for p in outside(d)]
    return out


def template(name):
    return json.dumps({"name": name, "about": "What it is for, in one line", "when": [], "steps": [{"id": "check", "name": "You check it", "do": "you", "how": ["What to look at"]}]}, ensure_ascii=False, indent=2) + "\n"
