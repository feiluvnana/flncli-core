#!/usr/bin/env python3
"""What you were asked and what you missed, so it comes back when you are about to forget it.

  flncli board practice prints: what to repeat today, weak subjects, subjects never asked

`flncli board judge` records every mark, including misses in a PR challenge.
"""
import datetime
import hashlib
import json
import sys

import stats
import system
from config import AREAS, STATE

FILE = STATE / "practice" / "cards.json"
# days until a question comes back; each pass moves one step, a miss goes back to tomorrow
GAPS = [1, 3, 7, 16, 35, 90]


def load():
    return json.loads(FILE.read_text()) if FILE.exists() else {}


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
    if verdict == "pass":
        if today.isoformat() not in (c.get("missed_on"), c.get("passed_on")):  # one step a day, and none just after a miss
            c["level"] = min(c["level"] + 1, len(GAPS) - 1)
        c["passed_on"] = today.isoformat()
    else:
        c.update(level=0, missed_on=today.isoformat())
        c["missed"] += 1
        if (q.get("answers") or [{}])[-1].get("sure"):  # sure but wrong is the most useful thing to learn from
            c["sure"] = c.get("sure", 0) + 1
    c["asked"] += 1
    c["due"] = (today + datetime.timedelta(days=GAPS[max(c["level"], 0)])).isoformat()
    system.save(FILE, json.dumps(cards, ensure_ascii=False, indent=1))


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
    cards, today = live(), datetime.date.today().isoformat()
    out = []
    for a in AREAS + sorted({c["area"] for c in cards.values()} - set(AREAS)):
        cs = [c for c in cards.values() if c["area"] == a]
        out.append({"area": a, "asked": sum(c["asked"] for c in cs), "missed": sum(c["missed"] for c in cs),
                    "due": sum(c["due"] <= today for c in cs)})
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
    print(f"## Repeat today: {len(due)} (put the ID in `card`, and ask it another way)")
    for i in due[:8]:
        c = mine[i]
        stuck = " | STUCK: explain it first, or split it into smaller questions" if c["missed"] >= 4 and c["level"] < 1 else ""
        print(f"- {i} | {c['area']} | {c['topic']} | missed {c['missed']}/{c['asked']}{', was sure' if c.get('sure') else ''} | {c['from']} | {c['question'][:160]}{stuck}")
    print("## Subjects (missed / asked)")
    for x in summary():
        print(f"- {x['area']}: " + (f"{x['missed']}/{x['asked']}" if x["asked"] else "never asked"))


if __name__ == "__main__":
    report(" ".join(sys.argv[1:]))
