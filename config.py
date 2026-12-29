"""Finds your flncli folder and reads its flncli.json.

The core knows nothing about you or your work. Everything specific is in that folder, which `flncli setup` creates.
"""
import importlib.util
import json
import os
import re
import shutil
import sys
from pathlib import Path

import system

HOME = Path(__file__).resolve().parent
USER = Path.home() / ".config" / "flncli" / "config.json"
NAME = "flncli.json"


def _find():
    """FLNCLI_HOME, then the folder from `flncli use`. Never the folder you are in: a setup can run code, and a downloaded folder may bring one."""
    if os.environ.get("FLNCLI_HOME"):
        return Path(os.environ["FLNCLI_HOME"]).expanduser()
    try:
        return Path(json.loads(USER.read_text())["home"])
    except (ValueError, TypeError):  # it is there, so this is no new user
        raise LookupError(f"{USER} is damaged. Run: flncli use <your flncli folder>") from None
    except (OSError, KeyError):
        raise LookupError("No flncli folder yet. Run: flncli setup") from None


def use(folder):
    root = Path(folder).expanduser().resolve()
    if not (root / NAME).exists():
        sys.exit(f"{root / NAME} does not exist. To create one: flncli setup {folder}")
    system.save(USER, json.dumps({"home": str(root)}))
    print(f"flncli now uses {root}")


def create(folder):
    """The smallest folder that works. The setup chat fills in the rest."""
    root = Path(folder).expanduser().resolve()
    if not (root / NAME).exists():
        system.save(root / NAME, json.dumps({"settings": {"github_on": bool(shutil.which("gh"))}}, indent=2) + "\n")
        if not (root / ".gitignore").exists():
            system.save(root / ".gitignore", "state/\n__pycache__/\n")
    use(root)


# the parts of flncli.json that everything needs in this form. A part in another form is left out and named, so it stops nothing else
FORMS = {**dict.fromkeys(("settings", "modules", "agents", "flows", "commands", "models", "limits"), (dict, "an object")), **dict.fromkeys(("state_dir", "work_dir", "sources", "lessons", "reminder", "follow_up"), (str, "text")),
         "routines": (list, "a list")}
WRONG = {"file": "", "parts": []}  # what is wrong with flncli.json now, for the page and `flncli check`


def fit(cfg, say=True):
    """flncli.json without the parts that nothing can use. The file itself is not changed. say: this is the setup of now, so the page tells what is wrong."""
    bad = [f"{k} must be {word}" for k, (form, word) in FORMS.items() if k in cfg and not isinstance(cfg[k], form)]
    out = {k: v for k, v in cfg.items() if k not in FORMS or isinstance(v, FORMS[k][0])}
    if "flows" in out:
        good = {k: v for k, v in out["flows"].items() if isinstance(v, dict) and all(isinstance(v.get(x, ""), str) for x in ("name", "file", "skill"))}
        bad += [f"flow {k} must be an object with file or skill" for k in out["flows"] if k not in good]
        out["flows"] = good
    if say:
        WRONG.update(file="", parts=bad)
    return out


def read(path):
    """flncli.json as an object. ValueError says what is wrong and in which line."""
    try:
        cfg = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as e:
        raise ValueError(f"line {e.lineno}, column {e.colno}: {e.msg}" if e.doc.strip() else "it is empty") from None
    if not isinstance(cfg, dict):
        raise ValueError("it must be one object: { ... }")
    return cfg


ROOT = _find().resolve()  # your folder
try:
    CFG = fit(read(ROOT / NAME))
except FileNotFoundError:
    sys.exit(f"{ROOT / NAME} is not there. To use another folder: flncli use <folder>. To make a new one: flncli setup <folder>")
except (OSError, ValueError) as e:
    sys.exit(f"Cannot read {ROOT / NAME}: {e}\nCorrect the file, or take it from the newest zip in the backup folder of your state folder")
WORK = (ROOT / Path(CFG.get("work_dir", ".")).expanduser()).resolve()  # where the agent works, such as your code folder
STATE = ROOT / CFG.get("state_dir", "state")
LEARNED, LEARNED_MAX = ROOT / "learned.md", 6000  # lasting wishes of the user, part of every chat


def _number(low, high):
    def check(v):
        if isinstance(v, bool) or not isinstance(v, int) or not low <= v <= high:
            raise ValueError(f"use a whole number from {low} to {high}")
        return v
    return check


def _yes_no(v):
    if not isinstance(v, bool):
        raise ValueError("use yes or no")
    return v


def _word(v):
    if not isinstance(v, str) or len(v) > 60 or v.startswith("-"):
        raise ValueError("this value is not usable")
    return v.strip()


