#!/usr/bin/env python3
"""What you were asked and what you missed, so it comes back when you are about to forget it.

  flncli board practice prints: what to repeat today, weak subjects, subjects never asked

Every question has choices. The page marks a click here at once, so no model reads an answer. A missed question comes back
as it was written, on a later day, also without a model.
"""
import datetime
import hashlib
import json
import random

import stats
import system
from config import AREAS, STATE

FILE = STATE / "practice" / "cards.json"
PAST = STATE / "practice" / "past.json"  # every question of every round, with the answers and the feedback
MARKS = ("pass", "partial", "wrong")
ANSWER = ("points", "right", "why", "remember")  # what the page only gets once a question is settled
CONTENT = ("question", "code", "choices", "right", "why", "remember")  # what a card needs to be asked again as it is
NEEDED = ("question", "choices", "right", "why", "remember")
ROUND = 5  # questions in one practice
# days until a question comes back; each pass moves one step, a miss goes back to tomorrow
GAPS = [1, 3, 7, 16, 35, 90]


def archive():
    """Where tidy.py puts the questions of replaced rounds."""
    return PAST.parent.parent / "archive" / "practice-past.json"


def with_text(q, cards):
    """A question whose text is gone, filled from its repeat card. None when no card is surely the one, because an empty question helps nobody."""
    if q.get("question"):
        return q
    c = cards.get(q.get("card"))
    if c is None:
        same = [c for c in cards.values() if c["from"] == q.get("from") and c.get("topic") and c["topic"] in (q.get("topic"), q.get("aspect"))]
        c = same[0] if len(same) == 1 else None
    if c is None or not c.get("question"):
        return None
    text = {k: c[k] for k in CONTENT if c.get(k) and k != "choices"}  # the answer was written, so choices would tell a wrong story
    return {"area": c["area"], "aspect": c["topic"], **{k: v for k, v in q.items() if v is not None}, **text}


def readable(item, cards=None):
    """The questions of an item that have a text."""
    qs = (item.get("challenge") or {}).get("items") or []
    if all(q.get("question") for q in qs):
        return qs
    cards = load() if cards is None else cards
    return [{k: v for k, v in full.items() if k != "from" or "from" in q} for q in qs if (full := with_text({"from": item.get("key"), **q}, cards))]


def load():
    return json.loads(FILE.read_text()) if FILE.exists() else {}


def _challenged(c):
    """[asked, missed] in a challenge. Those do not count for the progress in practice."""
    return c.get("in_challenge") or ([1, 1] if c["from"] != "practice" and c["asked"] else [0, 0])


def record(key, q, verdict, today=None):
    """PR questions passed first time are not kept. Practice questions are always kept."""
    if today is None:
        stats.log("mark", mark=verdict, key=key)
    today = today or datetime.date.today()
    cards = load()
    cid = q.get("card") or hashlib.sha1(f"{key}{q['question']}".encode()).hexdigest()[:8]
    c = cards.get(cid)
    if c is None:
        if verdict == "pass" and key != "practice":
            return
        c = cards[cid] = {"area": q.get("area") or AREAS[0], "topic": q.get("aspect", ""), "question": q["question"],
                          "from": key, "level": -1, "asked": 0, "missed": 0}
    before = _challenged(c)
    if q.get("choices"):  # the newest wording, whole: old choices don't fit a new question
        for k in CONTENT:
            c.pop(k, None)
        c.update({k: q[k] for k in CONTENT if q.get(k)})
    if verdict == "pass":
        if today.isoformat() not in (c.get("missed_on"), c.get("passed_on")):  # one step a day, and none just after a miss
            c["level"] = min(c["level"] + 1, len(GAPS) - 1)
        c["passed_on"] = today.isoformat()
    else:
        c.update(level=0, missed_on=today.isoformat())
        c["missed"] += 1
    c["asked"] += 1
    if key != "practice":
        c["in_challenge"] = [before[0] + 1, before[1] + (verdict != "pass")]
    c["due"] = (today + datetime.timedelta(days=GAPS[max(c["level"], 0)])).isoformat()
    system.save(FILE, json.dumps(cards, ensure_ascii=False, indent=1))


def left(item):
    """The questions of a round that have no mark yet."""
    return [q for q in (item.get("challenge") or {}).get("items", []) if q.get("verdict") not in MARKS and q.get("question")]


def keep(item, over=False):
    """Write marked questions down for `Past practice`. When the round is over, those that were never answered too, so they can come back."""
    old = json.loads(PAST.read_text()) if PAST.exists() else {}
    new, start = dict(old), item.get("round") or (item.get("since", "") if item.get("kind") == "practice" else "")
    for q in (item.get("challenge") or {}).get("items", []):
        if over or q.get("verdict") in MARKS:
            at = ((q.get("answers") or [{}])[-1].get("at") or start or item.get("updated") or "")[:19]
            i, row = f"{item['key']}:{start}:{q['id']}", {**q, "from": item["key"], "round": start, "title": item.get("topic") or item.get("title", ""), "at": at}
            was = new.get(i) or {}
            if was.get("question") and row.get("question") and was["question"] != row["question"]:  # another question took its place
                new[f"{i}:{hashlib.sha1(was['question'].encode()).hexdigest()[:6]}"] = was
            else:  # a text that was stored once is never lost
                row = {**{k: was[k] for k in (*CONTENT, "area", "aspect", "topic") if was.get(k)}, **{k: v for k, v in row.items() if v is not None}}
            new[i] = row
    if new != old:
        system.save(PAST, json.dumps(new, ensure_ascii=False, indent=1))


