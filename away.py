"""While you were away: what happened between the last check before some days off and the first one after them. No model is used.

- An absence is a gap with a workday in it that was a day off, or three days and more without a check. A normal weekend is none, and nothing special happens then
- `start` notices it at the first check back and writes the two moments to state/hunt/away.json. Until the user has seen the summary, or DAYS workdays passed,
  slack.py keeps all news of these days instead of the newest few, and tidy.py leaves it alone
- `view` puts the summary together from the items that exist, each time the page asks. So it grows while Slack is still being read, and says how far that is
- What others did to the user's own PRs and issues comes from one question to GitHub, everything else from the first rows each source gives
- "Seen" puts away the news that was shown. What Slack brings later from these days is shown again, alone
"""
import datetime
import json
import re

import config
import routine
import system

LEAST = 3  # whole days without a check
DAYS = 3  # workdays after which the summary goes by itself
FIRST = 3600  # seconds after the return in which what a source brings counts as from these days. A message says itself when it was written
ROWS = 200  # rows of other sources that are kept
ONE = datetime.timedelta(days=1)
RANK = ("incident", "decision", "change", "release", "answer")  # what the Slack check says about news, the most important first
DID = ("Changes requested", "Merged", "Closed", "Approved", "Assigned to you", "Opened again", "Moved to", "Commented")  # the same for what others did
WHO = "login __typename"
EVENTS = {  # what is asked of the past of a PR or an issue: {its name: its fields}
    "CLOSED_EVENT": f"... on ClosedEvent{{createdAt actor{{{WHO}}}}}", "REOPENED_EVENT": f"... on ReopenedEvent{{createdAt actor{{{WHO}}}}}", "ISSUE_COMMENT": f"... on IssueComment{{createdAt actor:author{{{WHO}}}}}",
    "PROJECT_V2_ITEM_STATUS_CHANGED_EVENT": f"... on ProjectV2ItemStatusChangedEvent{{createdAt status actor{{{WHO}}}}}"}
PR = {**EVENTS, "MERGED_EVENT": f"... on MergedEvent{{createdAt actor{{{WHO}}}}}", "PULL_REQUEST_REVIEW": f"... on PullRequestReview{{createdAt state actor:author{{{WHO}}}}}"}
ISSUE = {**EVENTS, "ASSIGNED_EVENT": f"... on AssignedEvent{{createdAt actor{{{WHO}}} assignee{{... on User{{login}}}}}}"}


def _now():
    return datetime.datetime.now().astimezone()


def _file():
    return config.STATE / "hunt" / "away.json"


def _load():
    d = system.stored(_file())
    return d if isinstance(d.get("rows", []), list) else {}


def _save(d):
    _file().parent.mkdir(parents=True, exist_ok=True)
    system.save(_file(), json.dumps(d, ensure_ascii=False))


def _when(text):
    import watch
    return watch.when(text)


def _day(text):
    return datetime.datetime.fromisoformat(text).astimezone().date()


def gap(last, now):
    """Was the user away between these two days?"""
    days, free = [last + ONE * n for n in range(1, min((now - last).days, 1000))], routine.off()
    return any(routine.workday(d, ()) and (d in free or len(days) >= LEAST) for d in days)


def here(old):
    """What the list of news keeps for `start`: the last check on a workday. Checks on days off, while the computer is on, do not count."""
    return _now().isoformat(timespec="seconds") if routine.workday(_now().date(), routine.off()) else old.get("here") or old.get("at")


def start():
    """The first thing of every round. Before the first round after an absence, `rows.json` still knows when the last one was."""
    import slack
    import watch
    old, d, now = system.stored(watch.ROWS), _load(), _now()
    last = old.get("here") or old.get("at")
    if not _when(last) or not routine.workday(now.date(), routine.off()) or d.get("from") == last or not gap(_day(last), now.date()):
        return
    _save({"from": last, "to": now.isoformat(timespec="seconds"), "slack": system.stored(slack.FILE).get("at"), "rows": [x for x in d.get("rows", []) if _when(x["at"]) >= _when(last)]})
    slack.due["at"] = max(slack.due["at"], now.timestamp() - config.setting("slack_minutes") * 60 + 60)  # it takes minutes, so everything else is on the page first