def _languages(v):
    out = [x.strip() for x in v if isinstance(x, str) and x.strip()] if isinstance(v, list) else []
    if not out:
        raise ValueError("write at least one language")
    if wrong := [x for x in out if len(x) > 40 or re.search(r"[^\w\s()'’.\u0300-\u036f\u0900-\u0dff\u0e00-\u0fff-]", x)]:
        raise ValueError(f"not a language name: {wrong[0][:40]}")
    return out


def interfaces():
    """{code: name} of the languages the page itself can speak. English needs no file; each other one is lang/<code>.json"""
    out = {"en": "English"}
    for f in sorted((HOME / "lang").glob("*.json")):
        out[f.stem] = json.loads(f.read_text(encoding="utf-8")).get("English", f.stem)
    return out


def _interface(v):
    if v not in interfaces():
        raise ValueError(f"the page speaks: {', '.join(interfaces())}")
    return v


# What the Settings tab may change. Paths and commands are left out on purpose: the page must not be able to run something new
SETTINGS = {"agent": _word, "assistant_model": _word, "languages": _languages, "interface": _interface, "usage_on": _yes_no, "check_seconds": _number(60, 3600),
            "slack_on": _yes_no, "slack_minutes": _number(5, 240), "notify": _yes_no,
            "github_on": _yes_no,
            "nudge_days": _number(0, 60), "review_days": _number(0, 60), "review_limit": _number(0, 20),
            "quiet_from": _number(0, 24), "quiet_to": _number(0, 24)}
DEFAULTS = {"agent": "claude", "assistant_model": "normal", "languages": ["Vietnamese", "English"], "interface": CFG.get("interface", "vi"), "usage_on": True, "check_seconds": 60,
            "slack_on": False, "slack_minutes": 10, "notify": True, "github_on": True,
            "nudge_days": 3, "review_days": 1, "review_limit": 0, "quiet_from": 21, "quiet_to": 8}


# Where a key of 1.0.0 is now, when that module is there. Without its folder, or with a broken one, the old key counts as before
MOVED = {"github_on": "github.on", "review_days": "github.review_days", "github_probe": "github.probe", "slack_on": "slack.on", "slack_minutes": "slack.minutes",
         "slack_groups": "slack.groups", "slack_named_only": "slack.named_only", "slack_bots": "slack.bots", "watch": "feeds.places",
         "notify": "notify.on", "quiet_from": "notify.quiet_from", "quiet_to": "notify.quiet_to", "usage_on": "usage.on", "review_limit": "work.review_limit",
         "nudge_days": "work.nudge_days", "checklists": "work.checklists", "text_rules": "work.text_rules", "daily": "daily.form", "memory": "memory.places"}


def _moved(key):
    """(module, its key), or None when the old key counts."""
    import loader  # it imports this file
    name, _, k = MOVED.get(key, "").partition(".")
    m = loader.modules().get(name)
    return (name, k) if m and not m.get("error") and (k == "on" or k in m["settings"]) else None


def setting(name):
    if at := _moved(name):
        import loader
        m = loader.modules()[at[0]]
        if at[1] != "on":
            return loader.setting(".".join(at))
        return loader.on(at[0]) and not (m["own"] and "read" in m["hooks"])  # a module of yours that reads GitHub or Slack itself replaces the built-in reader
    v = CFG.get("settings", {}).get(name, DEFAULTS[name])
    return v if fits(name, v) else DEFAULTS[name]


def fits(name, v):
    """Is it at least of the right kind? An edit by hand may be outside the limits of the page, but text instead of a number stops what counts with it."""
    if isinstance(DEFAULTS[name], bool):
        return True  # everything is a yes or a no
    if not isinstance(DEFAULTS[name], int):
        return type(v) is type(DEFAULTS[name]) and (name != "languages" or bool(v) and all(isinstance(x, str) for x in v))
    return type(v) in (int, float) and 0 <= v < 1e6 and (v >= 1 or name != "check_seconds")


def odd():
    """What is wrong with flncli.json, although it can be read: the default counts there."""
    given = CFG.get("settings", {})
    return WRONG["parts"] + [f"settings.{k} has a value that cannot be used: {json.dumps(given[k])[:60]}" for k in DEFAULTS if k in given and not _moved(k) and not fits(k, given[k])]


def given(key, default):
    """What only flncli.json can say, such as `watch` or `daily`: from its module, else from the old key."""
    if at := _moved(key):
        import loader
        return loader.setting(".".join(at))
    return CFG.get(key, default)


RESTART = ("work_dir", "state_dir", "sources", "agents", "models", "limits", "interface")  # read once, when the program starts


