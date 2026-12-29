"""Finds the modules, checks their settings and calls their hooks. How to write one: docs/MODULE-API.md

A module is a folder in exactly one of two places: modules/ of this repository, or modules/ of your flncli folder. No setting, link, item or
folder you work in can name another place. Only module.json is read here; module.py is imported when the module is on.
"""
import copy
import datetime
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import config
import system

CORE, OWN = config.HOME / "modules", config.ROOT / "modules"
FILE = config.ROOT / config.NAME
# hook: seconds it may take. `command` runs in the terminal, where the user can stop it
HOOKS = {"read": 120, "read_url": 60, "settle": 120, "page": 10, "changed": 10, "clicked": 10, "before": 60, "tick": 60, "tidy": 120,
         "signals": 30, "missed": 120, "check": 60, "command": None, "working": 5, "quiet": 5}
VIEWS = ("text", "changes", "try", "findings", "questions", "send")
NAME, WORD, FLOW = re.compile(r"[a-z][a-z0-9-]{0,39}"), re.compile(r"[A-Za-z][\w-]{0,59}"), re.compile(r"\w[\w-]*\.md")
errors = {}  # {module: {"hook", "error", "at"}}, the last failure of each one


# ---- setting types

def _text(v, most=300):
    if not isinstance(v, str) or len(v) > most or re.search(r"[\x00-\x1f\x7f]", v):
        raise ValueError(f"use one line of text, at most {most} characters")
    return v.strip()


def _choice(v, options):
    if isinstance(v, bool) or v not in options:
        raise ValueError(f"use one of: {', '.join(map(str, options))}")
    return v


def _number(v, low, high):
    if isinstance(v, bool) or not isinstance(v, int) or not low <= v <= high:
        raise ValueError(f"use a whole number from {low} to {high}")
    return v


def _list(v, options=None, most=300):
    if not isinstance(v, list) or len(v) > 200:
        raise ValueError("use a list of at most 200 texts")
    return [_choice(x, options) if options else _text(x, most) for x in v]


def _dates(v):
    for x in _list(v):
        a, _, b = x.partition("..")
        try:
            if not all(re.fullmatch(r"\d{4}-\d\d-\d\d", d) for d in (a, b or a)) or datetime.date.fromisoformat(b or a) < datetime.date.fromisoformat(a):
                raise ValueError
        except ValueError:
            raise ValueError(f"not a date: {x[:40]}. Use 2030-01-31 or 2030-01-31..2030-02-02") from None
    return v


def _yes_no(v):
    if not isinstance(v, bool):
        raise ValueError("use yes or no")
    return v


def _json(v):
    if not isinstance(v, (dict, list)):
        raise ValueError("use a list or an object")
    return v


# type: (its check, keys it must have, keys it may have)
TYPES = {"yes_no": (_yes_no, (), ()), "number": (_number, ("min", "max"), ()), "choice": (_choice, ("options",), ()), "text": (_text, (), ("max",)),
         "list": (_list, (), ("options", "max")), "dates": (_dates, (), ()), "json": (_json, (), ())}


def value(rule, v):
    """The checked value of one setting. A ValueError says in plain words what is wrong."""
    args = {{"min": "low", "max": "high" if rule["type"] == "number" else "most"}.get(k, k): rule[k] for k in ("min", "max", "options") if k in rule}
    return TYPES[rule["type"]][0](v, **args)


# ---- module.json

def _need(ok, text):
    if not ok:
        raise ValueError(text)


def _is_texts(v):
    return isinstance(v, list) and all(isinstance(x, str) and x for x in v)


def _setting(k, r):
    _need(isinstance(r, dict) and r.get("type") in TYPES, f"settings.{k}: type must be one of {', '.join(TYPES)}")
    _, must, may = TYPES[r["type"]]
    _need(not (lack := [x for x in (*must, "label", "default") if x not in r]), f"settings.{k}: {', '.join(lack)} missing")
    known = {"type", "label", "help", "default", "file_only", "was", "times", *must, *may}
    _need(not (more := set(r) - known), f"settings.{k}: unknown key {', '.join(sorted(more))}")
    _need(all(isinstance(r.get(x, ""), str) for x in ("label", "help", "was")), f"settings.{k}: label, help and was are texts")
    try:
        value(r, r["default"])
    except (ValueError, TypeError) as e:
        raise ValueError(f"settings.{k}: default: {e}") from None
    return {**r, "file_only": r["type"] == "json" or r.get("file_only") is True}