def hidden(q):
    """Is this question still to be answered? A missed one that is asked again has no mark until then."""
    return q.get("verdict") not in MARKS


def is_practice(item):
    return item.get("kind") == "practice" or item.get("key") == "practice"


def to_repeat(item):
    """The missed questions that a PR challenge asks once more at the end. In practice they come back on a later day instead."""
    return [] if is_practice(item) else [q for q in item["challenge"]["items"] if q.get("choices") and q.get("verdict") in ("partial", "wrong") and not q.get("again")]


def answer(item, qid, pick, at):
    """Mark one click. `pick` is the text of a choice, or None for "I don't know". True when it was the last question."""
    q = next((x for x in (item.get("challenge") or {}).get("items", []) if x["id"] == qid), None)
    if q is None:
        raise ValueError("no such question")
    if not hidden(q):
        raise ValueError("this question is answered already")
    if not q.get("choices"):
        raise ValueError("this question has no choices. Ask your assistant to write it again")
    if pick is not None and pick not in q["choices"]:
        raise ValueError("that is not one of the choices")
    q["verdict"] = "pass" if pick is not None and pick == q["right"] else "wrong"
    q.setdefault("answers", []).append({"text": "I don't know" if pick is None else pick, "pick": pick, "at": at, "verdict": q["verdict"]})
    item["challenge"]["current"] = qid
    if not q.get("again"):  # the second try right after the explanation says little about tomorrow
        record(item["key"], q, q["verdict"])
    keep(item)
    return not left(item) and not to_repeat(item)


def go_on(item):
    """To the next open question. Once all are answered, a PR challenge asks the missed ones again."""
    items, now = item["challenge"]["items"], item["challenge"].get("current")
    at = next((n for n, q in enumerate(items) if q["id"] == now), -1)
    if at >= 0 and hidden(items[at]):
        return  # a second click on `Next`
    if not left(item):
        for q in to_repeat(item):
            q["again"] = True
            q.pop("verdict")  # the first mark stays in `answers`
    if after := [q for q in items[at + 1:] + items[:at + 1] if hidden(q) and q.get("question")]:
        item["challenge"]["current"] = after[0]["id"]


def result(item):
    """How a PR challenge went. Passed: 80% right the first time, and every missed one right in the end."""
    items = [q for q in item["challenge"]["items"] if q.get("choices")]
    first = lambda q: (q.get("answers") or [q])[0].get("verdict")
    missed = [q for q in items if first(q) != "pass"]
    right = len(items) - len(missed)
    return {"passed": right * 5 >= len(items) * 4 and all(q.get("verdict") == "pass" for q in missed), "first_try": f"{right}/{len(items)}",
            "missed": [{"id": q["id"], "aspect": q.get("aspect", ""), "question": q["question"], "right_in_the_end": q.get("verdict") == "pass"} for q in missed]}


def shuffle(key, q):
    """Another order for every try, the same one each time the page is drawn, also after the click."""
    if q.get("choices"):
        tries = len(q.get("answers") or []) - (not hidden(q))
        q["choices"] = random.Random(f"{key}:{q['id']}:{tries}").sample(q["choices"], len(q["choices"]))


def complete(items, was):
    """Fill the questions that only name a card, and refuse a new one that the page could not mark or explain. `was`: the questions before."""
    cards, old = load(), {q["id"]: q for q in was or []}
    for q in items:
        before = old.get(q["id"], {})
        if before and all(q.get(k, before.get(k)) == before.get(k) for k in NEEDED):
            continue
        filled = q.get("card") and not q.get("question")
        if filled:
            c = cards.get(q["card"])
            if c is None:
                raise ValueError(f"question {q['id']}: no card {q['card']}")
            q.update({"area": c["area"], "aspect": c["topic"], **{k: c[k] for k in CONTENT if c.get(k)}})
        now = {**before, **q}
        if lost := [k for k in (NEEDED[:3] if filled else NEEDED) if not now.get(k)]:
            raise ValueError(f"question {q['id']} needs {', '.join(lost)}")
        if now["right"] not in now["choices"]:
            raise ValueError(f"question {q['id']}: right must be exactly one of the choices")


def ready():
    """What is due and can be asked again as it is, the weakest first."""
    today = datetime.date.today().isoformat()
    due = sorted(((i, c) for i, c in live().items() if c["due"] <= today and c.get("choices") and c.get("right")), key=lambda x: (x[1]["level"], x[1]["due"]))
    return [{"id": f"q{n}", "card": i, "area": c["area"], "aspect": c["topic"], **{k: c[k] for k in CONTENT if c.get(k)}} for n, (i, c) in enumerate(due, 1)]


