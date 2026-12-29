#!/usr/bin/env python3
"""Moves what has gone stale out of the way, by fixed rules, with no model. Nothing is deleted: it goes to state/archive.

  flncli tidy     run the rules now, and print what was moved and what needs judgement

  old practice          the files of the separate practice of before 1.0.1 go to state/archive/practice as they are
  daily note            a note of an earlier day that was never closed is closed
  finished items        stage done but still somebody's turn: closed. The `now` line and the unsent `send` of a finished item are removed
  news                  put away after NEWS days, when its `day` is over, or when there are more than MOST. Not what a word of the user, a question or a send waits on,
                        and not before the user could see it: on days off, and after them until they saw the summary (away.py)
  history               only the newest HISTORY lines of an item stay
  doubles               two open items about the same PR, ticket or Slack thread become one. The other goes to the archive,
                        and its text, links and history go to the one that stays
  notes of the hunt     older than HUNT days; recaps older than RECAPS days
  runs of workflows     ended more than 30 days ago. The last ten of each workflow stay

What no rule can decide (is this text still true?) is only listed. The assistant is asked to look at it with one
small helper, at most once a day. With the module `tidy` off it is not asked; the rules still run.
"""
import datetime
import json
import os
import re

import away
import config
import groups
import loader
import system

ASK = "Also, when what waits is handled: some of what flncli shows may be out of date. Start one small helper for it: it runs `flncli tidy`, checks each listed item at its source and corrects only what it verified."
DONE, HISTORY, HUNT, RECAPS = 1, 500, 7, 30
NEWS, MOST = 3, 6
# days without a change before an item is worth a look, by whose turn it is
QUIET = {"claude": 1, "you": 5, "others": 5}
CANDIDATE = 14
WRONG = {}  # {rule: error} of the last run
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
    system.append(_archive() / "tidy.jsonl", json.dumps({"at": _now().isoformat(timespec="seconds"), **entry}, ensure_ascii=False) + "\n")


def _items():
    import board
    for path in sorted(config.STATE.glob("*.json")):
        c = board.load(path)
        if c and c.get("kind") != "news":
            yield c


def _full(q, cards):
    """A question whose text is gone, filled from its old practice card. None when no card is surely the one, because an empty question helps nobody."""
    if q.get("question"):
        return q
    c = cards.get(q.get("card"))
    if c is None:
        same = [c for c in cards.values() if c.get("from") == q["from"] and c.get("topic") and c["topic"] in (q.get("topic"), q.get("aspect"))]
        c = same[0] if len(same) == 1 else {}
    if not c.get("question"):
        return None
    text = {k: c[k] for k in ("question", "code", "right", "why", "remember") if c.get(k)}  # the answer was written, so choices would tell a wrong story
    return {"aspect": c.get("topic", ""), **{k: v for k, v in q.items() if v is not None}, **text}


def _sent():
    """1.0.0 kept "it was sent" only in the history. The item says it now, so the page never calls it not sent."""
    import board
    import history
    out = []
    for c in [c for c in _items() if c.get("stage") not in ("done", "candidate") and not c.get("sent") and not c.get("prs")]:
        if at := max((x["at"] for x in history.read(c) if x.get("kind") == "sent"), default=""):
            with board.locked(c["key"], act="tidy") as s:
                s["sent"] = at
            out.append(f"{c['key']}: marked as sent")
    return out


def _empty():
    """A question of an item that has no text: read it from its card. One that nobody can answer or learn from goes to the archive."""
    import board
    cards = next((json.loads(p.read_text()) for d in (config.STATE, config.STATE / "archive") if (p := d / "practice" / "cards.json").exists()), {})
    out = []
    dead = lambda q: not any(q.get(k) for k in ("choices", "answers", "why"))
    empty = lambda c: any(not q.get("question") or dead(q) for q in (c.get("challenge") or {}).get("items") or [])
    for key in [c["key"] for c in _items() if empty(c)]:
        with board.locked(key, act="tidy") as state:
            if not empty(state):
                continue
            was = state["challenge"]["items"]
            now = [{k: v for k, v in full.items() if k != "from" or "from" in q} for q in was if (full := _full({"from": key, **q}, cards)) and not dead(full)]
            _log({"key": key, "was": {"challenge": {"items": was}}})
            state["challenge"].update({"items": now}, **({"total": len(now)} if "total" in state["challenge"] else {}))
            if not now:
                state.pop("challenge")
        out.append(f"{key}: broken questions repaired or archived")
    return out


def _no_item(path):
    """Is this file of the archive from the old practice, and not a finished item with such a name?"""
    import board
    try:
        c = json.loads(path.read_text())
    except (OSError, ValueError):
        return False
    return not isinstance(c, dict) or "key" not in c or board.old_practice(c)


