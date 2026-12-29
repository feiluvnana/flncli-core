"""What is running right now, from real state only: events nobody has read, whose turn it is, and whether a chat listens or works.

A state is {"state", "name", "since", "step"}, and "last" (its last sign of life) and "key" when a helper is seen at work:
  waiting  sent, and an assistant is there to pick it up
  working  the assistant picked it up
  off      sent, but no assistant is running, so nothing happens until one is opened
  stopped  picked up long ago without any news
  idle     its helper ended, and nobody handed the item back
Only the first two are progress. The page never shows a spinner for the others."""
import datetime
import json

import config
import helpers

QUIET = 15  # minutes without news before the page says that it stopped, when no helper can be seen (helpers.py)
SILENT, LEFT = 10, 2  # minutes without a sign of a helper that runs, and after one ended without handing the item back
NAMES = {"waiting": "Sent. Your assistant picks it up next", "working": "Your assistant is working on it",
         "off": "Saved. Your assistant is off, so nobody works on it", "stopped": "No news from your assistant",
         "idle": "The work ended without handing this back. Your assistant is asked to finish it"}
FAILS = {"rate_limit": "Your assistant stopped: the usage limit is reached", "authentication_failed": "Your assistant stopped: it must log in again. Look in the terminal",
         "billing_error": "Your assistant stopped: there is a problem with the payment of your plan", "server_error": "Your assistant stopped: its service has a problem"}  # what Claude Code says about an error (guard.py)
FAILED = "Your assistant stopped with an error. Look in the terminal"


def state(kind, since, step="", name="", **more):
    return {"state": kind, "name": name or NAMES[kind], "since": since or "", "step": step or "", **more}


def minutes(at, now=None):
    try:
        return int(((now or datetime.datetime.now().astimezone()) - datetime.datetime.fromisoformat(at)).total_seconds() // 60)
    except (TypeError, ValueError):
        return 0


def failure():
    """Why the chat stopped, or None: {"at", "error", "text"}. The reason is old as soon as the chat goes on."""
    try:
        path = config.STATE / ".failed"
        then = path.stat().st_mtime
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) and d.get("at") and then > helpers.last_sign() - 30 and minutes(d["at"]) < 24 * 60 else None
    except (OSError, ValueError):
        return None


def told(c):
    """The assistant was reminded of this item, and nothing new came from the user since."""
    return c.get("told", -1) == c.get("seen", 0)


def by_itself(c):
    """A step of a workflow that needs neither the user nor the assistant, such as a script."""
    return bool(c.get("run")) and c["run"].get("state") not in ("assistant", "fixing") and "back" not in c


def of(c, listening, busy, now=None, helper=None):
    """The state of one item, or None when it is not with the assistant. listening: a chat waits for events. busy: a chat took events and works.
    helper: what helpers.of says about the item."""
    if c.get("turn") != "claude" or c.get("stage") == "done":
        return None
    if by_itself(c):
        return state("working", c.get("updated"), c.get("action"), "flncli does this step by itself")
    pending = [e for e in c.get("inbox") or [] if e.get("seq", 0) > c.get("seen", 0)]
    if not (listening or busy):
        return state("off", pending[0].get("at")) if pending else state("off", c.get("updated"), name="Interrupted, continues when your assistant is open")
    bad = failure()
    if bad and str(c.get("updated") or "") <= bad["at"] and not (helper and not helper["ended"] and helper["at"] > bad["at"]):
        name, says = FAILS.get(bad.get("error"), FAILED), " ".join(str(bad.get("text") or "").split())[:160]
        return state("stopped", bad["at"], name=f"{name}. It says: {says}" if says else name)
    if pending:
        return state("waiting", pending[0].get("at"), name="" if listening else "Sent. Your assistant finishes something else first")
    news = max(str(c.get("updated") or ""), str(c.get("seen_at") or ""))
    if helper and helper["at"] < str(c.get("seen_at") or "") and (helper["ended"] or minutes(helper["at"], now) >= SILENT) and not told(c):
        helper = None  # that one was for an earlier step
    if helper:
        quiet = minutes(max(news, helper["at"]), now)
        if helper["ended"]:  # at first the assistant still reads its answer
            return state("idle", helper["at"]) if quiet >= LEFT else state("working", helper["since"], c.get("action"))
        if quiet >= SILENT:
            return state("stopped", "", helper["doing"], f"No sign from your assistant for {minutes(helper['at'], now)} min")
        return state("working", helper["since"], helper["doing"], last=helper["at"], key=c.get("key"))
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