def _tab(v):
    return isinstance(v, dict) and set(v) == {"name", "icon"} and all(isinstance(x, str) for x in v.values())


def _steps(v):
    return isinstance(v, list) and all(isinstance(x, dict) and all(isinstance(x.get(k), str) for k in ("id", "name")) and x.get("view") in VIEWS for x in v)


def _flows(v):
    return isinstance(v, dict) and all(NAME.fullmatch(k) and isinstance(f, dict) and FLOW.fullmatch(str(f.get("file"))) for k, f in v.items())


def _named(v):
    return isinstance(v, dict) and all(isinstance(x, (str, dict)) for x in v.values())


def _pairs(v):
    return isinstance(v, list) and all(_is_texts(x) and len(x) == 2 for x in v)


def _install(v):
    line = lambda x: isinstance(x, str) and 0 < len(x) <= 300 and x.isprintable()
    return isinstance(v, dict) and all(NAME.fullmatch(p) and isinstance(r, dict) and "about" in r and set(r) <= {"about", "darwin", "linux", "win32"} and all(map(line, r.values())) for p, r in v.items())


# key: (test, what it must be). A key that is not here is an error, so a typing mistake is found
KEYS = {"title": (lambda v: isinstance(v, str) and v, "a text"), "about": (lambda v: isinstance(v, str), "a text"), "icon": (lambda v: isinstance(v, str), "the name of an icon"),
        "page": (lambda v: v in ("overview", "module"), "overview or module"), "on": (lambda v: isinstance(v, bool), "true or false"),
        "talks": (_pairs, "a list of [place, what it does there]"), "programs": (_is_texts, "a list of texts"), "install": (_install, "an object of program: about, darwin, linux and win32, each one line"), "uses": (_is_texts, "a list of texts"),
        "secrets": (lambda v: _is_texts(v) and all(re.fullmatch(r"[A-Z][A-Z0-9_]*", x) for x in v), "a list of names such as TRACKER_TOKEN"),
        "needs": (lambda v: _is_texts(v) and all(map(NAME.fullmatch, v)), "a list of module names"), "settings": (lambda v: isinstance(v, dict) and all(map(WORD.fullmatch, v)), "an object"),
        "sends": (_named, "an object of texts"), "kinds": (_named, "an object"), "tab": (_tab, 'an object with "name" and "icon"'),
        "steps": (_steps, f"a list of objects with id, name and view ({', '.join(VIEWS)})"), "flows": (_flows, "an object; each flow has a .md file of this folder"),
        "seconds": (lambda v: isinstance(v, dict) and all(HOOKS.get(k) and type(x) is int and 1 <= x <= 600 for k, x in v.items()), "an object of hook: 1 to 600"),
        "on_was": (lambda v: isinstance(v, str), "an old key"), "always": (lambda v: isinstance(v, bool), "true or false")}


def _manifest(folder, own):
    """One module.json, checked and complete. Reads text only and runs nothing."""
    m = {"name": folder.name, "title": folder.name, "folder": folder, "own": own, "replaces": own and (CORE / folder.name / "module.json").is_file(), "hooks": [], "settings": {}}
    try:
        _need(NAME.fullmatch(folder.name), "the folder name may have small letters, digits and - only")
        for f in [folder, *folder.iterdir()]:
            _need(f.resolve() == folder.parent.resolve() / f.relative_to(folder.parent), f"{f.name} is a link to another place")
        got = json.loads((folder / "module.json").read_text(encoding="utf-8"))
        _need(isinstance(got, dict), "module.json must be an object")
        _need(not (more := set(got) - set(KEYS)), f"unknown key: {', '.join(sorted(more))}")
        _need(got.get("title") and "about" in got, "title and about are missing")
        for k, v in got.items():
            _need(KEYS[k][0](v), f"{k} must be {KEYS[k][1]}")
        _need(set(got.get("install", {})) <= set(got.get("programs", [])), "install may only name what is in programs")
        code = folder / "module.py"
        found = set(re.findall(r"^def (\w+)\(", code.read_text(encoding="utf-8"), re.M)) if code.is_file() else set()
        hooks = [h for h in HOOKS if h in found]
        for f in got.get("flows", {}).values():
            _need((folder / f["file"]).is_file(), f"{f['file']} is missing")
        if (folder / "prompt.md").is_file():
            _need(len((folder / "prompt.md").read_text(encoding="utf-8").strip().splitlines()) <= 10, "prompt.md may have 10 lines at most")
        rules = dict(got.get("settings", {}))
        _need("on" not in rules, "settings.on: the name is taken")
        if "read" in hooks:
            rules["every"] = {"default": 60, **rules.get("every", {}), "type": "number", "min": 60, "max": 14400, "label": "Seconds between two checks"}
        return {"page": "module", "icon": "dot", "talks": [], "programs": [], "secrets": [], "needs": [], **m, **got, "hooks": hooks, "install": {} if own else got.get("install", {}), "on": got.get("on", False) and not own, "always": got.get("always", False) and not own,
                "settings": {k: _setting(k, r) for k, r in rules.items()}}
    except (OSError, ValueError, TypeError) as e:
        return {"page": "module", "icon": "dot", "talks": [], "programs": [], "secrets": [], "needs": [], "on": False, **m, "error": str(e)[:300]}


