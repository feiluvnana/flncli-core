"""Which list a task belongs to. The page, the menu bar, `board today`, a new chat and the daily note all ask here, so they agree.

you        something the user must do now. An offer ("you could also ...") is never here
claude     the assistant works on it
others     nothing can move before a named person or event answers. `waits` says who or what
later      put off by a decision, also held work. It comes back by itself
fyi        news: worth knowing, no answer needed. Never offered, never in the daily note. Put away by itself after some days (tidy.py)
candidate  work the user could pick up. It was found worth doing (worth.py), or people wait for an answer
lead       found, but not offered: nobody has looked yet whether it is worth doing, or it is not sure
done, dropped (not worth doing), skipped
"""
import datetime

import worth

ORDER = ("you", "fyi", "claude", "others", "candidate", "lead", "later", "done", "dropped", "skipped")


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def todo(c):
    """Open steps of the user. An optional one does not make it the user's turn."""
    return [t for t in c.get("todo") or [] if isinstance(t, dict) and not t.get("done") and not t.get("skipped") and not t.get("optional")]


def untested(c):
    tests = c.get("tests") or []
    return c.get("stage") == "test" and not (tests and all(t.get("result") for t in tests))


def turn(c):
    """Whose turn it really is. What needs the user's test, tick or yes never waits for others."""
    t = c.get("turn", "you")
    if t != "others" or c.get("stage") in ("done", "candidate") or put_off(c) or c.get("fyi"):
        return t
    send = c.get("send")
    return "you" if untested(c) or send and not send.get("allowed") else t


def put_off(c):
    """Decided to do later. A day that has come does not count any more."""
    if c.get("later"):
        return c["later"] > now()
    return bool(c.get("hold")) and c.get("turn") == "others" and not named(c)


def named(c):
    return bool(c.get("waits_for") or c.get("after") or c.get("prs") or c.get("sent"))


def returned(c, held):
    """The user's next step when something put off comes back by itself. `held` is how many working days it has been held."""
    if c.get("turn") != "others" or c.get("stage") in ("done", "candidate") or c.get("fyi") or named(c):
        return ""
    if c.get("later"):
        return "" if c["later"] > now() else "The day it was put off to has come. Go on, or put it off again"
    return f"Put off for {held} working days without a date. Go on, or put it off again" if c.get("hold") and held else ""


def group(c):
    if c.get("stage") == "done":
        return "skipped" if c.get("skipped") else "dropped" if c.get("dropped") else "done"
    if put_off(c):
        return "later"
    if c.get("fyi"):
        return "fyi"
    if c.get("stage") == "candidate":
        return "candidate" if worth.offered(c) else "lead"
    if todo(c):
        return "you"
    t = turn(c)
    return t if t in ("claude", "others") else "you"


def waits(c):
    """What an item under `others` waits for: {"kind": "who" | "after" | "pr" | "reply" | "", "text"}."""
    if c.get("waits_for"):
        return {"kind": "who", "text": c["waits_for"]}
    if c.get("after"):
        return {"kind": "after", "text": ", ".join(c["after"])}
    if c.get("prs") and (c["prs"][0].get("turn") == "others" or not c.get("sent")):  # once the answer went out, what GitHub asks of the user is old
        return {"kind": "pr", "text": c["prs"][0].get("action", "")}
    return {"kind": "reply" if c.get("sent") else "", "text": ""}


def unclear(c, new):
    """Why `new` cannot say that this item waits for others. An empty text when it can."""
    if new.get("turn") != "others" or c.get("stage") in ("done", "candidate") or c.get("kind") in ("chat", "news"):
        return ""
    if any(c.get(k) for k in ("waits_for", "after", "pr", "sent", "later", "fyi")):
        return ""
    return ('turn others needs "waits_for": the person or event that must answer first. Put off by decision: "later" with a date. '
            'Nothing to answer: "fyi": true. Something for the user to do, also a test: turn you')
