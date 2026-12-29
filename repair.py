"""A damaged file of the state folder gets its newest readable version back from the backups. The damaged one is never deleted: it goes to state/archive/damaged."""
import datetime
import json
import os
import re
import zipfile
import zlib

import config
import system

DAMAGED = config.STATE / "archive" / "damaged"


def name(path):
    """What a file is called in the zip of a backup, so that one can be unpacked in the flncli folder."""
    return next((f"{n}{path.relative_to(d).as_posix()}" for n, d in (("", config.ROOT), ("state/", config.STATE)) if path.is_relative_to(d)), path.name)


def newest(path, good=lambda c: isinstance(c, dict)):
    """(content, day) of the newest version in the backups that is still good, or (None, "")."""
    for f in sorted((config.STATE / "backup").glob("*.zip"), reverse=True):
        try:
            with zipfile.ZipFile(f) as z:
                c = json.loads(z.read(name(path)))
        except (OSError, ValueError, KeyError, EOFError, zlib.error, zipfile.BadZipFile):  # not in it, or damaged too
            continue
        if good(c):
            return c, f.stem
    return None, ""


def away(path):
    """Move a damaged file out of the way. Returns where it is now."""
    DAMAGED.mkdir(parents=True, exist_ok=True)
    stem = f"{path.stem}-{datetime.datetime.now():%Y%m%d-%H%M%S}"
    to = next(p for n in range(1, 1000) if not (p := DAMAGED / f"{stem}{f'-{n}' if n > 1 else ''}{path.suffix}").exists())
    os.replace(path, to)
    return to


def own(path):
    """A file of flncli itself was damaged: go on with its last backup, so news comes twice rather than never. {} when no backup has it."""
    c, _ = newest(path)
    away(path)
    if c is not None:
        system.save(path, json.dumps(c, ensure_ascii=False))
    return c or {}


def lately(hours=24):
    """{file: when} of flncli's own files that `own` had to bring back."""
    out, since = {}, datetime.datetime.now() - datetime.timedelta(hours=hours)
    for p in sorted(DAMAGED.glob("*.json")):
        if m := re.fullmatch(r"(news|watch)-(\d{8}-\d{6})(-\d+)?", p.stem):
            at = datetime.datetime.strptime(m[2], "%Y%m%d-%H%M%S")
            if at > since:
                out[f"{m[1]}.json"] = at.astimezone().isoformat(timespec="seconds")
    return out
