"""What happened and what it cost. Every change on the page writes one line to stats/log.jsonl; nothing is sent anywhere."""
import collections
import datetime
import json
import re
from pathlib import Path

import config

LOG = config.STATE / "stats" / "log.jsonl"
_files = {}  # chat file -> (size, rows), so a long chat is read again only when it grew


def log(kind, **more):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a") as f:
        f.write(json.dumps({"at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "kind": kind, **more}, ensure_ascii=False) + "\n")


def usage(agent, size, d, why):
    """Tokens of one job, from the agent's JSON output. Claude and Cursor name the fields differently."""
    u = d.get("usage") or {}
    get = lambda *names: next((u[n] for n in names if isinstance(u.get(n), int)), 0)
    if u:
        log("tokens", agent=agent, model=size, why=why, input=get("input_tokens", "inputTokens"), output=get("output_tokens", "outputTokens"),
            cached=get("cache_read_input_tokens", "cacheReadTokens"), written=get("cache_creation_input_tokens", "cacheWriteTokens"),
            **({"usd": round(d["total_cost_usd"], 5)} if d.get("total_cost_usd") else {}))


def _chat(path):
    """Tokens in a Claude chat file, each answer once (one answer can span several lines)."""
    size = path.stat().st_size
    if _files.get(path, (None,))[0] == size:
        return _files[path][1]
    rows = {}
    for line in path.open(errors="replace"):
        if '"usage"' not in line:
            continue
        try:
            d = json.loads(line)
        except ValueError:
            continue
        m = d.get("message") or {}
        u = m.get("usage")
        if d.get("type") == "assistant" and u and not m.get("model", "").startswith("<"):
            day = datetime.datetime.fromisoformat(d["timestamp"].replace("Z", "+00:00")).astimezone().date().isoformat()
            rows[m.get("id")] = {"day": day, "model": re.sub(r"^claude-|-\d{8}$", "", m["model"]), "input": u.get("input_tokens", 0),
                                 "output": u.get("output_tokens", 0), "cached": u.get("cache_read_input_tokens", 0),
                                 "written": u.get("cache_creation_input_tokens", 0)}
    _files[path] = (size, list(rows.values()))
    return _files[path][1]


def summary():
    """{"days": {day: {count name: n}}, "tokens": [{day, model, input, output, cached, written}]}"""
    days, tokens, chats, record, sent = collections.defaultdict(collections.Counter), [], set(), [], []
    try:
        lines = LOG.read_text().splitlines()
    except OSError:
        lines = []
    for line in lines:
        try:
            x = json.loads(line)
        except ValueError:
            continue
        c, k = days[x["at"][:10]], x["kind"]
        if k == "tokens":
            tokens.append({"day": x["at"][:10], **{n: x.get(n, 0) for n in ("model", "input", "output", "cached", "written")}})
        elif k == "chat":
            c["chats"] += 1
            if x.get("agent") == "claude":
                chats.add(x["id"])
        elif k == "stage":
            c["started"] += x["to"] == "code"
            if x["to"] == "done" and x.get("was") != "candidate" and x.get("how") != "Skipped":
                how = "handled" if x.get("was") == "action" else "finished"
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
        for f in [base / f"{sid}.jsonl", *(base / sid / "subagents").glob("*.jsonl")]:
            if f.exists():
                tokens += _chat(f)
    total = collections.defaultdict(collections.Counter)
    for t in tokens:
        total[t["day"], t["model"]].update({n: t[n] for n in ("input", "output", "cached", "written")})
    return {"days": days, "tokens": [{"day": d, "model": m, **c} for (d, m), c in sorted(total.items())],
            "record": record[-300:], "sent": sent[-100:]}
