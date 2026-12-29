"""What the page says about the progress of one item: the label at the top, its steps, and the result of its questions.

One rule: say only what is recorded. A step without a record says nothing, and a finished or delivered item shows nothing as still open."""
import re

import challenge
import loader
import worth

STEPS = (("code", "You check the work"), ("test", "You try it"), ("review", "Your assistant checks it"),
         ("quiz", "Questions, so you know it well"), ("ready", "Deliver"))
STATES = {"OPEN": ("", "pr", "Open"), "MERGED": ("done", "check", "Merged"), "CLOSED": ("draft", "closed", "Closed")}


def tally(c):
    """The questions of one challenge. The same question asked again (q1, then q1b, or "again": "q1") counts once.
    Nothing while the module Challenge is off."""
    ch = loader.on("challenge") and c.get("challenge") or {}
    items = [q for q in ch.get("items") or [] if q.get("id")]
    ids, tries = {q["id"] for q in items}, {}
    for q in items:
        first = q["id"]
        while (m := re.fullmatch(r"(.+?)[b-z]", first)) and m[1] in ids:
            first = m[1]
        tries.setdefault(q["again"] if q.get("again") in ids else first, []).append(q)
    done = [t for t in tries.values() if any(q.get("verdict") in challenge.MARKS for q in t)]
    return {"total": len(tries), "open": len(tries) - len(done),
            "right": sum(any(q.get("verdict") == "pass" for q in t) for t in done), "first": ch["rounds"][0]["right"] if ch.get("rounds") else sum(t[0].get("verdict") == "pass" for t in done)}


def _quiz(c, past):
    t = tally(c)
    if not t["total"]:  # nobody asked anything, so nobody passed either
        return ("next", "Not written yet") if challenge.wanted(c) else ("skipped", "")
    if t["open"]:  # they stay open, also when the item moved on
        return "next" if past else "", f"{t['open']} not answered"
    return "", "Passed" if t["first"] == t["total"] else f"Passed, {t['first']} of {t['total']} right the first time"


def _tests(c, past):
    results = [t.get("result") for t in c.get("tests") or []]
    if not results or past and not all(results):
        return "", ""
    if not all(results):  # still trying, so "0 of 5 work" would sound like five failures
        return "", f"{sum(map(bool, results))} of {len(results)} tried"
    return "", f"{results.count('pass')} of {len(results)} work"


def _review(c, past):
    n = len(c.get("review") or [])
    return "", ("1 finding" if n == 1 else f"{n} findings") if n else ""


def steps(c, names=None):
    """[{"id", "name", "state", "text"}] with the states past, skipped, now and next. None when the item has no steps."""
    names = [tuple(s[:2]) for s in names or STEPS]
    if not loader.on("challenge") and c.get("stage") != "quiz":  # an item that stands there keeps its place until it moves on
        names = [s for s in names if s[0] != "quiz"]
    at, done = next((n for n, s in enumerate(names) if s[0] == c.get("stage")), -1), c.get("stage") == "done"
    if c.get("turn") == "others" and c.get("sent") and c.get("prs") and at >= 0:  # it went out and waits there, whatever step was written last
        at = next((n for n, s in enumerate(names) if s[0] == "ready"), at)
    if c.get("from") == "Routine" and not any(c.get(k) for k in ("pr", "repos", "branch", "tests", "review", "challenge")):
        return None  # a routine is a thing to do. Without work of this kind on it, "You try it" would be a wrong story
    if c.get("steps") is False or c.get("auto") or at < 0 and not (done and c.get("pr")) or c.get("skipped"):
        return None
    out = []
    for n, (id_, name) in enumerate(names):
        past = done or n < at
        kind, text = {"test": _tests, "review": _review, "quiz": _quiz}.get(id_, lambda *_: ("", ""))(c, past)
        making = id_ == "code" and n == at and c.get("turn") == "claude"  # there is nothing to check yet
        if making:
            out.append({"id": "make", "name": "Your assistant works on it", "text": "", "state": "now"})
        out.append({"id": id_, "name": name, "text": text, "state": (kind or "past") if past else "now" if n == at and not making else "next"})
    return out


def label(c):
    """[look, icon, text] at the top of the item. None when there is nothing to say that is sure."""
    group, prs, about = c.get("group"), c.get("prs") or [], c.get("about") or {}
    if group == "skipped":
        return ["draft", "skip", "Skipped"]
    if group == "dropped":
        return ["draft", "skip", "Not worth doing"]
    if group == "done":
        return ["done", "check", "Done"]
    if prs:
        return ["draft", "pr", "Draft"] if prs[0].get("draft") else ["", "pr", "Open"]
    if about.get("state") in STATES:
        return list(STATES[about["state"]])
    if group == "candidate":
        return ["draft", "ring", "Not started"]
    if group == "lead":
        return ["draft", "clock", worth.state(c)]
    if c.get("send"):
        return ["wait", "send", "On its way" if c["send"].get("allowed") else "Not sent yet"]
    if c.get("sent") and (c.get("stage") != "code" or group == "others"):  # what went out before says nothing about the work that goes on
        return ["wait", "clock", "Waiting for reply"] if group == "others" else ["", "check", "Sent"]
    return ["wait", "send", "Not sent yet"] if c.get("draft") and c.get("turn") == "you" and c.get("stage") in ("code", "ready") else None
