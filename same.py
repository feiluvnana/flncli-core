"""One item for one piece of work. Finds the item that a new signal is about, and the items that are about the same thing.

What names a piece of work: its PR or issue, its ticket key and its Slack thread. Another link (a board, a document, a folder)
can belong to many tasks, so it only counts together with the same title. A PR that an item only mentions (in `refs`) is no
match, because two different items can mention the same one.
"""
import re

import slack

LINK = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/(?:pull|issues)/(\d+)")
REF = re.compile(r"[\w.-]+/[\w.-]+#\d+")
TICKET = re.compile(r"[A-Z][A-Z0-9_]*-\d+")
ONE = ("draft", "send", "challenge", "question")  # an item has room for one of each
SOURCES = ("issue", "ask", "choice")  # news of these kinds can become an item. The others are about a PR of the user


def ref_of(url):
    """`owner/repo#5` of a GitHub link, or None."""
    m = LINK.match(url or "")
    return m and f"{m[1]}#{m[2]}"


def quiet(x):
    """The one line of a Slack channel with every request that is not aimed at the user."""
    return x.get("from") == "Slack" and str(x.get("ref") or x.get("key")).endswith("-all")


def prs(c):
    return [c["pr"]] if isinstance(c.get("pr"), str) else c.get("pr") or []


def mains(c):
    """What this item or row is about: its own PRs, else its link, else the one PR that a Slack request asks about."""
    if prs(c):
        return set(prs(c))
    if own := ref_of(c.get("url")) or (REF.fullmatch(c.get("ref") or "") or [None])[0]:
        return {own}
    asked = {ref_of(r.get("url")) for r in c.get("refs", [])} - {None} if c.get("from") == "Slack" and not quiet(c) else set()
    return asked if len(asked) == 1 else set()


def threads(c):
    return {c.get("thread"), slack.thread_of(c.get("url")), *(slack.thread_of(s.get("url")) for s in c.get("signals", []))} - {None}


def ticket(c):
    """The ticket this item is: its key, or the end of its link."""
    return next((t for t in (c.get("key"), c.get("ref"), re.split(r"[?#]", c.get("url") or "")[0].rstrip("/").split("/")[-1]) if t and TICKET.fullmatch(t)), None)


def links(c):
    """Its own link and those of its news. One that can stand for many tasks comes with the title."""
    rows = [x for x in (c, *c.get("signals", [])) if x.get("url")]
    return {x["url"] if ref_of(x["url"]) or slack.thread_of(x["url"]) or ticket({"url": x["url"]}) else " ".join([x["url"], *(x.get("title") or "").lower().split()]) for x in rows}


def names(c):
    """Everything that proves two things are the same work."""
    return {*mains(c), *threads(c), *links(c), ticket(c)} - {None, ""}


def clash(c, d):
    """Both have a text of their own where an item has room for one, so folding would lose one of them."""
    return any(c.get(k) and d.get(k) and c[k] != d[k] for k in ONE)


def real(c):
    """A piece of work: not a chat, news, a routine of the day or the quiet line of a channel."""
    return bool(c.get("key")) and not c.get("fyi") and not c.get("run") and c.get("kind") not in ("chat", "news", "practice") and c.get("from") != "Routine" and not quiet(c)


def mentions(ask, c):
    """A Slack request that names one ticket is about that ticket."""
    return ask.get("from") == "Slack" and ticket(c) is not None and set(TICKET.findall(ask.get("title") or "")) == {ticket(c)}


def find(x, items):
    """The item this row is about, an open one first. A ticket key that is only mentioned in the text finds its open ticket."""
    if quiet(x):
        return None
    mine = names(x)
    found = [c for c in items if real(c) and names(c) & mine]
    said = set(TICKET.findall(x.get("title") or ""))
    open_ = [c for c in found if c.get("stage") != "done"] or [c for c in items if real(c) and c.get("stage") != "done" and len(said) == 1 and ticket(c) in said]
    return min(open_ or found, key=lambda c: (c.get("since") or "9", c["key"]), default=None)


def pairs(items):
    """[(the item to keep, the one to fold into it)] of open items that are the same work. Two tickets, or two branches of code, stay apart."""
    left, out = sorted((c for c in items if real(c) and c.get("stage") not in ("done", None)), key=lambda c: (not c.get("repos"), not ticket(c), c.get("since") or "9", c["key"])), []
    while left:
        c = left.pop(0)
        for d in left[:]:
            if (names(c) & names(d) or mentions(c, d) or mentions(d, c)) and not (c.get("repos") and d.get("repos")) and len({ticket(c), ticket(d)} - {None}) < 2 and d.get("turn") != "claude" and not clash(c, d):
                out.append((c, d))
                left.remove(d)
    return out


def free(id_, taken):
    """The next ID of the same form that nobody has: r1 gives r2."""
    m = re.fullmatch(r"(.*?)(\d*)", str(id_))
    n = int(m[2] or 1) + 1
    while f"{m[1]}{n}" in taken:
        n += 1
    return f"{m[1]}{n}"


def join(a, b):
    """Both lists without the entries that are equal. Two different entries with one ID both stay, the second with a new ID."""
    out = list(a)
    for x in b:
        if x in out:
            continue
        taken = {str(y["id"]) for y in out if isinstance(y, dict) and "id" in y}
        out.append({**x, "id": free(x["id"], taken)} if isinstance(x, dict) and str(x.get("id")) in taken else x)
    return out


def fold(c, d, at):
    """Put everything `d` says into `c`. Nothing `c` has is overwritten."""
    for k, v in d.items():
        if k in ("key", "title", "stage", "turn", "action", "since", "updated", "inbox", "seen", "open_from", "signals", "digest", "low"):
            continue
        if isinstance(v, list) and isinstance(c.get(k), list):
            c[k] = join(c[k], v)
        elif k == "cseq":  # the number of the last comment
            c[k] = max(c.get(k, 0), v)
        elif k == "pr" and c.get(k):
            c[k] = list(dict.fromkeys(prs(c) + prs(d)))
        elif not c.get(k):
            c[k] = v
    signals = [*c.get("signals", []), {"at": d.get("since") or at, "from": d.get("from") or "", "by": d.get("by") or "", "title": d.get("title") or d["key"], "url": d.get("url") or ""}, *d.get("signals", [])]
    c["signals"] = [{k: v for k, v in s.items() if v} for s in signals][-20:]
    if d.get("stage") != "candidate" and c.get("stage") == "candidate":
        c.update({k: d[k] for k in ("stage", "turn", "action") if k in d}, since=at)
    elif d.get("stage") != "candidate" and d.get("turn") == "you" and c.get("turn") == "others":  # work nobody took yet does not end the waiting
        c.update(turn="you", action=d.get("action") or d.get("title") or "", since=at)