def _practice():
    """The separate practice of before 1.0.1 is gone. Its files go to the archive as they are, and never over an older one there."""
    files = [p for p in (config.STATE / "practice.json", *(config.STATE / "practice").glob("*.json")) if p.exists()]
    files += [p for p in (config.STATE / "archive").glob("practice*.json") if _no_item(p)]
    if not files:
        return []
    with system.lock(config.STATE / ".lock"):
        folder = _archive() / "practice"
        folder.mkdir(exist_ok=True)
        for path in files:
            to, n = folder / path.name, 1
            while to.exists():
                n += 1
                to = folder / f"{path.stem}-{n}.json"
            os.replace(path, to)
    return [f"{len(files)} files of the old practice archived"]


def _changes(c, today):
    """What the rules would change in one item: {field: new value, None to remove}."""
    new = {}
    if c.get("note") and c.get("stage") != "done" and str(c.get("due") or today)[:10] < today:
        new = {"stage": "done", "turn": "done", "action": "Expired: the note of an earlier day", "closed_by": "flncli"}
    elif c.get("stage") == "done" and _age(c.get("updated")) > DONE:
        if c.get("turn") != "done":
            new["turn"] = "done"
        for k in ("now", "nudge", "send"):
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


def _news():
    """What the user has not marked as seen does not pile up. The newest stay, and who is away stays until that day is over."""
    import board
    today, out = datetime.date.today().isoformat(), {}
    rows = [c for c in _items() if groups.group(c) == "fyi" and c.get("turn") != "claude" and not groups.todo(c) and not any(c.get(k) for k in ("kept", "back", "send", "question")) and (c.get("day") or not away.holds(c))]
    for c in rows:
        if c["day"] < today if c.get("day") else _age(c.get("updated")) > NEWS:
            out[c["key"]] = "The day is over" if c.get("day") else "Put away, it was not new any more"
    left = sorted((c for c in rows if not c.get("day") and c["key"] not in out), key=lambda c: c.get("updated") or "", reverse=True)
    out.update({c["key"]: "Put away for newer news" for c in left[MOST:]})
    for key, why in out.items():
        board.finish(key, why)
    return [f"{key}: news put away" for key in out]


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
                lines = [*system.lines(history.path(c["key"])), *system.lines(old)]
                system.save(history.path(c["key"]), "".join(x + "\n" for x in sorted(lines, key=lambda x: history.line(x).get("at", ""))))  # one that was cut off stays too, at the top
                os.replace(old, folder / f"{mark}.history.jsonl")
            os.replace(path, folder / f"{mark}.json")
            _log({"key": c["key"], "merged": d["key"], "file": f"items/{mark}.json"})
        out.append(f"{d['key']}: merged into {c['key']}, the same work")
    return out


def _histories():
    out, count = [], lambda path: path.read_bytes().count(b"\n")
    for path in [p for p in (config.STATE / "history").glob("*.jsonl") if count(p) > HISTORY]:  # only these need the lock, and a click waits for it
        with system.lock(config.STATE / ".lock"):
            lines = system.lines(path)
            system.append(_archive() / f"history-{path.name}", "".join(x + "\n" for x in lines[:-HISTORY]))
            system.save(path, "".join(x + "\n" for x in lines[-HISTORY:]))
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


def _runs():
    import runner
    return runner.put_away()


def run():
    """Every rule once. Cheap, and safe to run every minute. One that fails is named, and the others still run."""
    out = []
    WRONG.clear()
    for rule in (_sent, _empty, _practice, _closed, _news, _doubles, _histories, _files, _runs):
        try:
            out += rule()
        except Exception as e:
            WRONG[rule.__name__[1:]] = f"{type(e).__name__}: {e}"[:200]
    return out + [f"the rule {k} failed: {v}" for k, v in WRONG.items()]


def check():
    """What no rule can decide: text that may no longer be true."""
    daily = loader.on("daily") and JAPANESE.search(loader.setting("daily.form").get("today", ""))
    out = []
    for c in _items():
        key, stage, age = c["key"], c.get("stage"), _age(c.get("updated"))
        if stage == "done" or groups.put_off(c) or c.get("fyi"):
            continue
        if c.get("send") and not str(c["send"].get("do") or "").strip():
            out.append(f"{key}: its `send` has no `do`, so nobody can see what a yes would allow. Write it, or remove `send`")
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
    if not loader.on("tidy"):
        return False
    path = config.STATE / "tidy.json"
    asked = system.stored(path).get("asked")
    if asked and _age(asked) < 20 / 24 or not check():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    system.save(path, json.dumps({"asked": _now().isoformat(timespec="seconds")}))
    return True


def report():
    moved, look = run(), check()
    return "\n".join(["Moved:", *(moved or ["nothing"]), "", "Needs judgement:", *(look or ["nothing"])])
