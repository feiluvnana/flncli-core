"""Did anything get lost? No model is used.

- `leave` keeps what was not shown and why, in state/hunt/left_out.json: time, link and a short code, never a text
- Once a day (`daily`), and with `flncli missed`, everything that is really open for the user is compared with the page. The one-minute check
  trusts its own memory, so what it missed once stays missed. This asks again, without that memory

What is on no list becomes a row of the normal way, with `late`: work of the user or somebody who names them is shown, everything else is judged first.
"""
import datetime
import json

import config
import loader
import stats
import system

KEPT = 200  # the newest entries of the log
OFFERS = 20  # finds that name nobody, in one run. The rest comes on the next days
TRIES = 3  # runs a day while something cannot be read
LATE = "Found by the daily check"
# Everything open that has to do with the user, whatever flncli knows about it
TRUTH = {"involved": (25, "is:open involves:@me archived:false sort:updated-desc updated:>={since}", "... on Issue{{{0} comments(last:20){{nodes{{{1}}}}}}} ... on PullRequest{{{0} comments(last:20){{nodes{{{1}}}}} reviews(last:20){{nodes{{{1}}}}}}}".format(
    "number title url createdAt author{__typename login} body assignees(first:10){nodes{login}} repository{nameWithOwner}", "createdAt author{__typename login} url body"))}


def _file(name):
    return config.STATE / "hunt" / f"{name}.json"


def _load(name, empty):
    try:
        got = json.loads(_file(name).read_text(encoding="utf-8"))
        return got if isinstance(got, type(empty)) else empty
    except (OSError, ValueError):
        return empty


def left():
    """The log, the newest first: [{at, url, why}]."""
    return [x for x in _load("left_out", []) if isinstance(x, dict)]