def past(live=()):
    """For the page, the newest first. The expected answer stays hidden while a question is open. `live`: the items that ask questions now."""
    asked = {(c["key"], q["id"], q.get("question")) for c in live for q in c["challenge"].get("items", []) if hidden(q)}
    rows = json.loads(PAST.read_text()) if PAST.exists() else {}
    out, cards = [], load()
    for i, q in rows.items():
        q = with_text(q, cards)
        if q is None:
            continue  # tidy.py archives it
        old = not q.get("choices")  # a written answer, from before 1.0.1. Nobody can be asked it again
        marked = (old or q.get("verdict") in MARKS) and (q["from"], q["id"], q["question"]) not in asked
        out.append({"id": i, **{k: v for k, v in q.items() if k != "id" and (marked or k not in ANSWER)}, "marked": marked, **({"old": True} if old else {})})
    gone = json.loads(archive().read_text()) if archive().exists() else {}
    known = {q["question"] for q in [*out, *gone.values()] if q.get("question")}
    for i, c in cards.items():  # from before 1.0.1, when only the question and the result were kept
        if c["question"] not in known:
            missed, passed = c.get("missed_on") or "", c.get("passed_on") or ""
            out.append({"id": f"card:{i}", "question": c["question"], "area": c["area"], "aspect": c["topic"], "from": c["from"], "title": "",
                        "round": "", "at": max(missed, passed), "verdict": "wrong" if missed >= passed else "pass", "marked": True, "old": True})
    for q in out:
        q["set"] = "practice" if q["from"] == "practice" else "challenge"
    return sorted(out, key=lambda q: q["at"], reverse=True)


def again(start):
    """The unanswered questions of an earlier round, taken out of the past, to be asked now. It costs nothing."""
    rows = json.loads(PAST.read_text()) if PAST.exists() else {}
    mine = {i: q for i, q in rows.items() if q["from"] == "practice" and q["round"] == start and hidden(q) and q.get("choices")}
    if not mine:
        raise ValueError("no open question with choices in that round")
    system.save(PAST, json.dumps({i: q for i, q in rows.items() if i not in mine}, ensure_ascii=False, indent=1))
    return [{k: v for k, v in q.items() if k not in ("from", "round", "title", "at")} for q in mine.values()], next(iter(mine.values()))["title"]


def drop(cid, yes=True):
    """A bad or useless question stops coming back. The record stays, so it can be restored."""
    cards = load()
    if cid not in cards:
        raise ValueError("no such question")
    cards[cid]["dropped"] = yes
    system.save(FILE, json.dumps(cards, ensure_ascii=False, indent=1))


def live():
    return {i: c for i, c in load().items() if not c.get("dropped")}


def summary():
    """The subjects of practice. What was asked in a challenge counts there, but a missed one still comes back here."""
    cards, today = live(), datetime.date.today().isoformat()
    out = []
    for a in AREAS + sorted({c["area"] for c in cards.values()} - set(AREAS)):
        cs = [c for c in cards.values() if c["area"] == a]
        row = {"area": a, "asked": sum(c["asked"] - _challenged(c)[0] for c in cs), "missed": sum(c["missed"] - _challenged(c)[1] for c in cs),
               "due": sum(c["due"] <= today for c in cs)}
        if a in AREAS or row["asked"] or row["due"]:
            out.append(row)
    return out


def weak(n=8):
    """Missed and not yet solid, the worst first."""
    cs = [{**c, "id": i, "sure": c.get("sure", 0)} for i, c in live().items() if c["missed"] and c["level"] < 3]
    cs.sort(key=lambda c: (-bool(c["sure"]), c["level"], -c["missed"]))
    return [{k: c[k] for k in ("id", "area", "topic", "question", "missed", "asked", "sure", "due", "from")} for c in cs[:n]]


def report(area=""):
    cards, today = live(), datetime.date.today().isoformat()
    mine = {i: c for i, c in cards.items() if area.lower() in f"{c['area']} {c['topic']} {c['question']}".lower()}
    due = sorted((i for i in mine if mine[i]["due"] <= today), key=lambda i: (mine[i]["level"], mine[i]["due"]))
    print(f"## Repeat today: {len(due)}")
    print('`as it is`: send only {"id": "q1", "card": "the ID"}. The others: write the question again, with choices, and put the ID in `card`')
    for i in due[:8]:
        c = mine[i]
        stuck = " | STUCK: explain it first, or split it into smaller questions" if c["missed"] >= 4 and c["level"] < 1 else ""
        print(f"- {i} | {c['area']} | {c['topic']} | missed {c['missed']}/{c['asked']}{', was sure' if c.get('sure') else ''} | {c['from']} | {c['question'][:160]}{' | as it is' if c.get('choices') and not stuck else ''}{stuck}")
    print("## Subjects (missed / asked)")
    for x in summary():
        print(f"- {x['area']}: " + (f"{x['missed']}/{x['asked']}" if x["asked"] else "never asked"))