def adopt(cfg):
    """Take over what works without a restart. Of `sources` only that it is gone: new code runs after a click or a restart, never because a file changed."""
    global _mod
    for k in [k for k in {*CFG, *cfg} if k not in RESTART]:
        if k not in cfg:
            CFG.pop(k, None)
        elif k not in ("settings", "modules") or isinstance(cfg[k], dict):
            CFG[k] = cfg[k]
    if not cfg.get("sources") and CFG.pop("sources", None):
        _mod = None


def take(cfg):
    """Go on with this content of flncli.json. A part that cannot be used stays as it was."""
    good = fit(cfg)
    adopt({**{k: CFG[k] for k in cfg if k not in good and k in CFG}, **good})


def renew(cfg):
    """Load your sources again, after the user agreed to them on the page. Also what they import from your folder, or its old text would go on working."""
    global _mod
    CFG.pop("sources", None)
    if cfg.get("sources"):
        CFG["sources"] = cfg["sources"]
    for name, m in list(sys.modules.items()):
        path = Path(getattr(m, "__file__", None) or HOME)
        if ROOT in path.parents and HOME not in path.parents:
            del sys.modules[name]
    _mod = None


_at = None  # when the files below were changed the last time


def fresh():
    """Did another process change your setup? Then use it now, not at the next round."""
    global _at
    at = [p.stat().st_mtime_ns if p.exists() else 0 for p in (ROOT / NAME, STATE / ".changed")]  # the second is touched by a command that changed your setup
    if at == _at:
        return False
    _at = at
    reread()
    import loader
    loader.refresh()
    return True


def reread():
    """The setup as it is in the file now, so an edit by hand needs no restart. A file that cannot be read changes nothing."""
    STATE.mkdir(parents=True, exist_ok=True)
    with system.lock(STATE / ".settings.lock"):
        try:
            cfg = read(ROOT / NAME)
        except (OSError, ValueError) as e:
            WRONG["file"] = str(e)
            return
        take(cfg)


def save(new):
    if not new or set(new) - set(SETTINGS):
        raise ValueError("unknown setting")
    good = {k: SETTINGS[k](v) for k, v in new.items()}
    moved = {}
    for k, at in [(k, at) for k in good if (at := _moved(k))]:
        moved.setdefault(at[0], {})[at[1]] = good.pop(k)
    if moved:
        import loader
        for name, values in moved.items():  # before the lock below: it takes the same one
            loader.save(name, values)
    if not good:
        return
    path = ROOT / NAME
    STATE.mkdir(parents=True, exist_ok=True)
    with system.lock(STATE / ".settings.lock"):  # two changes at the same moment must both survive
        cfg = to_change(path)
        cfg.setdefault("settings", {}).update(good)
        system.save(path, "{\n" + ",\n".join(f"  {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}" for k, v in cfg.items()) + "\n}\n")
    take(cfg)  # and not the whole file: new code in it runs after a click or a restart only


def to_change(path):
    """flncli.json for a change of the page. One that is damaged is never written over."""
    try:
        cfg = read(path)
    except ValueError as e:
        raise ValueError(f"not saved. {NAME} cannot be read: {e}") from None
    if odd_ := [k for k in ("settings", "modules") if not isinstance(cfg.get(k, {}), dict)]:
        raise ValueError(f"not saved. {odd_[0]} in {NAME} must be an object")
    return cfg


def flows():
    """Your flows on top of those of the modules and the built-in one. A flow is a skill or a file with instructions, plus a tab on the page."""
    import loader
    out = {"work": {"name": "Work", "file": str(HOME / "flows" / "work.md")}, **loader.flows()}
    for k, v in CFG.get("flows", {}).items():
        if k == "practice":  # a setup from before 1.0.1. Questions are part of a task now
            continue
        out[k] = {"name": k.capitalize(), **out.get(k, {}), **v}
        if v.get("skill"):
            out[k].pop("file", None)
        elif v.get("file"):
            out[k]["file"] = str(ROOT / v["file"])
    return out


_mod = None


def _project():
    global _mod
    if _mod is None and CFG.get("sources"):
        path = (ROOT / CFG["sources"]).resolve()
        if str(path.parent) not in sys.path:
            sys.path.insert(0, str(path.parent))
        spec = importlib.util.spec_from_file_location("project_sources", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _mod = mod  # only now, so a broken script is reported every time
    return _mod


def reader():
    """Your optional read(url): the text of a ticket, for recaps and translations."""
    try:
        return getattr(_project(), "read", None)
    except (Exception, SystemExit):  # `sources` reports it. The page must stay up
        return None


def sources():
    """Your own sources: {name: function}. A function returns {id: row}, or None when it has nothing to read now."""
    import loader
    import ready
    return {**(ready.sources() if loader.has("feeds") else {}), **getattr(_project(), "SOURCES", {})}
