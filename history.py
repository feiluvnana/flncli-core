"""What the user and the assistant said and did about each item, in time order: state/history/<KEY>.jsonl.

flncli writes it by itself, by comparing an item before and after each change, so it costs the assistant nothing and `put` cannot
overwrite it. Lines are only added. One line: {"at", "by": "you" | "agent" | "flncli", "kind", ...}; `why` is the reason.
"""
import itertools
import json

import config
import system

DIR = config.STATE / "history"
NOT = ("practice", "news")  # practice keeps its own past, and the news item is only a mailbox
SEND = ("do", "to", "text")  # what a yes of the user covers
CUT = 20_000  # characters of one text
WHY = ("did", "draft", "question")  # a line of this kind must say why


def path(key):
    return DIR / f"{key}.jsonl"


def short(x):
    if isinstance(x, str):
        return x if len(x) <= CUT else x[:CUT] + " [...]"
    if isinstance(x, dict):
        return {k: short(v) for k, v in x.items()}
    return [short(i) for i in x] if isinstance(x, list) else x


def new(was, item, field):
    """Entries of a list which are not in the older item in this form."""
    old = was.get(field) if isinstance(was.get(field), list) else []
    return [x for x in item.get(field) or [] if isinstance(x, dict) and x not in old]


def changes(was, item, by, act=""):
    """The lines for one change of an item. `act` is the button the user pressed."""
    at, out = item.get("updated", ""), []
    add = lambda kind, who=by, when=at, **more: out.append({"at": when, "by": who, "kind": kind, **{k: v for k, v in more.items() if v not in (None, "", [], {})}})
    for e in item.get("inbox") or []:
        if e.get("seq", 0) > was.get("seq", 0):
            about = item.get("send") if e["type"] == "allow" else was.get("send") if e["type"] == "deny" else None  # the exact words which the user allowed or refused
            more = {k: v for k, v in e.items() if k not in ("seq", "at", "type", "check", "new", "earlier", "reply_with")}
            if about:
                more = {**{k: about.get(k) for k in SEND}, "note": more.get("text")}
            add(e["type"], "flncli" if e["type"] in ("after", "challenge") else "you", e.get("at") or at, **more)
    told = bool(out)
    for x in new(was, item, "did"):
        add("did", "agent", what=x.get("what"), why=x.get("why"))
    for x in new(was, item, "todo"):
        end = "done" if x.get("done") else "skipped" if x.get("skipped") else ""
        add(f"todo_{end}" if end else "todo", "you" if end else by, what=x.get("text"))
    for x in new(was, item, "comments"):
        if x.get("reply") and x["reply"] != next((c.get("reply") for c in was.get("comments") or [] if c.get("id") == x.get("id")), None):
            add("answered", "agent", question=x.get("text"), file=x.get("file"), text=x["reply"])
    for x in new(was, item, "review"):
        add("finding", "agent", **{k: v for k, v in x.items() if k in ("severity", "text", "status", "file", "line", "why")})
    old = {q.get("id"): q for q in (was.get("challenge") or {}).get("items") or []}
    for q in (item.get("challenge") or {}).get("items") or []:
        for a, b in itertools.zip_longest(q.get("answers") or [], old.get(q.get("id"), {}).get("answers") or [], fillvalue={}):
            if a and not b and "pick" in a:
                add("answer", "you", a.get("at") or at, question=q.get("question"), text=a.get("text"), verdict=a.get("verdict"))
            if a.get("feedback") and a["feedback"] != b.get("feedback"):
                add("feedback", "agent", question=q.get("question"), text=a["feedback"], verdict=a.get("verdict"))
    if isinstance(ask := item.get("question"), dict) and ask != was.get("question"):
        add("question", "agent", text=ask.get("text"), options=ask.get("options"), why=ask.get("why") or item.get("why"))
    send, before = item.get("send"), was.get("send")
    text = lambda s: isinstance(s, dict) and [s.get(k) for k in SEND]
    if isinstance(send, dict) and text(send) != text(before):
        add("draft", "agent", **{k: send.get(k) for k in SEND}, why=send.get("why") or item.get("why"))
    elif isinstance(before, dict) and not send and by == "agent" and act != "sent":
        add("withdrew", "agent", **{k: before.get(k) for k in SEND})
    if item.get("draft") and item["draft"] != was.get("draft"):
        add("draft", "agent", text=item["draft"], why=item.get("why"))
    if (told or act in ("answer", "next")) and was:  # the line of the user says it already
        return out
    moved = {k: item.get(k) for k in ("action", "now", "why", "summary") if item.get(k) and item.get(k) != was.get(k)}
    place = {k: item.get(k) for k in ("stage", "turn") if item.get(k) != was.get(k)}
    if by == "you" and act:
        add(act, text=item.get("action"), due=item.get("due") if act == "due" else None)
    elif (moved or place) and item.get("kind") != "chat":
        add("status", **moved, **place)
    return out


def record(was, item, by, act=""):
    """Add what changed. The first time, also what the item knew before there was a history."""
    if item.get("kind") in NOT:
        return
    lines = changes(was, item, by, act)
    if item["key"] == "chat" and item.get("talk"):  # chats.py puts each line into its own chat
        for x in lines:
            x.setdefault("chat", item["talk"])
    add(was, lines)


def add(item, lines):
    """Add lines about an item."""
    file = path(item["key"])
    if not file.exists() and item.get("updated"):
        lines = changes({}, item, "agent") + lines
    if not lines or item.get("kind") in NOT:
        return
    system.append(file, "".join(json.dumps(short(x), ensure_ascii=False) + "\n" for x in lines))


def line(text):
    """One line as a dict, {} when it was cut off as the computer stopped."""
    try:
        x = json.loads(text)
    except ValueError:
        return {}
    return x if isinstance(x, dict) and isinstance(x.get("at"), str) else {}


def read(item):
    """All lines of an item, oldest first. A line which should say why and does not has `gap`."""
    file, lines = path(item["key"]), []
    if file.exists():
        lines = [x for x in map(line, system.lines(file)) if x.get("by") and x.get("kind")]
    else:
        lines = changes({}, item, "agent")
    for x in lines:
        if x.get("by") == "agent" and not x.get("why") and (x.get("kind") in WHY or x.get("turn") == "you"):
            x["gap"] = True
    return sorted(lines, key=lambda x: x["at"])