_found = None


def refresh():
    """Look at the folders again. The core calls it once each round, so a new or corrected module needs no restart."""
    global _found
    out = {}
    for base, own in ((CORE, False), (OWN, True)):  # yours comes last and replaces the whole module
        for f in sorted(base.iterdir()) if base.is_dir() else []:
            if (f / "module.json").is_file():
                out[f.name] = _manifest(f, own)
    _found = dict(sorted(out.items()))
    return _found


def modules():
    """{name: its manifest}, on or off. "error" is there when module.json cannot be used."""
    return _found if _found is not None else refresh()


# ---- settings and on/off

NONE = object()


def _old(path):
    at = config.CFG
    for k in path.split("."):
        at = at.get(k, NONE) if isinstance(at, dict) else NONE
    return at


def _saved(name):
    all_ = config.CFG.get("modules")
    mine = all_.get(name) if isinstance(all_, dict) else None
    return mine if isinstance(mine, dict) else {}


def _read(name, key):
    """(value, what is wrong with the one in the file or ""). The new place wins over the old one."""
    r = modules()[name]["settings"][key]
    v = _saved(name).get(key, NONE)
    if v is NONE and r.get("was") and (v := _old(r["was"])) is not NONE and r.get("times") and type(v) is int:
        v *= r["times"]
    if v is NONE:
        return copy.deepcopy(r["default"]), ""
    if key not in _saved(name) and r["type"] == "number" and type(v) is int and not r["min"] <= v <= r["max"]:  # before 1.0.1 nobody checked it. The nearest right one is closer to the wish than the default
        near = min(max(v, r["min"]), r["max"])
        return near, f"{name}.{key}: {v} is out of {r['min']} to {r['max']}. {near} is used"
    try:
        return copy.deepcopy(value(r, v)), ""
    except (ValueError, TypeError) as e:
        return copy.deepcopy(r["default"]), f"{name}.{key}: {e}. The default is used"


def setting(path):
    """setting("hours.from"): the value in flncli.json if it is right, else the default. Works when the module is off too."""
    name, _, key = path.partition(".")
    if key not in modules().get(name, {}).get("settings", {}):
        raise LookupError(f"no such setting: {path}")
    return _read(name, key)[0]


def _wanted(name):
    m, v = modules()[name], _saved(name).get("on", NONE)
    if m.get("always"):
        return True
    if v is NONE and m.get("on_was") and not m["own"]:
        v = _old(m["on_was"])
    if m.get("replaces"):  # "on": true was said about the first-class one, so it is not a yes to this code
        return v == "own"
    return v in (True, "own") if v is not NONE else m["on"]


def state(name, seen=()):
    """("on" | "off" | "needs" | "error", why)"""
    m = modules().get(name)
    if not m:
        return "error", "not found"
    if m.get("error"):
        return "error", m["error"]
    if not _wanted(name):
        return "off", ""
    if lack := [n for n in m["needs"] if n not in seen and state(n, (*seen, name))[0] != "on"]:
        return "needs", f"needs {', '.join(lack)}"
    if lack := [p for p in m["programs"] if not shutil.which(p)]:
        return "needs", f"needs the program {', '.join(lack)}"
    return "on", ""


def on(name):
    return state(name)[0] == "on"


def has(name):
    """Is this part of the core on? For code that is still in the core: without the folder of its module, or with a broken one, it works as before."""
    m = modules().get(name)
    return on(name) if m and not m.get("error") else _saved(name).get("on") is not False


