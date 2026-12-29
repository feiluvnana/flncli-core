"""The chats with the assistant: state/chats/<id>.jsonl, one file for each. The user goes on with any of them, or starts a new one.

The messages are the lines of the item `chat` (history.py). `sync` copies the ones not stored yet, so it both imports what was
there before and keeps what comes later. The history and its archive are only read. A line with `chat` belongs to that session.
One without it, such as from the terminal, goes to the session used last, or starts a new one when the user writes after GAP
hours of silence. So a late answer stays with its question.
"""
import collections
import datetime
import json
import re

import config
import history
import system

KEY = "chat"
GAP = 3  # hours
TOPIC = 60  # characters
ID = re.compile(r"\d{8}-\d{6}(-\d+)?")


def _dir():
    return config.STATE / "chats"


def _lines(path):
    if not path.exists():
        return []
    out = []
    for text in path.read_text(encoding="utf-8").splitlines():
        try:
            x = json.loads(text)
        except ValueError:  # cut off when the computer stopped
            continue
        if isinstance(x, dict) and x.get("kind") and x.get("by"):
            out.append(x)
    return out


def _time(x):
    try:
        return datetime.datetime.fromisoformat(x["at"]).astimezone()
    except (KeyError, TypeError, ValueError):
        return datetime.datetime.fromtimestamp(0).astimezone()


def _silent(since, now):
    return (now - _time(since)).total_seconds() > GAP * 3600


def _files():
    """The session files, oldest first."""
    found = [p for p in _dir().glob("*.jsonl") if ID.fullmatch(p.stem)]
    return sorted(found, key=lambda p: [int(n) for n in p.stem.split("-")])


def _new_file(x):
    stem = _time(x).strftime("%Y%m%d-%H%M%S")
    path, n = _dir() / f"{stem}.jsonl", 1
    while path.exists():
        n += 1
        path = _dir() / f"{stem}-{n}.jsonl"
    return path


def sync():
    """Store the chat lines which are in no session yet. Returns how many."""
    _dir().mkdir(parents=True, exist_ok=True)
    with system.lock(config.STATE / ".chats.lock"):
        files = _files()
        have = collections.Counter(json.dumps(x, sort_keys=True) for p in files for x in _lines(p))
        new = []
        # tidy moves old lines of the history to the archive, so both are read
        for x in _lines(config.STATE / "archive" / f"history-{KEY}.jsonl") + _lines(history.path(KEY)):
            same = json.dumps(x, sort_keys=True)
            if have[same]:
                have[same] -= 1
            elif x["kind"] != "seen":  # opening the page is not a message
                new.append(x)
        last, path = max(((x[-1], p) for p in files if (x := _lines(p))), key=lambda e: _time(e[0]), default=(None, None))
        for x in sorted(new, key=_time):
            if ID.fullmatch(str(x.get("chat") or "")):
                path = _dir() / f"{x['chat']}.jsonl"
            elif not last or x["by"] == "you" and x["kind"] in ("note", "said") and _silent(last, _time(x)):
                path = _new_file(x)
            before = path.read_text(encoding="utf-8") if path.exists() else ""
            if before and not before.endswith("\n"):
                before += "\n"
            system.save(path, before + json.dumps(x, ensure_ascii=False) + "\n")
            last = x
        return len(new)


def _topic(lines):
    texts = [x for x in lines if str(x.get("text") or "").strip()]
    first = next((x for x in texts if x["by"] == "you"), texts[0] if texts else None)
    if not first:
        return ""
    text = str(first["text"]).strip().splitlines()[0]
    text = re.sub(r"https?://\S+\s*", "", text).strip() or text  # a link says little in a title
    return text if len(text) <= TOPIC else text[:TOPIC - 1].rstrip() + "…"


def sessions():
    """All sessions, the one used last first: {"id", "at", "last", "topic", "count", "open"}. `open`: a message without a chat goes into it."""
    sync()
    out = []
    for path, lines in sorted(((p, x) for p in reversed(_files()) if (x := _lines(p))), key=lambda e: _time(e[1][-1]), reverse=True):
        out.append({"id": path.stem, "at": lines[0].get("at", ""), "last": lines[-1].get("at", ""), "topic": _topic(lines), "count": len(lines),
                    "open": not out and not _silent(lines[-1], datetime.datetime.now().astimezone())})
    return out


def place(chat, at):
    """The id of the session where a message of the user goes, and whether it is a new one. `chat`: an id, "new", or nothing for the one in use."""
    found = sessions()
    if chat and chat != "new":
        if chat not in [s["id"] for s in found]:
            raise ValueError("this chat is not there any more")
        return chat, False
    if not chat and found and found[0]["open"]:
        return found[0]["id"], False
    return _new_file({"at": at}).stem, True


def before(session, n=6, cut=400):
    """The last messages of a session in short, for an assistant that may not know them."""
    said = [(x["by"], " ".join(str(x.get("text") or "").split())) for x in read(session)]
    return [f"{by}: {t if len(t) <= cut else t[:cut] + ' [...]'}" for by, t in said if t][-n:]


def read(session):
    """The lines of one session, oldest first, in the form of history.read. [] for an unknown id."""
    if not ID.fullmatch(session):
        return []
    sync()
    lines = _lines(_dir() / f"{session}.jsonl")
    for x in lines:
        if x["by"] == "agent" and not x.get("why") and (x["kind"] in history.WHY or x.get("turn") == "you"):
            x["gap"] = True
    return lines
