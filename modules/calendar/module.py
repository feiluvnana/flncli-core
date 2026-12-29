"""Google Calendar through the claude.ai connection. A small model makes one call with the only tool it gets, which lists events. This code reads the answer, not the model."""
import datetime
import hashlib
import json

import config
import loader
import slack
import system

TOOL = "mcp__claude_ai_Google_Calendar__list_events"
SHOWN = config.STATE / "calendar" / "shown.json"  # {"at": the last look, "asks": {ref of an open invitation: {"url", "start"}}, "over": {ref: {"url", "at"}}, "rows": what it found}
KEPT = 5  # days that a closed invitation is said again. The look that found it may have been by a command, or the page was down
TOLD = []  # did this process give its rows? The last look may have been by `flncli check`, and the page must hear of it too
HOURS = 4  # between two looks. The first of a day comes with the start of work
ASK = "Load {tool} with ToolSearch, then call it exactly once with this input:\n{input}\nThen answer only: done"


def _events(start, end):
    """What the tool said, word for word."""
    empty = config.STATE / "hunt" / "empty"  # nothing here to read
    empty.mkdir(parents=True, exist_ok=True)
    wanted = {"startTime": start.isoformat(timespec="seconds"), "endTime": end.isoformat(timespec="seconds"), "pageSize": 100, "orderBy": "startTime"}
    for e in slack.turn(ASK.format(tool=TOOL, input=json.dumps(wanted)), empty, TOOL, "calendar"):
        said = e.get("message", {}).get("content") if e.get("type") == "user" else None
        for c in said if isinstance(said, list) else []:
            body = c.get("content") if isinstance(c, dict) and c.get("type") == "tool_result" else None
            for text in [body] if isinstance(body, str) else [x.get("text") for x in body or [] if isinstance(x, dict)]:
                try:
                    got = json.loads(text)
                except (TypeError, ValueError):
                    continue
                if isinstance(got, dict) and "accessRole" in got:  # an empty calendar has no `events`
                    return [x for x in got.get("events") or [] if isinstance(x, dict) and x.get("id")]
    raise RuntimeError("the calendar was not read. Is the Google Calendar connection of claude.ai still on?")


def _start(x):
    """(day, time or "") in the time of this computer."""
    at = x.get("start") or {}
    if at.get("dateTime"):
        when = datetime.datetime.fromisoformat(at["dateTime"].replace("Z", "+00:00")).astimezone()
        return when.date().isoformat(), when.strftime("%H:%M")
    return str(at.get("date") or ""), ""


def _past(x, now):
    try:
        return datetime.datetime.fromisoformat(str((x.get("end") or {}).get("dateTime")).replace("Z", "+00:00")).timestamp() < now.timestamp()
    except ValueError:  # a whole day
        return False


def _name(x):
    text = " ".join("".join(c if c.isprintable() else " " for c in str(x.get("summary") or "No title")).split())
    return text if len(text) <= 120 else text[:119] + "…"


def _answer(x):
    """The user's answer, "" when they are not invited."""
    return next((str(a.get("responseStatus")) for a in x.get("attendees") or [] if isinstance(a, dict) and a.get("self")), "")


def read():
    now = datetime.datetime.now()
    old = system.stored(SHOWN)
    at = datetime.datetime.fromtimestamp(old.get("at", 0))
    if old and (not loader.working(now) or at.date() == now.date() and now - at < datetime.timedelta(hours=HOURS)):
        return None if TOLD else TOLD.append(1) or old.get("rows")
    today = now.date()
    soon = next((d for n in range(1, 31) if loader.working(d := today + datetime.timedelta(days=n))), today)
    events = [x for x in _events(now.replace(hour=0, minute=0, second=0, microsecond=0), now + datetime.timedelta(days=max(loader.setting("calendar.ahead"), (soon - today).days + 1))) if x.get("status") != "cancelled" and x.get("eventType", "DEFAULT") == "DEFAULT"]
    rows, asks, days = [], {}, {today.isoformat(): [], soon.isoformat(): []}
    for x in events:
        try:
            day, clock = _start(x)
        except ValueError:
            continue
        if _answer(x) == "needsAction" and not _past(x, now):
            by = x.get("organizer") if isinstance(x.get("organizer"), dict) else {}
            series = bool(x.get("recurringEventId"))  # many never answer one, so it is only offered, and once for all its days
            ref = "cal-" + hashlib.sha256((f"{_name(x)} {by.get('email')}" if series else str(x["id"])).encode()).hexdigest()[:10]
            if ref not in asks:
                asks[ref] = {"url": x["htmlLink"] if str(x.get("htmlLink")).startswith("https://") else "", "start": f"{day} {clock}".strip()}
                rows.append({"id": f"invite:{ref}", "kind": "choice" if series else "ask", "from": "Calendar", "ref": ref, "title": f"Answer the invitation: {_name(x)} ({asks[ref]['start']})", "url": asks[ref]["url"], "sig": "open" if series else asks[ref]["start"],
                             "named": not series, "by": str(by.get("displayName") or by.get("email") or "")[:80], "why": "You have not answered this invitation"})
        if clock and day in days and _answer(x) != "declined":
            days[day].append(f"{clock} {_name(x)}")
    for day, found in days.items():
        if found:
            title = f"Meetings on {day}: {' · '.join(sorted(found)[:8])}" + (f" and {len(found) - 8} more" if len(found) > 8 else "")
            rows.append({"id": f"day:{day}", "kind": "fyi", "from": "Calendar", "ref": f"cal-{day}", "title": title, "url": "", "sig": title, "day": day})
    gone = {ref: {"url": x["url"], "at": now.timestamp()} for ref, x in old.get("asks", {}).items()}
    gone |= {ref: x for ref, x in old.get("over", {}).items() if now.timestamp() - x["at"] < KEPT * 86400}
    gone = {ref: x for ref, x in gone.items() if ref not in asks}
    rows += [{"id": f"over:{ref}", "ref": ref, "url": x["url"], "settled": "Answered, moved away or over"} for ref, x in gone.items()]
    system.save(SHOWN, json.dumps({"at": now.timestamp(), "asks": asks, "over": gone, "rows": rows}))
    TOLD.append(1)
    return rows