def install(program):
    """{"about", "command" for this system or ""}, or None. Only a module.json of this repository can name a command, so no other folder can propose one."""
    found = next((r for m in modules().values() if (r := m.get("install", {}).get(program))), None)
    return found and {"about": found["about"], "command": found.get(sys.platform, "")}


def save(name, values, page=True):
    """Change settings of one module, or {"on": true}. From the page nothing that is `file_only` can change."""
    m = modules().get(name)
    if not m or m.get("error") or not isinstance(values, dict) or not values or set(values) - set(m["settings"]) - {"on"}:
        raise ValueError("unknown setting")
    if "on" in values and m["always"]:
        raise ValueError("this tool is always on")
    good = {}
    for k, v in values.items():
        if k != "on" and page and m["settings"][k]["file_only"]:
            raise ValueError(f"{k} can only be changed in {config.NAME}")
        good[k] = ("own" if _yes_no(v) and m["replaces"] else v) if k == "on" else value(m["settings"][k], v)
    config.STATE.mkdir(parents=True, exist_ok=True)
    with system.lock(config.STATE / ".settings.lock"):  # the same lock as config.save
        cfg = config.to_change(FILE)
        cfg.setdefault("modules", {}).setdefault(name, {}).update(good)
        system.save(FILE, "{\n" + ",\n".join(f"  {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}" for k, v in cfg.items()) + "\n}\n")
    config.CFG.update(config.fit(cfg))
    if good.get("on") is False:
        _next.pop(name, None)  # it reads at once when it is on again
        _code.pop(name, None)
        errors.pop(name, None)


# ---- calling a hook

_code, _stuck, _locks, _here = {}, {}, {}, threading.local()


def _load(name):
    with _locks.setdefault(name, threading.Lock()):
        if name not in _code:
            path = modules()[name]["folder"] / "module.py"
            full = f"flncli_module_{name.replace('-', '_')}"
            spec = importlib.util.spec_from_file_location(full, path, submodule_search_locations=[str(path.parent)])  # so `from . import other` works
            sys.modules[full] = mod = importlib.util.module_from_spec(spec)
            try:
                spec.loader.exec_module(mod)
            except BaseException:
                del sys.modules[full]
                raise
            _code[name] = mod  # only now, so a broken module is reported every time
        return _code[name]


def _run(name, hook, args):
    _here.name = name
    return getattr(_load(name), hook)(*args)


def _plain(x):
    """Only data goes in and out: no object, function or open file of a module can stay in the core."""
    return json.loads(json.dumps(x, ensure_ascii=False))


def _child(name, hook, args, seconds):
    """A hook of your own module runs in its own process, so it cannot reach the approvals in the memory of the page."""
    with subprocess.Popen([*system.PYTHON, str(config.HOME / "loader.py"), name, hook], cwd=config.ROOT, env={**os.environ, "FLNCLI_HOME": str(config.ROOT)}, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8", start_new_session=not system.WINDOWS) as p:
        try:
            got = p.communicate(json.dumps(args, default=lambda d: d.isoformat()), timeout=seconds)[0]
        except subprocess.TimeoutExpired:
            if system.WINDOWS:
                p.kill()
            else:
                os.killpg(p.pid, signal.SIGKILL)  # with everything it started
            raise TimeoutError(f"no answer after {seconds} s") from None
    try:
        got = json.loads(got)
    except ValueError:
        raise RuntimeError(f"it ended without an answer (code {p.returncode})") from None
    if "error" in got:
        raise RuntimeError(got["error"])
    return got["ok"]


def _serve(name, hook):
    """The other end of _child."""
    out = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)  # what the module prints must not mix with the answer
    try:
        args = json.loads(sys.stdin.read())
        if hook in ("tick", "working", "quiet"):
            args = [datetime.datetime.fromisoformat(x) if "T" in x else datetime.date.fromisoformat(x) for x in args]
        got = {"ok": _plain(_run(name, hook, args))}
    except BaseException as e:
        got = {"error": _clean(e)}
    out.write(json.dumps(got, ensure_ascii=False))
    out.flush()


def _clean(e):
    text = str(e) or type(e).__name__
    for v in _told:
        text = text.replace(v, "***")
    return text[:300]


