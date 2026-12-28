"""Things that come back by the calendar, without a model: a stand-up note, release days, month-end work, a deadline.

flncli.json:
  "routines": [{"at": "weekdays 10:00", "title": "Post the daily note"},
               {"at": "last workday 14:00", "title": "Close the timesheet", "url": "https://…", "how": ["…"]},
               {"at": "mon 09:00", "title": "Weekly plan", "to": "assistant", "mode": "morning"},
               {"at": "2030-01-15", "title": "Self test must be done", "show": true}]
  "days_off": ["2030-01-01", "2030-02-04..2030-02-10"]

within: hours after which it is no longer useful, such as 2 for a morning note (default: the rest of the day).
at: daily | weekdays | mon,thu | first workday | last workday | day 25 | 2030-01-15, then an optional time (default 09:00).
    "thu every 2 weeks from 2030-01-10 21:00" also works. show: only in "Coming up", never a task.
"""
import datetime
import hashlib
import json
import re

import config
import system

FILE = config.STATE / "hunt" / "routine.json"
NAMES = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
ONE = datetime.timedelta(days=1)


def off():
    out = set()
    for x in config.CFG.get("days_off", []):
        a, _, b = x.partition("..")
        day, end = datetime.date.fromisoformat(a), datetime.date.fromisoformat(b or a)
        while day <= end and len(out) < 1000:
            out.add(day)
            day += ONE
    return out


def workday(day, free):
    return day.weekday() < 5 and day not in free


def parse(at):
    """(test for a day, time). Raises ValueError with a readable text."""
    text = " ".join(at.lower().split())
    m = re.search(r"(?:^|\s)(\d{1,2}):(\d\d)$", text)
    time = datetime.time(int(m[1]), int(m[2])) if m else datetime.time(9)
    rule, free = text[:m.start()].strip() if m else text, off()
    every = re.fullmatch(r"(.+?) every (\d+) weeks from (\d{4}-\d\d-\d\d)", rule)
    if every:
        rule, n, first = every[1], int(every[2]), datetime.date.fromisoformat(every[3])
        monday = first - ONE * first.weekday()
        inner, _ = parse(rule)
        return (lambda d: d >= first and (d - monday).days // 7 % max(n, 1) == 0 and inner(d)), time
    if rule == "daily":
        return (lambda d: True), time
    if rule == "weekdays":
        return (lambda d: workday(d, free)), time
    if rule == "last workday":
        return (lambda d: workday(d, free) and not any(workday(d + ONE * i, free) for i in range(1, 32) if (d + ONE * i).month == d.month)), time
    if rule == "first workday":
        return (lambda d: workday(d, free) and not any(workday(d - ONE * i, free) for i in range(1, 32) if (d - ONE * i).month == d.month)), time
    if m := re.fullmatch(r"day (\d{1,2})", rule):
        return (lambda d: d.day == int(m[1])), time
    if re.fullmatch(r"\d{4}-\d\d-\d\d", rule):
        day = datetime.date.fromisoformat(rule)
        return (lambda d: d == day), time
    names = [x.strip()[:3] for x in rule.split(",")]
    if names and all(x in NAMES for x in names):
        return (lambda d: NAMES[d.weekday()] in names and d not in free), time
    raise ValueError(f'"at" not understood: {at}')


def key(r):
    return "routine-" + hashlib.sha1(f"{r['at']}{r['title']}".encode()).hexdigest()[:6]


def due(now=None):
    """Routines whose time has come today and that were not given yet. What was missed on earlier days is not made up."""
    now = now or datetime.datetime.now()
    try:
        given = json.loads(FILE.read_text())
    except (OSError, ValueError):
        given = {}
    out = []
    for r in config.CFG.get("routines", []):
        test, time = parse(r["at"])
        late = (now - datetime.datetime.combine(now.date(), time)).total_seconds() / 3600
        if not r.get("show") and test(now.date()) and 0 <= late <= r.get("within", 24) and given.get(key(r)) != now.date().isoformat():
            given[key(r)] = now.date().isoformat()
            out.append(r)
    if out:
        system.save(FILE, json.dumps(given))
    return out


def coming(days=21, now=None):
    """The next day of each routine that is not a daily thing, soonest first."""
    now = now or datetime.datetime.now()
    out = []
    for r in config.CFG.get("routines", []):
        test, time = parse(r["at"])
        if r["at"].lower().startswith(("daily", "weekdays")):
            continue
        for i in range(days + 1):
            day = now.date() + ONE * i
            if test(day) and (i or now.time() < time or r.get("show")):
                out.append({"day": day.isoformat(), "time": time.strftime("%H:%M"), "title": r["title"], "url": r.get("url", ""), "in": i})
                break
    return sorted(out, key=lambda x: (x["day"], x["time"]))
