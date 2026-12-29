#!/usr/bin/env python3
"""Moves what has gone stale out of the way, by fixed rules, with no model. Nothing is deleted: it goes to state/archive.

  flncli tidy     run the rules now, and print what was moved and what needs judgement

  old practice rounds   a question of an earlier round with no choices, an older copy of the same question,
                        or one left unanswered for UNANSWERED days
  daily note            a note of an earlier day that was never closed is closed
  finished items        stage done but still somebody's turn: closed. The `now` line of a finished item is removed
  history               only the newest HISTORY lines of an item stay
  doubles               two open items about the same PR, ticket or Slack thread become one. The other goes to the archive,
                        and its text, links and history go to the one that stays
  notes of the hunt     older than HUNT days; recaps older than RECAPS days

What no rule can decide (is this text still true?) is only listed. The assistant is asked to look at it with one
small helper, at most once a day. "tidy": false in the config turns the asking off.
"""
import datetime
import json
import os
import re

import config
import practice
import system

ASK = "Also, when what waits is handled: some of what flncli shows may be out of date. Start one small helper for it: it runs `flncli tidy`, checks each listed item at its source and corrects only what it verified."
UNANSWERED, DONE, HISTORY, HUNT, RECAPS = 14, 1, 500, 7, 30
# days without a change before an item is worth a look, by whose turn it is
QUIET = {"claude": 1, "you": 5, "others": 5}
CANDIDATE = 14
JAPANESE = re.compile("[\u3040-\u30ff\u4e00-\u9fff]")


def _now():
    return datetime.datetime.now().astimezone()


def _age(stamp):
    """Days since an ISO time. 0 if it can't be read, so nothing expires by mistake."""
    try:
        return (_now() - datetime.datetime.fromisoformat(stamp).astimezone()).total_seconds() / 86400
    except (TypeError, ValueError):
        return 0