def leave(entries):
    """Write down what is not shown: [(link, code of the reason)]. The page has the words of the codes."""
    new = [{"at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "url": url, "why": why} for url, why in dict.fromkeys(entries) if url]
    if new:
        _file("left_out").parent.mkdir(parents=True, exist_ok=True)
        with system.lock(_file("left_out").with_suffix(".lock")):
            again = {(x["url"], x["why"]) for x in new}
            old = [x for x in left() if (x.get("url"), x.get("why")) not in again]
            system.save(_file("left_out"), json.dumps([*reversed(new), *old][:KEPT], ensure_ascii=False))


def _known():
    """Everything that names the work on the page and in the archive, also what an item only mentions: the user can see it there."""
    import same
    out = set()
    for f in [*config.STATE.glob("*.json"), *(config.STATE / "archive").glob("*.json"), *(config.STATE / "archive" / "items").glob("*.json")]:
        try:
            c = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(c, dict) and c.get("key") and c.get("kind") not in ("news", "chat"):
            urls = [r.get(k) for r in [*(c.get("refs") or []), *(c.get("signals") or [])] if isinstance(r, dict) for k in ("url", "pr", "thread")]
            out |= {c["key"], *same.names(c), *same.prs(c), *urls, *map(same.ref_of, urls)}
    return out - {None, ""}


def _names(x):
    import same
    return {x.get("key"), x.get("ref"), x.get("url"), x.get("thread"), *same.names(x)} - {None, ""}


def _github(gh, me):
    """What GitHub says is open and has to do with the user, as rows. The kind "" is for what waits for nobody: the user wrote the last word."""
    import board
    import watch
    lists, cut = gh.pages(gh.ask(board.question(lists=TRUTH)), TRUTH)
    out = {}
    for n in lists["involved"]:
        ref, a = f"{n['repository']['nameWithOwner']}#{n['number']}", watch.waiting(n, me)
        x = {"from": "GitHub", "ref": ref, "title": f"{ref.split('/')[-1]} {n['title']}"[:240], "url": a["url"] if a and a["named"] else n["url"], "by": a["by"] if a else "", "at": a["at"] if a else n["createdAt"], "sig": "open"}
        mine = me in [p["login"] for p in n["assignees"]["nodes"]]
        out[ref] = {**x, "kind": "issue" if mine else "ask" if a and a["named"] else "choice" if a else "", **({"named": True} if a and a["named"] else {})}
    return out, cut


def _sources(gh):
    """[(name, function)] of everything that can say what is open: GitHub, `missed` of the modules, and MISSED in the user's sources.py."""
    out = [("github", None)] if config.setting("github_on") else []
    out += [(n, lambda n=n: loader.call(n, "missed")) for n, m in loader.modules().items() if "missed" in m["hooks"] and loader.on(n)]
    try:
        out += list((getattr(config._project(), "MISSED", None) or {}).items())
    except Exception:  # the one-minute check reports a broken script
        pass
    return out


def run(gh):
    """Compare once. Returns {"at", "day", "rows": {source: [checked, known, waits for nobody, found]}, "unread": [text], "found": n}."""
    import board
    import watch
    known = _known() | {x["ref"] for k in ("open", "asked") for x in gh.data.get(k) or []}
    gone, found, table, unread = {}, [], {}, []
    for x in left():
        for name in _names({"url": x.get("url")}):
            gone[name] = max(gone.get(name, 0), watch.when(x.get("at")))
    now_ = {}  # what each source has now. Its own memory may say "told", although it is not on the page
    try:
        now_ = json.loads(watch.ROWS.read_text(encoding="utf-8"))["rows"]
    except (OSError, ValueError, KeyError):
        pass
    for name, read in [*_sources(gh), *((k, lambda rows=rows: {i: x for i, x in rows.items() if x.get("kind") in ("issue", "ask")}) for k, rows in now_.items())]:
        try:
            cut = []
            if read is None:
                rows, cut = _github(gh, gh.data["me"])
            else:
                rows, bad = watch.usable(gh.limited(f"missed {name}", watch._by_id(read), 125) or {})
                cut = bad[:1]
        except Exception as e:  # said in the result, and tried again
            unread.append(f"{name}: {type(e).__name__}: {e}"[:200])
            continue
        unread += [f"{name}: {x}"[:200] for x in cut]
        line = table.setdefault(name, [0, 0, 0, 0])
        for x in rows.values():
            if x["kind"] == "fyi" or x.get("settled"):
                continue
            line[0] += 1
            names, key = _names(x), board.key_for(x)
            if names & known or key in known or any(gone.get(n, -1) >= watch.when(x.get("at")) for n in names):
                line[1] += 1
            elif not x["kind"]:
                line[2] += 1
            else:
                line[3] += 1
                known |= names
                found.append({**{k: v for k, v in x.items() if k != "sig"}, "size": "small", "late": LATE})
    sure = [x for x in found if x["kind"] == "issue" or x.get("named")]
    offers = [x for x in found if x not in sure]
    try:
        gh.tell(sure + offers[:OFFERS])
    except Exception as e:  # such as one damaged item. The others are told, and this is said
        unread.append(f"not shown: {e}"[:200])
    old, day = _load("missed", {}), f"{datetime.date.today()}"
    result = {"at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "day": day, "tries": (old.get("tries", 0) if old.get("day") == day else 0) + 1,
              "rows": table, "unread": unread, "found": len(found), "later": len(offers[OFFERS:]), "titles": [f"{x['ref']} | {x['title']}" for x in found][:OFFERS]}
    _file("missed").parent.mkdir(parents=True, exist_ok=True)
    system.save(_file("missed"), json.dumps(result, ensure_ascii=False))
    sums = [sum(x) for x in zip(*table.values())] or [0] * 4
    stats.log("missed", checked=sums[0], known=sums[1], quiet=sums[2], found=sums[3], unread=len(unread))
    return result


def daily(gh):
    """Once a day, and again after an hour while something could not be read."""
    import watch
    old = _load("missed", {})
    if old.get("day") == f"{datetime.date.today()}" and (not old.get("unread") or old.get("tries", 0) >= TRIES or datetime.datetime.now().timestamp() - watch.when(old.get("at")) < 3600):
        return
    if config.setting("github_on") and (gh.error or not gh.data.get("me")):  # the next round tries again
        return
    if gh.running:
        gh.running["step"] = "Comparing everything"
    run(gh)


def report(gh):
    """`flncli missed`."""
    if config.setting("github_on"):
        gh.data = gh.read()
    d = run(gh)
    out = [f"{'':<20}{'checked':>9}{'known':>9}{'no reply':>10}{'found now':>11}", *(f"{k[:19]:<20}{a:>9}{b:>9}{c:>10}{f:>11}" for k, (a, b, c, f) in d["rows"].items())]
    out += [f"Not readable: {x}" for x in d["unread"]] or ["Everything could be read"]
    out += [f"Found now: {x}" for x in d["titles"]] + ([f"{d['later']} more come on the next days"] if d["later"] else [])
    out.append("no reply: you wrote the last word there, so nothing waits for you")
    before = ", ".join(f"{x['at'][5:10]} {x['found']} of {x['checked']}" for x in [x for x in stats._lines(stats.LOG) if x.get("kind") == "missed"][-8:-1])
    return "\n".join(out + ([f"Found late before: {before}"] if before else []))


def view():
    """For the page: when it was compared last, how many were found late, and the log."""
    d = _load("missed", {})
    return {"at": d.get("at"), "found": d.get("found", 0), "unread": d.get("unread", []), "left": left()}