def current():
    """The absence that still counts, or {}."""
    d = _load()
    if not d.get("from") or not d.get("to"):
        return {}
    day, free, n = _day(d["to"]), routine.off(), 0
    while day < _now().date() and n < DAYS:
        day += ONE
        n += routine.workday(day, free)
    return d if n < DAYS else {}


def during(at, d=None):
    """Was this moment, in seconds, in the absence that still counts?"""
    d = current() if d is None else d
    return bool(d) and min(_when(d["from"]), d.get("slack") or at) <= at < _when(d["to"])  # the last check of a day comes hours after Slack was read, which is only done at work


def days():
    """How long ago the absence that still counts began. GitHub is asked that far back."""
    return (_now().date() - _day(d["from"])).days + 1 if (d := current()) else 0


def _came(c, d):
    """Did this come up in these days? Only a Slack link says when it was written. Everything else was found in the first checks after them."""
    m = re.search(r"\.slack\.com/archives/\w+/p(\d{10})", c.get("url") or "")
    return during(int(m[1]), d) if m else _when(d["from"]) <= _when(c.get("since")) < _when(d["to"]) + FIRST


def holds(c):
    """Must this news stay? tidy.py asks. On a day off everything does."""
    d = current()
    return _now().date() in routine.off() or bool(d) and (not d.get("seen") or _came(c, d))


def collect(gh, came):
    """Write down what happened to the work of the user. `came`: {source: its new rows}."""
    for name, new in came.items():
        if name != "slack":  # its requests and news are items of their own
            _note(name, new)
    if config.setting("github_on") and not gh.error and gh.data.get("me"):
        _github(gh)


def _note(name, new):
    """What a source of the user, such as a tracker, says about their work: on days off, and in its first check after them."""
    import watch
    d, off = _load(), not routine.workday(_now().date(), routine.off())
    rows = [{**{k: x.get(k) or "" for k in ("kind", "ref", "title", "url", "from")}, "at": _now().isoformat(timespec="seconds")} for x in new if x["kind"] in ("note", "issue") and x["ref"] != x["url"]]  # an entry of a feed is about nobody's work
    if rows and (off or d.get("to") and watch.last_read(name) < _when(d["to"])):
        had = {(x["ref"], x["title"]) for x in d.get("rows", [])}  # after a crash the same news comes twice
        _save({**d, "rows": [*d.get("rows", []), *(x for x in rows if (x["ref"], x["title"]) not in had)][-ROWS:]})


