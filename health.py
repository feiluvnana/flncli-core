"""What is not healthy in flncli right now, from real state only. The page and `flncli check` show the same list; when all is well it is empty.

A row is {"id", "what", "do", "since"}: what is wrong, what helps, and since when ("" when nobody knows). It is gone as soon as the cause is gone."""
import contextlib
import datetime
import shutil

import config
import repair

DISK, BACKUP, TOLD = 500_000_000, 2, 1  # bytes free; days since the last backup; hours a check that had to be started again stays in the list
NAMES = {"github": "GitHub", "slack": "Slack"}


def _iso(stamp):
    return datetime.datetime.fromtimestamp(stamp).astimezone().isoformat(timespec="seconds")


def _ago(at):
    """Hours since an ISO time."""
    return (datetime.datetime.now().astimezone() - datetime.datetime.fromisoformat(at)).total_seconds() / 3600


def damaged():
    """The items whose file cannot be read: [(name of the file, key, since)]."""
    import board
    out = []
    for path in sorted(config.STATE.glob("*.json")):
        if path.name not in board.NO_ITEMS and board.flaw(path) == board.DAMAGED:
            out.append(row(path))
    return out


def row(path):
    try:
        return path.name, path.stem, _iso(path.stat().st_mtime)
    except OSError:
        return path.name, path.stem, ""


def _disk(add):
    try:
        left = shutil.disk_usage(config.STATE if config.STATE.exists() else config.ROOT).free
    except OSError:
        return
    if left < DISK:
        add("disk", f"The disk is almost full: {left // 1_000_000} MB are free", "Make room. Without it flncli cannot save what you do")


def _setup(add):
    if config.WRONG["file"]:
        add("setup", f"flncli.json cannot be read: {config.WRONG['file']}", "Correct it. Until then the settings from before count")
    for n, x in enumerate(config.odd()):
        add(f"setup:{n}", f"flncli.json: {x}", "Correct it. Until then this part does not count")


def _check(add, gh):
    """The check in the process of the page. `gh` is None in a command."""
    if gh is None:
        return
    if gh.thread and not gh.thread.is_alive() or gh.rescued > gh.RESCUES:
        add("check", "The check for new work stopped", "Restart flncli", (gh.rescue or {}).get("at", ""))
    elif gh.rescue and _ago(gh.rescue["at"]) < TOLD:
        add("check", "The check for new work stopped, and flncli started it again", "Nothing. If it happens again, restart flncli", gh.rescue["at"])
    for name in sorted(k for k, n in list(gh.fails.items()) if n >= 3):
        add(f"source:{name}", "The check for new work fails" if name == "check" else f"{NAMES.get(name, name)} cannot be read", "The error is in Settings, Tools", gh.since.get(name, ""))
    for name, x in list(gh.parts.items()):  # the check goes on meanwhile
        add(f"part:{name}", f"A part of the check fails: {name}", x["error"], x["since"])
    if (r := getattr(gh, "runner", None)) and r.trouble:
        add("workflows", "The workflows stopped", r.trouble)
    if gh.shown:
        add("icon", "The icon cannot show what is new", gh.shown["error"], gh.shown["since"])


def _backup(add, gh):
    days = [_iso(p.stat().st_mtime) for p in (config.STATE / "backup").glob("*.zip")]
    if gh is not None and (not gh.looked or _ago(gh.looked) > 0.25):  # the computer just woke up, and the first check makes one
        return
    if days and _ago(at := max(days, key=datetime.datetime.fromisoformat)) > BACKUP * 24:
        add("backup", f"The last backup is from {at[:10]}", "Restart flncli. It makes one every day while it runs", at)


def now(gh, items=None):
    """The list. `items`: what `damaged` says, when the caller read all items anyway."""
    out = []
    add = lambda id_, what, do, since="": out.append({"id": id_, "what": what, "do": do, "since": since})
    _disk(add)
    _setup(add)
    _check(add, gh)
    for file, key, since in damaged() if items is None else items:
        add(f"item:{key}", f"{file} is damaged", f"Ask your assistant to run: flncli board repair {key}", since)
    with contextlib.suppress(OSError):  # an old one is just being removed
        _backup(add, gh)
    for file, at in repair.lately().items():
        add(f"own:{file}", f"{file} was damaged, so flncli went on with its last backup", "Nothing. Some news may come twice, and some may be missing: `flncli board news` lists all there is", at)
    return out
