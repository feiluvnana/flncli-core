"""Things that come back by the calendar, without a model: a stand-up note, release days, month-end work, a deadline.

flncli.json:
  "routines": [{"at": "weekdays 10:00", "title": "Post the daily note"},
               {"at": "last workday 14:00", "title": "Close the timesheet", "url": "https://…", "how": ["…"]},
               {"at": "mon 09:00", "title": "Weekly plan", "to": "assistant", "mode": "morning"},
               {"at": "2030-01-15", "title": "Self test must be done", "show": true}]
  "days_off": ["2030-01-01", "2030-02-04..2030-02-10"]

within: hours after which it is no longer useful, such as 2 for a morning note (default: the rest of the day).
    With more than a day, such as 72, a routine that was missed because the computer was off still comes.
at: daily | weekdays | mon,thu | first workday | last workday | day 25 | 2030-01-15, then an optional time (default 09:00).
    "thu every 2 weeks from 2030-01-10 21:00" also works. show: only in "Coming up", never a task.
"""
import datetime
import hashlib
import json
import re

import config
import loader
import system

FILE = config.STATE / "hunt" / "routine.json"
NAMES = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
ONE = datetime.timedelta(days=1)


def _hours(key, without):
    """A setting of the module `hours`. Your own `hours` may not have it, and then the page must still work."""
    try:
        return loader.setting(f"hours.{key}")
    except LookupError:
        return without


def off():
    out = set()
    for x in _hours("days_off", []):
        a, _, b = x.partition("..")
        day, end = datetime.date.fromisoformat(a), datetime.date.fromisoformat(b or a)
        while day <= end and len(out) < 1000:
            out.add(day)
            day += ONE
    return out


def workday(day, free):
    return NAMES[day.weekday()] in _hours("days", NAMES[:5]) and day not in free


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
    names = [m[1] if (m := re.fullmatch(r"(mon|tue|wed|thu|fri|sat|sun)(s|r|rs|nes|ur)?(day)?s?", x.strip())) else None for x in rule.split(",")]
    if all(names):
        return (lambda d: NAMES[d.weekday()] in names and d not in free), time
    raise ValueError(f'"at" not understood: {at}')


def key(r):
    return "routine-" + hashlib.sha1(f"{r['at']}{r['title']}".encode()).hexdigest()[:6]


def read():
    """The routines that can be used, with their test and time, and what is wrong with the others."""
    good, bad = [], []
    for r in config.CFG.get("routines", []):
        try:
            if not str(r["title"]).strip() or not isinstance(r.get("within", 1), (int, float)):
                raise ValueError("title and within: a text and a number")
            good.append((r, *parse(r["at"])))
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            bad.append(f"routine {r.get('title', '?') if isinstance(r, dict) else r}: {e}")
    return good, bad


def done():
    return system.stored(FILE)


def given(r):
    """Remember that this one is on the page."""
    system.save(FILE, json.dumps({**done(), key(r): r["day"]}))


def due(now=None):
    """(routines whose time has come and that were not given yet, what is wrong with the others)."""
    now, had, out = now or datetime.datetime.now(), done(), []
    good, bad = read()
    for r, test, time in good:
        for i in range(int(r.get("within", 0) // 24) + 2 if "within" in r else 1):
            day = now.date() - ONE * i
            late = (now - datetime.datetime.combine(day, time)).total_seconds() / 3600
            if not r.get("show") and test(day) and 0 <= late <= r.get("within", 24):
                if not day.isoformat() <= str(had.get(key(r), "")) <= now.date().isoformat():  # a later day was written while the clock was wrong
                    out.append({**r, "day": day.isoformat()})
                break
    return out, bad


def coming(days=21, now=None):
    """The next day of each routine that is not a daily thing, soonest first."""
    now = now or datetime.datetime.now()
    out = []
    for r, test, time in read()[0]:
        if r["at"].lower().startswith(("daily", "weekdays")):
            continue
        for i in range(days + 1):
            day = now.date() + ONE * i
            if test(day) and (i or now.time() < time or r.get("show")):
                out.append({"day": day.isoformat(), "time": time.strftime("%H:%M"), "title": r["title"], "url": r.get("url", ""), "in": i})
                break
    return sorted(out, key=lambda x: (x["day"], x["time"]))