def call(name, hook, *args):
    """The answer of one hook of a module that is on. Raises RuntimeError with a readable text when it fails or takes too long."""
    m = modules().get(name)
    if hook not in HOOKS or not m or hook not in m["hooks"] or not on(name):
        raise LookupError(f"{name} has no {hook} now")
    if hook == "clicked" and args[1].get("type") in ("allow", "deny"):
        raise PermissionError("the user's yes or no to a message is never given to a module")
    seconds, box = m.get("seconds", {}).get(hook, HOOKS[hook]), {}
    if hook == "command":  # in the user's terminal, not in the process of the page
        return _run(name, hook, args)

    def work():
        try:
            box["ok"] = _child(name, hook, args, seconds) if m["own"] else _plain(_run(name, hook, copy.deepcopy(args)))
        except BaseException as e:
            box["error"] = e
    try:
        old = _stuck.get((name, hook))
        if old and old.is_alive():
            raise TimeoutError("still not answering")
        t = threading.Thread(target=work, daemon=True)
        t.start()
        t.join(seconds + 2 if m["own"] else seconds)
        if t.is_alive():
            _stuck[name, hook] = t
            raise TimeoutError(f"no answer after {seconds} s")
        if "error" in box:
            raise box["error"]
    except BaseException as e:
        if isinstance(e, KeyboardInterrupt) and "error" not in box:
            raise
        errors[name] = {"hook": hook, "error": _clean(e), "at": datetime.datetime.now().astimezone().isoformat(timespec="seconds")}
        raise RuntimeError(f"{m['title']}: {_clean(e)}") from e
    if errors.get(name, {}).get("hook") == hook:
        errors.pop(name, None)
    return box["ok"]


def each(hook, *args):
    """{module: answer} of every module that is on and has this hook. One that fails is left out; its text is in `errors`."""
    out = {}
    for name, m in modules().items():
        if hook in m["hooks"] and on(name):
            try:
                out[name] = call(name, hook, *args)
            except RuntimeError:
                pass
    return out


# ---- what the core asks

_next, _answers = {}, {}


def sources(force=False):
    """{module: function} for the one-minute round, in the form of config.sources(). None = not its time yet. force: check everything now."""
    def source(name, m):
        def read():
            every = setting(f"{name}.every")
            if not force and 0 < _next.get(name, 0) - time.time() <= every:  # further away: the clock was wrong when it was written
                return None
            _next[name] = time.time() + min(every, 300)  # after a failure it tries again soon
            rows = call(name, "read")
            _next[name] = time.time() + every - 5  # a round is never exactly on time
            return rows
        read.__doc__, read.seconds = m["about"], m.get("seconds", {}).get("read", HOOKS["read"]) + 5
        return read
    return {n: source(n, m) for n, m in modules().items() if "read" in m["hooks"] and on(n)}


def _ask(name, hook, when, without):
    """One yes or no. Remembered for the same minute and settings, because the page asks it all the time."""
    if hook not in modules().get(name, {}).get("hooks", []) or not on(name):
        return without
    when = when.replace(second=0, microsecond=0, tzinfo=None) if isinstance(when, datetime.datetime) else when
    key = (name, hook, when, json.dumps([_read(name, k)[0] for k in modules()[name]["settings"]]))
    if key not in _answers:
        try:
            got = bool(call(name, hook, when))
        except RuntimeError:
            return without
        if len(_answers) > 1000:
            _answers.clear()
        _answers[key] = got
    return _answers[key]


def working(when=None):
    """Is it working time? A date without a time asks about the whole day. Without the module `hours`: always."""
    return _ask("hours", "working", when or datetime.datetime.now(), True)


def quiet(when=None):
    """Must notifications wait? Without the module `notify` there are none, so yes."""
    return _ask("notify", "quiet", when or datetime.datetime.now(), True)


def data(key):
    """{module: this key of its module.json} for the modules that are on, such as sends, tab, steps, kinds, talks, uses."""
    return {n: m[key] for n, m in modules().items() if m.get(key) and on(n)}


def flows():
    """The flows of the modules that are on, with the full path of their file."""
    return {k: {"name": k.capitalize(), **f, "file": str(modules()[n]["folder"] / f["file"])} for n, x in data("flows").items() for k, f in x.items()}


def prompt():
    """What the modules that are on add to the role of the assistant, always in the same order."""
    files = [m["folder"] / "prompt.md" for n, m in modules().items() if on(n)]
    return "\n\n".join(f.read_text(encoding="utf-8").strip() for f in files if f.is_file())