def _archive():
    path = config.STATE / "archive"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _log(entry):
    """What was changed in an item, with the old value, so it can be put back."""
    with open(_archive() / "tidy.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"at": _now().isoformat(timespec="seconds"), **entry}, ensure_ascii=False) + "\n")


def _items():
    import board
    for path in sorted(config.STATE.glob("*.json")):
        c = board.load(path)
        if c and c.get("kind") != "news":
            yield c


def _past():
    """Questions of rounds that were replaced."""
    if not practice.PAST.exists():
        return []
    rounds = {c["key"]: c.get("round") or (c.get("since", "") if c.get("kind") == "practice" else "") for c in _items()}
    with system.lock(config.STATE / ".lock"):
        rows = json.loads(practice.PAST.read_text())
        gone, newest, cards, found = {}, set(), practice.load(), 0
        for i, q in rows.items():
            if not q.get("question"):
                if full := practice.with_text(q, cards):
                    rows[i], found = full, found + 1
                else:
                    gone[i] = q
        for i, q in sorted(rows.items(), key=lambda x: x[1].get("at", ""), reverse=True):
            if i in gone:
                continue
            same = (q.get("from"), q.get("question"))
            known = q.get("from") in rounds or not (config.STATE / f"{q.get('from')}.json").exists()  # never guess about an unreadable item
            earlier = known and q.get("round", "") != rounds.get(q.get("from"))
            if same in newest or earlier and (not q.get("choices") or q.get("verdict") not in practice.MARKS and _age(q.get("at")) > UNANSWERED):
                gone[i] = q
            newest.add(same)
        if gone or found:
            path = practice.archive()
            old = json.loads(path.read_text()) if path.exists() else {}
            path.parent.mkdir(parents=True, exist_ok=True)
            system.save(path, json.dumps({**old, **gone}, ensure_ascii=False, indent=1))  # first, so a crash loses nothing
            system.save(practice.PAST, json.dumps({i: q for i, q in rows.items() if i not in gone}, ensure_ascii=False, indent=1))
    return [f"{n} {what}" for n, what in ((len(gone), "old practice questions archived"), (found, "old questions got their text back")) if n]


def _empty():
    """A question of an item that has no text: read it from its card, or archive it."""
    import board
    out, cards = [], practice.load()
    empty = lambda c: any(not q.get("question") for q in (c.get("challenge") or {}).get("items") or [])
    for key in [c["key"] for c in _items() if empty(c)]:
        with board.locked(key, act="tidy") as state:
            if not empty(state):
                continue
            was, now = state["challenge"]["items"], practice.readable(state, cards)
            _log({"key": key, "was": {"challenge": {"items": was}}})
            state["challenge"]["items"] = now
            if lost := len(was) - len(now):
                if state["challenge"].get("total"):
                    state["challenge"]["total"] = max(state["challenge"]["total"] - lost, len(now))
                if not now:
                    state.pop("challenge")
        out.append(f"{key}: questions without a text repaired or archived")
    return out


def _changes(c, today):
    """What the rules would change in one item: {field: new value, None to remove}."""
    new = {}
    if c.get("note") and c.get("stage") != "done" and str(c.get("due") or today)[:10] < today:
        new = {"stage": "done", "turn": "done", "action": "Expired: the note of an earlier day", "closed_by": "flncli"}
    elif c.get("stage") == "done" and _age(c.get("updated")) > DONE:
        if c.get("turn") != "done":
            new["turn"] = "done"
        for k in ("now", "nudge"):
            if c.get(k):
                new[k] = None
    return new


def _closed():
    import board
    today, out = datetime.date.today().isoformat(), []
    for key in [c["key"] for c in _items() if _changes(c, today)]:
        with board.locked(key, act="tidy") as state:
            new = _changes(state, today)  # again: it may have changed meanwhile
            _log({"key": key, "was": {k: state.get(k) for k in new}})
            for k, v in new.items():
                if v is None:
                    state.pop(k, None)
                else:
                    state[k] = v
        out.append(f"{key}: closed or cleared {', '.join(new)}")
    return out


def _doubles():
    """One item for one piece of work: fold the newer one into the one with the code, the ticket or the longer life."""
    import board
    import history
    import same
    out = []
    for c, d in same.pairs([c for c in _items()]):
        if board.unread(d):
            continue  # the user just said something there, so the assistant reads that first
        with board.locked(c["key"], act="tidy") as state:
            path = config.STATE / f"{d['key']}.json"
            d = board.load(path)
            if not d or state.get("stage") in ("done", None) or same.clash(state, d):
                continue
            same.fold(state, d, board.now())
            folder = _archive() / "items"
            folder.mkdir(exist_ok=True)
            mark = f"{d['key']}-{_now():%Y%m%d%H%M%S}"
            if (old := history.path(d["key"])).exists():
                lines = [x for p in (history.path(c["key"]), old) if p.exists() for x in p.read_text(encoding="utf-8").splitlines(keepends=True)]
                system.save(history.path(c["key"]), "".join(sorted(lines, key=lambda x: json.loads(x).get("at", ""))))
                os.replace(old, folder / f"{mark}.history.jsonl")
            os.replace(path, folder / f"{mark}.json")
            _log({"key": c["key"], "merged": d["key"], "file": f"items/{mark}.json"})
        out.append(f"{d['key']}: merged into {c['key']}, the same work")
    return out


def _histories():
    out = []
    with system.lock(config.STATE / ".lock"):
        for path in (config.STATE / "history").glob("*.jsonl"):
            lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
            if len(lines) > HISTORY:
                with open(_archive() / f"history-{path.name}", "a", encoding="utf-8") as f:
                    f.writelines(lines[:-HISTORY])
                system.save(path, "".join(lines[-HISTORY:]))
                out.append(f"history of {path.stem}: {len(lines) - HISTORY} old lines archived")
    return out


def _files():
    n = 0
    for folder, pattern, days in (("hunt", r"(raw-.*|\d{8})\.md", HUNT), ("recaps", r".*\.json", RECAPS)):
        for path in (config.STATE / folder).glob("*"):
            if re.fullmatch(pattern, path.name) and (_now().timestamp() - path.stat().st_mtime) / 86400 > days:
                (_archive() / folder).mkdir(exist_ok=True)
                os.replace(path, _archive() / folder / path.name)
                n += 1
    return [f"{n} old hunt notes and recaps archived"] if n else []


def run():
    """Every rule once. Cheap, and safe to run every minute."""
    return [*_past(), *_empty(), *_closed(), *_doubles(), *_histories(), *_files()]


def check():
    """What no rule can decide: text that may no longer be true."""
    daily = JAPANESE.search(config.CFG.get("daily", {}).get("today", ""))
    out = []
    for c in _items():
        key, stage, age = c["key"], c.get("stage"), _age(c.get("updated"))
        if stage == "done" or c.get("kind") == "practice" or c.get("later"):
            continue
        if stage == "candidate":
            if age > CANDIDATE:
                out.append(f"{key}: proposed {int(age)} days ago, still wanted?")
            continue
        if age > QUIET.get(c.get("turn"), 5):
            out.append(f"{key}: not changed for {int(age)} days, are `now` and `action` still true?")
        if daily and not key.startswith("routine-") and not JAPANESE.search(str(c.get("daily") or c.get("title") or "")):
            out.append(f"{key}: its line in the daily note is not in Japanese, set a short `daily`")
    return out


def start():
    """True when the assistant should be asked to look, at most once a day."""
    if config.CFG.get("tidy") is False:
        return False
    path = config.STATE / "tidy.json"
    try:
        asked = json.loads(path.read_text()).get("asked")
    except (OSError, ValueError):
        asked = None
    if asked and _age(asked) < 20 / 24 or not check():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    system.save(path, json.dumps({"asked": _now().isoformat(timespec="seconds")}))
    return True


def report():
    moved, look = run(), check()
    return "\n".join(["Moved:", *(moved or ["nothing"]), "", "Needs judgement:", *(look or ["nothing"])])