def _github(gh):
    """What others did to the PRs and issues of the user, asked once. An error is shown like any other, and it is asked again."""
    import board
    d = current()
    if not d or "github" in d:
        return
    since = datetime.datetime.fromtimestamp(_when(d["from"]), datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    past = lambda events: f'number title url repository{{nameWithOwner}} timelineItems(since:"{since}",last:50,itemTypes:[{",".join(events)}]){{nodes{{__typename {" ".join(events.values())}}}}}'
    fields = f"... on PullRequest{{{past(PR)}}} ... on Issue{{{past(ISSUE)}}}"
    lists = {k: (50, f"{who}:@me archived:false sort:updated-desc updated:>={since[:10]}", fields) for k, who in (("open", "author"), ("assigned", "assignee"))}
    found, _ = gh.pages(gh.ask(board.question(lists=lists)), lists)
    out = {}
    for n in [n for rows in found.values() for n in rows]:
        if did := _did(n["timelineItems"]["nodes"], gh.data["me"], _when(d["to"])):
            out[n["url"]] = {"ref": f"{n['repository']['nameWithOwner']}#{n['number']}", "title": f"{n['repository']['nameWithOwner'].split('/')[-1]} #{n['number']} {n['title']}", "url": n["url"], "did": did}
    _save({**_load(), "github": list(out.values())})


def _did(events, me, end):
    """What others did there, in one entry for each kind: [{what, to, by, n}], the most important first."""
    out = {}
    for e in [e for e in events if e and _when(e.get("createdAt")) < end]:
        by, kind = e.get("actor") or {}, e["__typename"]
        what = {"MergedEvent": "Merged", "ClosedEvent": "Closed", "ReopenedEvent": "Opened again", "ProjectV2ItemStatusChangedEvent": "Moved to", "IssueComment": "Commented", "AssignedEvent": "Assigned to you",
                "PullRequestReview": {"APPROVED": "Approved", "CHANGES_REQUESTED": "Changes requested", "COMMENTED": "Commented"}.get(e.get("state"))}.get(kind)
        if not what or by.get("login") == me or what == "Commented" and by.get("__typename") != "User" or kind == "AssignedEvent" and (e.get("assignee") or {}).get("login") != me:
            continue
        x = out.setdefault(what, {"what": what, "by": [], "n": 0})
        x["n"] += 1
        x["by"] += [by["login"]] if by.get("__typename") == "User" and by["login"] not in x["by"] else []
        if what == "Moved to":  # only where it is now
            x.update(to=e.get("status") or "", by=[by["login"]] if by.get("__typename") == "User" else [])
    if "Merged" in out:
        out.pop("Closed", None)
    if {"Merged", "Closed"} & set(out):
        out.pop("Moved to", None)
    return sorted(out.values(), key=lambda x: DID.index(x["what"]))


def _work(d, items):
    """One line for each PR, issue or ticket of the user that others changed, the most important first."""
    import same
    out = list(d.get("github") or [])
    known = {x["ref"] for x in out}
    talk = {}
    for x in d.get("rows", []):
        talk.setdefault(x["ref"], []).append(x)
    ended = [c for c in items if c.get("stage") == "done" and c.get("closed_by") == "flncli" and c.get("from") != "Routine" and not c.get("fyi") and not c.get("note") and not c.get("dropped") and not same.mains(c)
             and _when(d["from"]) <= _when(c.get("updated")) < _when(d["to"]) + FIRST]
    for c in ended:
        out.append({"title": c.get("title", ""), "url": c.get("url", ""), "did": [{"what": c.get("action", ""), "by": [], "n": 1}]})
    for ref, rows in talk.items():
        if ref not in known and not any(ref in (c["key"], same.ticket(c)) for c in ended):
            x = next((x for x in rows if x["kind"] == "issue"), rows[-1])
            title = x["title"] if x["title"].startswith(ref) else f"{ref} {x['title']}"
            out.append({"title": title, "url": x["url"], "did": [{"what": "Assigned to you" if x["kind"] == "issue" else "Commented", "by": [], "n": len(rows)}]})
    rank = lambda x: DID.index(x["did"][0]["what"]) if x["did"][0]["what"] in DID else DID.index("Closed")
    return sorted(out, key=rank)


def _news(d, items):
    """What was said in these days by subject, which is the channel or the source: [{about, rows}], what matters most first. Next to the news also what was asked of everybody or of a group.
    A channel with only requests comes last. Before that, the channels in which the user writes come first, and then those with the most that matters."""
    import slack
    writes = tuple(f"/{x.split(':')[0]}/" for x in system.stored(slack.FILE).get("threads") or [])
    rows, told = [], {c["key"] for c in items if c.get("fyi")}
    for c in items:
        who, _, where = (c.get("by") or "").rpartition(" · ")
        about = where if where.startswith("#") else c.get("from") or ""
        row = {"title": c.get("title", ""), "url": c.get("url", ""), "by": who or (where if about != where else "")}
        if c.get("group") == "fyi" and not c.get("day") and c.get("turn") != "claude" and _came(c, d):
            rows.append((RANK.index(c["what"]) if c.get("what") in RANK else len(RANK) + 1, -_when(c.get("since")), about, {**row, "key": c["key"]}))
        elif d.get("seen") or c.get("from") != "Slack" or not (c.get("group") in ("candidate", "lead") or c.get("closed_by") == "flncli"):
            continue
        elif c["key"].endswith("-all"):  # the quiet line of a channel
            for x in [x for x in c.get("refs") or [] if during(float(x.get("ts") or 0), d) and not x.get("over") and f"slack-{x['thread'].replace(':', '-').replace('.', '')}-news" not in told]:
                text, _, by = x["name"].rpartition(" · ")
                rows.append((len(RANK), -float(x["ts"]), c.get("by") or about, {"title": text or by, "url": x["url"], "by": by if text else ""}))
        elif c.get("low") and _came(c, d) and f"{c['key']}-news" not in told:  # a group of the user was asked, also when its PR is over by now
            rows.append((len(RANK), -_when(c.get("since")), about, row))
    out, weight = {}, {}
    for rank, _, about, row in sorted(rows, key=lambda x: x[:3]):
        out.setdefault(about, []).append(row)
        weight[about] = weight.get(about, 0) + (len(RANK) + 2 - rank if "key" in row else 0)
    return sorted(({"about": k, "rows": v} for k, v in out.items()), key=lambda g: (not weight[g["about"]], not any(x in g["rows"][0]["url"] for x in writes), -weight[g["about"]]))


def view(items, asked=()):
    """What the page shows, or None. `items` are those of the page, in their order."""
    import slack
    d = current()
    if not d:
        return None
    at = system.stored(slack.FILE).get("at") if config.setting("slack_on") else None
    reading = datetime.datetime.fromtimestamp(at).astimezone().isoformat(timespec="minutes") if isinstance(at, (int, float)) and at < _when(d["to"]) else ""
    news = _news(d, items)
    work = [] if d.get("seen") and not d.get("owed") else _work(d, items) if not d.get("seen") else _work({**d, "rows": []}, []) if "github" in d else []
    if d.get("seen") and not news and not work:
        return None
    new = [] if d.get("seen") else [*(c["key"] for c in items if c.get("group") == "you" and c.get("from") != "Routine" and _came(c, d)),
                                    *(f"ask:{p['ref']}" for p in asked if not p.get("later") and during(_when(p.get("asked_at") or p.get("since")), d))]
    return {"from": str(_day(d["from"]) + ONE), "to": str(_day(d["to"]) - ONE), "reading": reading, "new": new, "work": work, "news": news}


def seen(keys):
    """The user has read the summary with this news."""
    import board
    d = current()
    for key in [k for k in keys if board.KEY_RE.match(k) and (c := board.load(config.STATE / f"{k}.json")).get("fyi") and c.get("stage") != "done"]:
        board.finish(key, "Seen")
    if d:
        _save({**d, "seen": _now().isoformat(timespec="seconds"), "owed": "github" not in d})  # what GitHub says later is shown once more


def lines(v, most=12):
    """The same for the assistant, short."""
    if not v:
        return []
    did = lambda x: ", ".join(" ".join(filter(None, [e["what"], e.get("to"), f"({e['n']})" if e["n"] > 1 else "", "by " + ", ".join(e["by"]) if e["by"] else ""])) for e in x["did"])
    rows = [*(f"{x['title']}: {did(x)}" for x in v["work"]), *(f"News in {g['about']}: {x['title']} {x['url']}" for g in v["news"] for x in g["rows"])]
    return [f"The user was away from {v['from']} to {v['to']}. What came in is on the page, under \"While you were away\"" + (f". Slack is still being read, up to {v['reading'][:16].replace('T', ' ')}" if v["reading"] else ""),
            *(" ".join(x.split())[:200] for x in rows[:most]), *([f"and {len(rows) - most} more on the page"] if len(rows) > most else [])]
