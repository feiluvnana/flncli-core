"""What happened and what it cost. Every change on the page writes one line to stats/log.jsonl; nothing is sent anywhere."""
import collections
import datetime
import json
import re
from pathlib import Path

import config

LOG = config.STATE / "stats" / "log.jsonl"
USED = LOG.with_name("usage.jsonl")
_files = {}  # chat file -> (size, rows), so a long chat is read again only when it grew


def log(kind, **more):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a") as f:
        f.write(json.dumps({"at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "kind": kind, **more}, ensure_ascii=False) + "\n")


# What the page may report as used: the name in board.html and what it is. Nothing else is ever written, so no text of the user can get in
USES = {
    "view:today": "Today", "view:item": "A task", "view:code": "Code changes", "view:asked": "A review request", "view:practice": "Practice",
    "view:past": "Past practice", "view:chat": "Chat", "view:memory": "Memory", "view:overview": "Overview", "view:challenge": "Challenge", "view:stats": "Statistics", "view:settings": "Settings", "view:about": "About flncli",
    "allow": "Allow a text to be sent", "deny": "Don't send a text", "reply": "Answer your assistant's question", "asknote": "Tell your assistant what to do",
    "skip": "Skip a review", "skipall": "Skip all suggested tasks", "give": "Give a review to the agent", "pick": "Start a suggested task", "close": "Close or skip a task", "reopen": "Put a task back",
    "later": "Put a task off", "dueday": "Set a due day", "nudge": "Answer a reminder", "todo": "Tick a step that came up", "addtask": "Add a task", "rev": "Accept or refuse a code change",
    "draft": "Accept or change a draft", "guess": "Guess before looking", "c": "Comment on a line", "ex": "Hide or show explanations", "split": "Side by side view",
    "v": "Mark a file as viewed", "t": "Mark a test result", "tdone": "Send test results", "recap": "Recap or translate", "autorecap": "Automatic recaps", "reveal": "Show a file in its folder",
    "copy": "Copy a path", "copyof": "Copy a text", "practice": "Start practice on a subject", "pgo": "Practise your own subject", "again": "Practise a past round again", "quiz": "Open a challenge",
    "send": "Answer a practice question", "idk": "Say I don't know", "pf": "Filter past practice", "drop": "Drop a question", "skipquiz": "Skip a quiz",
    "resume": "Take a skipped quiz", "scan": "Ask for a scan", "checknow": "Check all sources now", "set": "Change a setting", "savelearned": "Edit what it learned",
    "undo": "Undo a memory change", "dailynew": "Make the daily note again", "metric": "Change the chart", "period": "Change the period", "clearuse": "Clear this list",
    "fold:grp": "Fold a group", "fold:daily": "Open the daily note", "fold:coming": "Open Coming up", "fold:did": "Open older explanations", "fold:steps": "Open the steps",
    "fold:refs": "Open the references", "fold:plain": "Open In plain words", "fold:checks": "Open the checks", "fold:notes": "Open the notes", "fold:reading": "Open the reading order",
    "fold:menu": "Open the menu of an item", "fold:hints": "Open the hints", "fold:past": "Open a past question", "fold:stats": "Open a statistics part",
    "fold:set": "Open a settings part", "fold:mem": "Open a memory change", "fold:about": "Open a part of About"}


def used(what):
    """One use of a button or view. Unknown names are refused, and nothing is written while the setting is off."""
    if what not in USES:
        raise ValueError("not a known part of the page")
    if config.setting("usage_on"):
        USED.parent.mkdir(parents=True, exist_ok=True)
        with USED.open("a") as f:
            f.write(json.dumps({"at": datetime.datetime.now().astimezone().isoformat(timespec="minutes"), "what": what}) + "\n")


def used_summary():
    """{"on": bool, "used": [{name, times, last}] most used first, "never": [name]}"""
    seen = collections.defaultdict(lambda: [0, ""])
    for x in _lines(USED):
        if x.get("what") in USES:
            seen[x["what"]][0] += 1
            seen[x["what"]][1] = x["at"][:10]
    return {"on": config.setting("usage_on"), "used": [{"name": USES[k], "times": n, "last": at} for k, (n, at) in sorted(seen.items(), key=lambda x: -x[1][0])],
            "never": [v for k, v in USES.items() if k not in seen]}


def clear_used():
    USED.unlink(missing_ok=True)


def _lines(path):
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return
    for line in lines:
        try:
            yield json.loads(line)
        except ValueError:
            continue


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


def used_table():
    """How the page is used, short enough for a model to read."""
    u = used_summary()
    if not u["on"] and not u["used"]:
        return "Usage tracking is turned off in Settings"
    if not u["used"]:
        return "Nothing recorded yet"
    return "\n".join([*(f"{x['times']}x {x['name']} (last {x['last'][5:]})" for x in u["used"]), "Never used: " + (", ".join(u["never"]) or "nothing"),
                      *([] if u["on"] else ["Tracking is turned off, so newer use is missing"])])
