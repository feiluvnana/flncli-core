"""What the helpers of a chat do right now, from the files that Claude Code writes about them. They are only read.

A chat is ~/.claude/projects/<folder>/<id>.jsonl. Each helper has <id>/subagents/agent-*.jsonl and agent-*.meta.json, whose `finished`
is there only after a normal end. Nobody promised this format: what is missing or different gives no row, and progress.py goes by time alone."""
import contextlib
import datetime
import itertools
import json
import re
from pathlib import Path

import config
import stats

GONE = 30  # minutes without a sign after which a helper counts as ended. One that was killed never gets `finished`
TAIL = 200_000  # bytes. A file can have many megabytes, so only its end is read, and then only what is new
WORDS = {"Read": "Reading files", "Grep": "Searching the files", "Glob": "Searching the files", "Edit": "Changing files", "Write": "Changing files"}  # tools that don't say what for
_log, _first, _last, _sums = {}, {}, {}, {}  # file -> what was read of it
SUMMARY = b'"subtype":"compact_boundary"'  # stands in the file for each summary. In a text its quotes would be escaped
LONG = 2  # summaries after which a helper should hand back


def _new(path, at, size):
    """The whole lines from `at` on, and where they end."""
    with path.open("rb") as f:
        f.seek(at)
        data = f.read(size - at)
    data = data[:data.rfind(b"\n") + 1]
    return data.split(b"\n"), at + len(data)


def _chats():
    """The ids of the chats flncli started, oldest first. "" is one of another agent, whose helpers can't be seen."""
    size = stats.LOG.stat().st_size
    at, ids = _log.get(stats.LOG, (0, []))
    if size != at:
        lines, at = _new(stats.LOG, *((at, size) if size > at else (0, size)))
        ids = [] if size < _log.get(stats.LOG, (0,))[0] else list(ids)
        for line in lines:
            if b'"kind": "chat"' in line:
                with contextlib.suppress(ValueError):  # cut off when the computer stopped
                    x = json.loads(line)
                    ids.append(x.get("id") or "" if x.get("agent") == "claude" else "")
        _log[stats.LOG] = (at, ids)
    return ids


def _task(path):
    """The first message a helper got, and when. It never changes."""
    if path not in _first:
        with path.open(encoding="utf-8", errors="replace") as lines:
            for d in map(json.loads, itertools.islice(lines, 50)):
                if d.get("type") == "user" and not d.get("isMeta"):
                    text = d["message"]["content"]
                    at = datetime.datetime.fromisoformat(d["timestamp"].replace("Z", "+00:00")).astimezone().isoformat(timespec="seconds")
                    _first[path] = (text if isinstance(text, str) else "\n".join(x.get("text") or "" for x in text), at)
                    break
            else:
                raise ValueError("no message yet")
    return _first[path]


def _doing(path, size):
    """What its last step says about itself, or ""."""
    at, doing = _last.get(path, (0, ""))
    if size != at:
        lines, at = _new(path, max(at if size > at else 0, size - TAIL), size)
        for line in lines:
            if b'"tool_use"' not in line:
                continue
            try:
                d = json.loads(line)
            except ValueError:  # its start was cut off
                continue
            for x in d["message"]["content"] if d.get("type") == "assistant" else []:
                if x.get("type") == "tool_use":
                    doing = " ".join(str(x["input"].get("description") or WORDS.get(x.get("name"), "")).split())[:120]
        _last[path] = (at, doing)
    return doing


def _full(path, size):
    """How often its conversation was summarized. The whole file is searched once, and then only what is new."""
    at, n = _sums.get(path, (0, 0))
    if size < at:
        at, n = 0, 0
    with path.open("rb") as f:
        f.seek(at)
        for line in f:
            if not line.endswith(b"\n"):
                break
            at, n = at + len(line), n + (SUMMARY in line.replace(b'": "', b'":"'))
    _sums[path] = (at, n)
    return n


def folder():
    """Where Claude Code keeps the chats of the work folder."""
    return Path.home() / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(config.WORK))


def last_sign():
    """When something was last written in the newest chat itself, or 0."""
    try:
        return (folder() / f"{_chats()[-1] or '-'}.jsonl").stat().st_mtime
    except (OSError, ValueError, IndexError, AttributeError, TypeError):
        return 0


def look(back=0, chat=""):
    """The helpers of the newest chat, of the one `back` chats before it, or of `chat`: [{"id", "task", "since", "doing", "at", "ended", "finished", "name", "full"}]."""
    try:
        files = list((folder() / (chat or _chats()[-1 - back] or "-") / "subagents").glob("agent-*.jsonl"))
    except (OSError, ValueError, IndexError, AttributeError, TypeError):
        return []
    out = []
    for path in files:
        try:
            meta, s = path.with_suffix(".meta.json"), path.stat()
            about = json.loads(meta.read_text(encoding="utf-8")) if meta.exists() else {}
            finished = about.get("finished") is True and s.st_mtime < meta.stat().st_mtime + 5  # one that got another message goes on
            at = datetime.datetime.fromtimestamp(s.st_mtime).astimezone()
            silent = (datetime.datetime.now().astimezone() - at).total_seconds() / 60
            (task, since), name = _task(path), " ".join(str(about.get("description") or "").split())[:120]
            ended = finished or silent >= GONE
            out.append({"id": path.stem.removeprefix("agent-"), "full": 0 if ended else _full(path, s.st_size), "task": task, "since": since, "doing": _doing(path, s.st_size) or name, "at": at.isoformat(timespec="seconds"),
                        "ended": ended, "finished": finished, "name": name})
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return out


def of(key, rows):
    """The helper that got this item: one that runs, else the last one. None when no first message names the item."""
    if key.isalpha():  # such as "report": also a normal word of any message
        return None
    word = re.compile(rf"(?<![A-Za-z0-9_.-]){re.escape(key)}(?![A-Za-z0-9_-]|\.[A-Za-z0-9_])")
    return max((x for x in rows if word.search(x["task"])), key=lambda x: (not x["ended"], x["at"]), default=None)