def words(language):
    """{English: translation} of the texts of the modules, also first-class ones that are off, because the list shows them.
    Not of your own ones that are off: they could give a button of the page another text."""
    out = {}
    for n, m in modules().items():
        if m["own"] and not on(n):
            continue
        try:
            got = json.loads((m["folder"] / f"{language}.json").read_text(encoding="utf-8"))
            out.update({k: v for k, v in got.items() if isinstance(v, str)})
        except (OSError, ValueError, AttributeError):
            pass
    return out


def listing():
    """Everything the settings pages show. Never the value of a secret."""
    out = []
    for name, m in modules().items():
        now, why = state(name)
        rows = []
        for k, r in m["settings"].items():
            v, wrong = _read(name, k)
            shown = {"value": v} if r["type"] != "json" else {"set": bool(v)}
            rows.append({"key": k, **{x: y for x, y in r.items() if x not in ("was", "times", "default")}, **shown, **({"wrong": wrong} if wrong else {})})
        out.append({"name": name, **{k: m[k] for k in ("title", "icon", "page", "own", "talks")}, "about": m.get("about", ""), "always": m.get("always", False), "state": now, "why": why, "settings": rows,
                    "programs": {p: bool(shutil.which(p)) for p in m["programs"]}, "install": {p: install(p) for p in m.get("install", {}) if not shutil.which(p)}, "secrets": {s: bool(_secret(s)) for s in m["secrets"]}, "failed": errors.get(name)})
    return out


def check(ask=True):
    """[(ok, module, text)] for `flncli check`: what is wrong in the folders and in flncli.json, then what the modules say themselves. ask=False: only the folders and the file. It runs no code of a module and looks up no secret."""
    out = []
    for name, m in modules().items():
        now, why = state(name)
        if now in ("error", "needs"):
            out.append((False, name, why))
        if now == "needs":
            out += [(False, name, f"to install {p}: {how['command']}" if how["command"] else f"{p}: {how['about']}") for p in m.get("install", {}) if not shutil.which(p) and (how := install(p))]
        if m.get("replaces") and _saved(name).get("on") is True:
            out.append((False, name, 'your own tool replaces the built-in one and is off. To turn it on, write "on": "own"'))
        out += [(False, name, wrong) for k in m["settings"] if (wrong := _read(name, k)[1])]
        out += [(False, name, f"unknown setting: {k}") for k in _saved(name) if k != "on" and k not in m["settings"] and not m.get("error")]
        out += [(False, name, f"the secret {s} is missing") for s in m["secrets"] if ask and now == "on" and not _secret(s)]
    given = config.CFG.get("modules", {})
    out += [(False, str(n), 'this must be an object, such as {"on": false}. It is ignored') for n, v in (given.items() if isinstance(given, dict) else ()) if not isinstance(v, dict)]
    out += [(False, str(n), "there is no such tool") for n in (given if isinstance(given, dict) else {}) if n not in modules()]
    if not ask:
        return out
    for name, lines in each("check").items():
        good = isinstance(lines or [], list) and all(isinstance(x, list) and len(x) == 2 for x in lines or [])
        out += [(bool(x[0]), name, str(x[1])) for x in lines or []] if good else [(False, name, "check() must return a list of (ok, text)")]
    return out + [(False, n, e["error"]) for n, e in errors.items() if e["hook"] == "check"]


def command(name, args):
    """Runs `flncli <name> …`. False when no module that is on has it, so the caller can go on."""
    if "command" not in modules().get(name, {}).get("hooks", []) or not on(name):
        return False
    call(name, "command", args)
    return True


# ---- secrets

_told = set()


def _secret(name):
    if os.environ.get(name):
        return os.environ[name]
    line = ["security", "find-generic-password", "-s", "flncli", "-a", name, "-w"] if system.MAC else ["secret-tool", "lookup", "service", "flncli", "name", name]
    if system.WINDOWS or not shutil.which(line[0]):
        return ""
    try:
        return subprocess.run(line, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def secret(name):
    """For a hook: a secret that its own module.json names, from the environment, then from the system's key store."""
    who = getattr(_here, "name", None)
    if name not in modules().get(who, {}).get("secrets", []):
        raise PermissionError(f"{name} is not in the secrets of this module")
    v = _secret(name)
    if not v:
        raise LookupError(f"the secret {name} is missing")
    _told.add(v)
    return v


if __name__ == "__main__":
    import loader  # the one that the module will import too
    loader._serve(*sys.argv[1:3])
