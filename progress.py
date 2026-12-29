"""What is running right now, from real state only: events nobody has read, whose turn it is, and whether a chat listens or works.

A state is {"state", "name", "since", "step"}:
  waiting  sent, and an assistant is there to pick it up
  working  the assistant picked it up
  off      sent, but no assistant is running, so nothing happens until one is opened
  stopped  picked up long ago without any news
Only the first two are progress. The page never shows a spinner for the other two."""
import datetime
import json

QUIET = 45  # minutes without news before the page says that it stopped
NAMES = {"waiting": "Sent. Your assistant picks it up next", "working": "Your assistant is working on it",
         "off": "Saved. Your assistant is off, so nobody works on it", "stopped": "No news from your assistant"}


def state(kind, since, step="", name=""):
    return {"state": kind, "name": name or NAMES[kind], "since": since or "", "step": step or ""}


def minutes(at, now=None):
    try:
        return int(((now or datetime.datetime.now().astimezone()) - datetime.datetime.fromisoformat(at)).total_seconds() // 60)
    except (TypeError, ValueError):
        return 0


def of(c, listening, busy, now=None):
    """The state of one item, or None when it is not with the assistant. listening: a chat waits for events. busy: a chat took events and works."""
    if c.get("turn") != "claude" or c.get("stage") == "done":
        return None
    pending = [e for e in c.get("inbox") or [] if e.get("seq", 0) > c.get("seen", 0)]
    if not (listening or busy):
        return state("off", pending[0].get("at") if pending else c.get("updated"))
    if pending:
        return state("waiting", pending[0].get("at"), name="" if listening else "Sent. Your assistant finishes something else first")
    news = max(str(c.get("updated") or ""), str(c.get("seen_at") or ""))
    if minutes(news, now) >= QUIET:
        return state("stopped", news)
    asked = next((e for e in reversed(c.get("inbox") or []) if e.get("type") in ("note", "reply")), None) if c.get("key") == "chat" else None
    return state("working", c.get("seen_at") or c.get("updated"), c.get("action"), "Your assistant is answering" if asked else "")


def took(path):
    """The events the assistant took and has not come back from."""
    try:
        return [e for e in json.loads(path.read_text() or "[]") if isinstance(e, dict)]
    except (OSError, ValueError):
        return []


def scan(news, taken, listening, busy):
    """A scan for new work: from the click until the assistant listens again."""
    pending = [e for e in news.get("inbox") or [] if e.get("seq", 0) > news.get("seen", 0) and e.get("type") == "scan"]
    if pending:
        kind = "waiting" if listening or busy else "off"
        return state(kind, pending[0].get("at"), pending[0].get("mode"))
    mine = [e for e in taken if e.get("type") == "scan"]
    return state("working", mine[0].get("at"), mine[0].get("mode"), "Your assistant is looking for new work") if mine and busy and not listening else None
