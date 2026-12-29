"""What happened and what it cost. Every change on the page writes one line to stats/log.jsonl; nothing is sent anywhere."""
import collections
import contextlib
import datetime
import json
import re
import threading
from pathlib import Path

import config
import groups
import system

LOG = config.STATE / "stats" / "log.jsonl"
USED = LOG.with_name("usage.jsonl")
_files = {}  # chat file -> (size, rows), so a long chat is read again only when it grew


def log(kind, **more):
    with contextlib.suppress(OSError):  # a full disk loses the line, and never what it is about
        system.append(LOG, json.dumps({"at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "kind": kind, **more}, ensure_ascii=False) + "\n")


# What the page may report as used: the name in board.html and what it is. A name that is not here or in EVENTS is never written, so no text of the user can get in
USES = {
    "view:today": "Today", "view:item": "A task", "view:code": "Code changes", "view:asked": "A review request", "view:quiz": "Challenge",
    "view:chat": "Chat", "view:memory": "Memory", "view:workflows": "Workflows", "view:overview": "Settings", "view:stats": "Statistics", "view:modules": "Tools", "view:about": "About flncli", "view:changes": "Changes",
    "allow": "Allow a text to be sent", "deny": "Don't send a text", "reply": "Answer your assistant's question", "asknote": "Tell your assistant what to do",
    "skip": "Skip a review", "skipwhy": "Say why a suggestion was skipped", "skipall": "Skip all suggested tasks", "give": "Give a review or a task to your assistant", "pick": "Start a suggested task", "close": "Close or skip a task", "reopen": "Put a task back",
    "later": "Put a task off", "dueday": "Set a due day", "nudge": "Answer a reminder", "todo": "Tick a step that came up", "skiptodo": "Skip a step that came up", "addtask": "Add a task", "rev": "Accept or refuse a code change",
    "draft": "Accept or change a draft", "guess": "Guess before looking", "c": "Comment on a line", "ex": "Hide or show explanations", "split": "Side by side view",
    "v": "Mark a file as viewed", "t": "Mark a test result", "tdone": "Send test results", "recap": "Recap or translate", "autorecap": "Automatic recaps", "reveal": "Show a file in its folder",
    "copy": "Copy a path", "copyof": "Copy a text", "pickq": "Answer a question", "idk": "Say I don't know", "next": "Next question", "quizmore": "Ask for questions about a project", "redo": "Take questions again",
    "skipquiz": "Leave the questions for later", "scan": "Ask for a scan", "checknow": "Check all sources now", "seen": "Mark news as seen", "away": "Put away what came in while you were away", "set": "Change a setting", "install": "Ask to install a program", "savelearned": "Edit what it learned",
    "undo": "Undo a change", "apply": "Apply a change to flncli", "refuse": "Say no to a change of flncli", "dailynew": "Make the daily note again", "metric": "Change the chart", "period": "Change the period", "clearuse": "Clear this list",
    "fold:grp": "Fold a group", "fold:daily": "Open the daily note", "fold:coming": "Open Coming up", "fold:did": "Open older explanations", "fold:steps": "Open the steps",
    "fold:refs": "Open the references", "fold:plain": "Open In plain words", "fold:checks": "Open the checks", "fold:notes": "Open the notes", "fold:reading": "Open the reading order",
    "fold:menu": "Open the menu of an item", "fold:hints": "Open the hints", "fold:q": "Open an answered question", "fold:stats": "Open a statistics part",
    "fold:mod": "Open a tool", "fold:before": "Open the draft before", "fold:tried": "Open the steps that were tried", "fold:passed": "Open the checks that passed",
    "fold:set": "Open a settings part", "fold:mem": "Open a change", "fold:run": "Open what a change would run", "fold:about": "Open a part of About",
    "k": "Open something from a list", "mod": "Change the tab", "link": "Open a link", "fill": "Take a suggested text", "csave": "Save a comment", "ccancel": "Cancel a comment", "un": "Delete a comment",
    "do": "Start or stop the assistant or flncli", "svc": "Start or stop a test environment", "pastmore": "Show more past chats",
    "wfon": "Turn a workflow on", "wfoff": "Turn a workflow off", "wfrun": "Start or try a workflow", "wfstep": "Go on with a step of a workflow", "wfalways": "Allow a step of a workflow every time", "wffix": "Let the assistant correct a workflow",
    "fold:wff": "Open a file of a workflow", "fold:wfr": "Open what a run did", "fold:wfw": "Open what a workflow runs", "fold:wfd": "Open the details of a workflow", "fold:wfm": "Open More on a run"}


LENGTHS = ("0", "1-20", "21-100", "101-400", "400+")  # all that is ever known about a text
PLACES = {"chat": "chat", "item": "notes on a task", "memory": "Memory", "reply": "answers", "deny": "what should change", "draft": "changes of a draft", "comment": "comments on code",
          "test": "test notes", "learned": "what it should remember", "add": "new tasks"}  # where the user writes
DEAD = {"tag": "a label", "tile": "a number", "line": "a line", "title": "a title"}  # what looks as if it could be clicked
# What else the page may report, and the only values each may have. A number is the highest one allowed
EVENTS = {"visit": {"wide": ("narrow", "middle", "wide")}, "look": {"on": [k for k in USES if k.startswith("view:")], "sec": 1800}, "search": {"found": (True, False)}, "unsent": {"on": PLACES, "len": LENGTHS},
          "error": {"on": USES, "how": ("save", "empty", "changed", "copy", "other")}, "dead": {"on": DEAD}, "again": {"on": USES}, "button": {}}
DECIDED = ("as it is", "changed", "no", "choice", "own words", "picked", "skipped", "done", "given", "back", "reminded", "answered")
VISIT, NAME, BATCH = re.compile(r"[0-9a-f]{8}"), re.compile(r"[\w-]{1,40}(\.[\w-]{1,40})?"), 200
KEEP, COUNTS, LIMIT = 90, 400, 8_000_000  # days with every row, days with counts for each day, and bytes of the file
_lock, _short, _was, _seen = threading.Lock(), {}, {}, {}


def _now():
    return datetime.datetime.now().astimezone()


def _kind(c):
    url, src = str(c.get("url") or ""), c.get("from")
    return ("routine" if src == "Routine" else "own" if src == "You" else "channel" if c.get("digest") else "team" if c.get("low") else
            "message" if src == "Slack" else ("pr" if c.get("pr") else "review") if "/pull/" in url else "issue" if "/issues/" in url else "other")


def _about(c, at):
    """What the server knows about an item: its key, list, stage, source and kind, and for how long it has been the user's turn. Never its title or text."""
    if not c:
        return {}
    out = {"group": groups.group(c), "stage": c.get("stage"), "kind": _kind(c), **({"key": c["key"]} if c.get("key") else {})}
    if re.fullmatch(r"[\w .&+-]{1,24}", str(c.get("from") or "")):  # the name of a source
        out["src"] = c["from"]
    if out["group"] == "you" and c.get("since"):
        try:
            if (wait := int((at - datetime.datetime.fromisoformat(c["since"])).total_seconds())) >= 0:
                out["wait"] = wait
        except (ValueError, TypeError):
            pass
    return out


def used(what, more=None, item=lambda key: {}):
    """One use of a button or view, or one of EVENTS. Whatever is not a known name, a short choice or a number in its limits is refused. `item` finds the item of a key."""
    if not isinstance(what, str) or what not in USES and what not in EVENTS:
        raise ValueError("not a known part of the page")
    more = more or {}
    fields = {"ago": 40 * 86400, **({"how": ("open", "shut")} if what.startswith("fold:") else EVENTS.get(what, {}))}
    good = lambda v, can: type(v) is int and 0 <= v <= can if isinstance(can, int) else isinstance(v, (str, bool)) and v in can
    if set(more) - set(fields) - {"key", "visit"} or not all(good(more[k], can) for k, can in fields.items() if k in more):
        raise ValueError("not a known value")
    if "visit" in more and not (isinstance(more["visit"], str) and VISIT.fullmatch(more["visit"])):
        raise ValueError("not a visit")
    at = _now() - datetime.timedelta(seconds=more.get("ago", 0))
    c = item(more["key"]) if "key" in more else {}  # a key that no item has is left out: it could be anything
    then, before = _was.get(c.get("key"), (at, c))  # the page sends a little later. What was seen before a click was the item before that click
    keep([{"at": at.isoformat(timespec="seconds"), "what": what, **{k: more[k] for k in more if k not in ("key", "ago")}, **_about(before if at < then else c, at)}])


def meant(b, c):
    """The rows for a click that decides something, read before it is done: what the user does with a text to send, a draft, a question, an offer or a setting. `keep` writes them when it worked."""
    try:
        t, text, how = b.get("type"), str(b.get("text") or b.get("note") or b.get("title") or "").strip(), b.get("how")
        at, own = _now(), any(x.get("status") == "new" for x in c.get("comments") or [])
        on, how = {"allow": ("send", "as it is"), "deny": ("send", "changed" if text else "no"), "code_review": ("code" if c.get("repos") else "draft", "changed" if text or own or not b.get("ok") else "as it is"),
                   "reply": ("question", "choice" if text in ((c.get("question") or {}).get("options") or []) else "own words"), "pick": ("item", "picked"), "skip": ("item", "skipped"),
                   "close": ("item", how), "give": ("item", "given"), "review": ("item", "given"), "reopen": ("item", "back"), "todo": ("step", "skipped" if how == "skipped" else "done"), "nudge": ("reminder", how)}.get(t, ("", ""))
        place = {"note": "chat" if c.get("key") == "chat" or b.get("key") == "chat" else "item", "memory_ask": "memory", "comment": "comment", "learned": "learned", "add": "add", "deny": "deny", "code_review": "draft",
                 "reply": "" if how == "choice" else "reply"}.get(t)
        base = {"at": at.isoformat(timespec="seconds")}
        rows = [{**base, "what": "did", "on": on, "how": how, **_about(c, at)}] if on and how in DECIDED else []
        if place and text:
            rows.append({**base, "what": "text", "on": place, "len": next((n for n, most in zip(LENGTHS[1:], (20, 100, 400)) if len(text) <= most), LENGTHS[-1]), **_about(c, at)})
        if t in ("settings", "module"):
            names = [f"{b['name']}.{k}" if t == "module" else k for k in b["values"]]
            rows += [{**base, "what": "did", "on": "setting", "name": n} for n in names if NAME.fullmatch(n)]
        if c.get("key") and (on or place):
            _was.pop(c["key"], None)
            _was[c["key"]] = (at, c)
            for old in list(_was)[:-50]:
                del _was[old]
        return rows
    except Exception:  # counting never stands between the user and a click
        return []


def keep(rows):
    """Write rows of the usage record, unless the setting is off. A full disk or a locked file loses them and nothing else."""
    if not rows or not config.setting("usage_on"):
        return
    with _lock, contextlib.suppress(OSError):
        USED.parent.mkdir(parents=True, exist_ok=True)
        size, today = USED.stat().st_size if USED.exists() else 0, datetime.date.today()
        if size and (_short.get(USED) != today or size > LIMIT):
            _shorten(today, LIMIT if size <= LIMIT else LIMIT // 2)
        _short[USED] = today
        system.append(USED, "".join(json.dumps(x) + "\n" for x in rows))


def _shorten(today, goal):
    """Rows older than KEEP days become counts for each day, younger ones only when the file is still too large. So it never grows without limit."""
    rows, day = [x for x in _lines(USED) if isinstance(x, dict) and isinstance(x.get("at"), str)], lambda n: (today - datetime.timedelta(days=n)).isoformat()
    for days in (KEEP, 30, 7, 0, -1):
        new, counts = [], collections.defaultdict(lambda: [0, 0])
        for x in rows:
            if x["at"][:10] >= day(days) and "n" not in x:
                new.append(x)
            elif x["at"][:10] >= day(COUNTS):
                n = counts[(x["at"][:10], *((k, x[k]) for k in ("what", "on", "how", "found", "src", "kind") if k in x))]
                n[0] += x.get("n", 1)
                n[1] += x.get("sec", 0)
        rows = [{"at": at, **dict(more), "n": n, **({"sec": sec} if sec else {})} for (at, *more), (n, sec) in sorted(counts.items(), key=str)] + new
        text = "".join(json.dumps(x) + "\n" for x in rows)
        if len(text) <= goal:
            break
    system.save(USED, text)


def used_summary():
    """{"on": bool, "used": [{name, times, last}] most used first, "never": [name], "noticed": [text]}"""
    import insights  # it imports this file
    on, sign = config.setting("usage_on"), (USED.stat().st_mtime_ns, USED.stat().st_size, datetime.date.today()) if USED.exists() else None
    if _seen.get("sign") != sign or not sign:
        seen = collections.defaultdict(lambda: [0, ""])
        for x in _lines(USED):
            if x.get("what") in USES:
                seen[x["what"]][0] += x.get("n", 1)
                seen[x["what"]][1] = x["at"][:10]
        _seen.update(sign=sign, all={"used": [{"name": USES[k], "times": n, "last": at} for k, (n, at) in sorted(seen.items(), key=lambda x: -x[1][0])],
                                     "never": [v for k, v in USES.items() if k not in seen], "noticed": [x["text"] for x in insights.insights()]})
    return {"on": on, **_seen["all"]}


def clear_used():
    with _lock:
        USED.unlink(missing_ok=True)


def _lines(path):
    for line in system.lines(path):
        try:
            x = json.loads(line)
        except ValueError:
            continue
        if isinstance(x, dict):
            yield x


def usage(agent, size, d, why):
    """Tokens of one job, from the agent's JSON output, also when the job failed. Claude and Cursor name the fields differently."""
    u = d.get("usage") or {}
    get = lambda *names: next((u[n] for n in names if isinstance(u.get(n), int)), 0)
    if u:
        if used_ := {k: v for k, v in (d.get("modelUsage") or {}).items() if isinstance(v, dict)}:  # the real model, so it is the same name as in the chat files
            size = _name(max(used_, key=lambda k: used_[k].get("outputTokens") or 0))
        log("tokens", agent=agent, model=size, why=why, input=get("input_tokens", "inputTokens"), output=get("output_tokens", "outputTokens"),
            cached=get("cache_read_input_tokens", "cacheReadTokens"), written=get("cache_creation_input_tokens", "cacheWriteTokens"),
            **({"failed": True} if d.get("is_error") else {}), **({"usd": round(d["total_cost_usd"], 5)} if d.get("total_cost_usd") else {}))


def _name(model):
    return re.sub(r"^claude-|-\d{8}(?=$|\[)|\[.*\]$", "", model)


def _chat(path):
    """Tokens in a Claude chat file, each answer once (one answer can span several lines).

    The first answer also has `chats` and `start` (what was loaded before any work), the one after a summary of a full chat has `full`.
    """
    size = path.stat().st_size
    if _files.get(path, (None,))[0] == size:
        return _files[path][1]
    rows, full = {}, 0
    with path.open(encoding="utf-8", errors="replace") as lines:
        for line in lines:
            if '"usage"' not in line and '"compact_boundary"' not in line:
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue
            full += d.get("type") == "system" and d.get("subtype") == "compact_boundary"
            m = d.get("message") or {}
            u = m.get("usage")
            if d.get("type") == "assistant" and u and not m.get("model", "").startswith("<"):
                day = datetime.datetime.fromisoformat(d["timestamp"].replace("Z", "+00:00")).astimezone().date().isoformat()
                n = {"input": u.get("input_tokens", 0), "cached": u.get("cache_read_input_tokens", 0), "written": u.get("cache_creation_input_tokens", 0)}
                more = {k: v for k, v in rows.get(m.get("id"), {}).items() if k in ("chats", "start", "full")}  # an earlier line of the same answer
                if not rows:
                    more = {"chats": 1, "start": sum(n.values())}
                if full:
                    more["full"], full = more.get("full", 0) + full, 0
                rows[m.get("id")] = {"day": day, "model": _name(m["model"]), "output": u.get("output_tokens", 0), **n, **more}
    _files[path] = (size, list(rows.values()))
    return _files[path][1]


def summary():
    """{"days": {day: {count name: n}}, "tokens": [{day, model, input, output, cached, written}], "jobs": the same per job with runs and usd}

    A run of the jobs "chat" and "helpers" is one answer of the model; they report no cost.
    They also have chats (how many started), start (the tokens of their first answers) and full (how often one was full and got summarized).
    """
    days, tokens, chats, record, sent = collections.defaultdict(collections.Counter), [], set(), [], []
    for x in _lines(LOG):
        c, k = days[x["at"][:10]], x["kind"]
        if k == "tokens":
            tokens.append({"day": x["at"][:10], "job": x.get("why") or "job", **{n: x.get(n, 0) for n in ("model", "input", "output", "cached", "written", "usd")}})
        elif k == "chat":
            c["chats"] += 1
            if x.get("agent") == "claude":
                chats.add(x["id"])
        elif k == "stage" and x.get("trial"):
            pass  # a workflow that was only tried
        elif k == "stage":
            c["started"] += x["to"] == "code"
            if x["to"] == "done" and (x.get("was") != "candidate" or x.get("how") == "Skipped"):
                how = "skipped" if x.get("how") == "Skipped" else "handled" if x.get("was") == "action" else "finished"
                c[how] += 1
                record.append({"day": x["at"][:10], "key": x["key"], "title": x.get("title", ""), "as": how})
        elif k == "reopen":  # put back, so its last end does not count
            if last := next((r for r in reversed(record) if r["key"] == x["key"]), None):
                record.remove(last)
                days[last["day"]][last["as"]] -= 1
        elif k == "sent":
            c["sent"] += 1
            sent.append({n: x.get(n, "") for n in ("at", "key", "what", "title", "url")})
        elif k == "mark":
            c["answered"] += 1
            c["right"] += x["mark"] == "pass"
        elif k == "event":
            c[x["type"]] += x.get("n", 1)
        else:
            c[k] += 1
    base = Path.home() / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(config.WORK))
    for sid in chats:  # the chat and the helpers it started
        for f in [base / f"{sid}.jsonl", *(base / sid / "subagents").rglob("*.jsonl")]:
            if f.exists():
                tokens += [{**t, "job": "chat" if f.parent == base else "helpers"} for t in _chat(f)]
    total, jobs = collections.defaultdict(collections.Counter), collections.defaultdict(collections.Counter)
    for t in tokens:
        n = {n: t[n] for n in ("input", "output", "cached", "written")}
        total[t["day"], t["model"]].update(n)
        jobs[t["day"], t["job"], t["model"]].update({"runs": 1, "usd": t.get("usd", 0), **n, **{k: t[k] for k in ("chats", "start", "full") if k in t}})
    return {"days": days, "tokens": [{"day": d, "model": m, **c} for (d, m), c in sorted(total.items())],
            "jobs": [{"day": d, "job": j, "model": m, **c} for (d, j, m), c in sorted(jobs.items())], "usage": used_summary(),
            "record": [x for x in record if x["as"] != "skipped"][-300:], "sent": sent[-100:]}


def table(days=7):
    """What each job used in the last days, biggest first, as short text."""
    since, sums = (datetime.date.today() - datetime.timedelta(days=days - 1)).isoformat(), collections.defaultdict(collections.Counter)
    for j in summary()["jobs"]:
        if j["day"] >= since:
            sums[j["job"], j["model"]].update({k: v for k, v in j.items() if k not in ("day", "job", "model")})
    nice = lambda n: f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.0f}k" if n >= 1000 else str(n)
    out = [f"Tokens since {since}. new = input + cache writes, read = cache reads (about a tenth of the price)\n"
           "chats = started, start = tokens loaded before any work, on average, full = summarized because it was too long", f"{'job':<12}{'model':<14}{'runs':>6}{'new':>8}{'read':>8}{'out':>8}{'usd':>8}{'chats':>7}{'start':>7}{'full':>6}"]
    for (job, m), c in sorted(sums.items(), key=lambda x: -(x[1]["input"] + x[1]["written"] * 1.25 + x[1]["cached"] / 10 + x[1]["output"] * 5)):
        out.append(f"{job[:11]:<12}{m[:13]:<14}{c['runs']:>6}{nice(c['input'] + c['written']):>8}{nice(c['cached']):>8}{nice(c['output']):>8}{(format(c['usd'], '.2f') if c['usd'] else '-'):>8}"
                   + (f"{c['chats']:>7}{nice(c['start'] // c['chats']):>7}{c['full']:>6}" if c["chats"] else ""))
    return "\n".join(out)


def used_table(noticed=True):
    """How the page is used, short enough for a model to read."""
    u = used_summary()
    if not u["on"] and not u["used"]:
        return "Usage tracking is turned off in Settings"
    if not u["used"]:
        return "Nothing recorded yet"
    return "\n".join([*(["Noticed in the last 30 days:", *(f"- {x}" for x in u["noticed"]), "Used:"] if noticed and u["noticed"] else []),
                      *(f"{x['times']}x {x['name']} (last {x['last'][5:]})" for x in u["used"]), "Never used: " + (", ".join(u["never"]) or "nothing"),
                      *([] if u["on"] else ["Tracking is turned off, so newer use is missing"])])
