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
        if c.get("missed_on") != today.isoformat():  # getting it right just after a miss is not learning yet
            c["level"] = min(c["level"] + 1, len(GAPS) - 1)
    else:
        c.update(level=0, missed_on=today.isoformat())
        c["missed"] += 1
    c["asked"] += 1
    c["due"] = (today + datetime.timedelta(days=GAPS[max(c["level"], 0)])).isoformat()
    system.save(FILE, json.dumps(cards, ensure_ascii=False, indent=1))


def summary():
    cards, today = load(), datetime.date.today().isoformat()
    out = []
    for a in AREAS + sorted({c["area"] for c in cards.values()} - set(AREAS)):
        cs = [c for c in cards.values() if c["area"] == a]
        out.append({"area": a, "asked": sum(c["asked"] for c in cs), "missed": sum(c["missed"] for c in cs),
                    "due": sum(c["due"] <= today for c in cs)})
    return out


def weak(n=8):
    """Missed and not yet solid, the worst first."""
    cs = [c for c in load().values() if c["missed"] and c["level"] < 3]
    cs.sort(key=lambda c: (c["level"], -c["missed"]))
    return [{k: c[k] for k in ("area", "topic", "question", "missed", "asked", "due", "from")} for c in cs[:n]]


def report(area=""):
    cards, today = load(), datetime.date.today().isoformat()
    mine = {i: c for i, c in cards.items() if area.lower() in f"{c['area']} {c['topic']} {c['question']}".lower()}
    due = sorted((i for i in mine if mine[i]["due"] <= today), key=lambda i: (mine[i]["level"], mine[i]["due"]))
    print(f"## Repeat today: {len(due)} (put the ID in `card`, and ask it another way)")
    for i in due[:8]:
        c = mine[i]
        print(f"- {i} | {c['area']} | {c['topic']} | missed {c['missed']}/{c['asked']} | {c['from']} | {c['question'][:160]}")
    print("## Subjects (missed / asked)")
    for x in summary():
        print(f"- {x['area']}: " + (f"{x['missed']}/{x['asked']}" if x["asked"] else "never asked"))


if __name__ == "__main__":
    report(" ".join(sys.argv[1:]))
