"""The one-minute check. No model is used: it reports only what differs from last time.

- The first look records a baseline and reports nothing
- RULES picks the model size for each kind of news, so no model has to decide
- Approvals, review requests and merges only show on the page. They don't wake the agent

A row is {"kind", "from", "ref", "title", "url", "sig"}; it is news when its sig changes.
Kinds: issue (work for you), ask (a person asks you something), choice (offered, wakes nobody), fyi (worth knowing, nothing to do), note (an update),
review, ci, conflict, or any word of your own. Only issue, ask, choice and fyi put an item on the page by themselves.

fyi is for "News": it wakes nobody, starts nothing and costs no model. A newer row with the same `ref` updates it, and brings it back when its title is
another one. It goes away by itself after some days, or with `day` ("2030-01-31") when that day is over.

`at` (when it happened, ISO time) is optional. A new row with an `at` from long before the last check was missed, not made just now: it is put on the page
without waking anybody. So an old issue that moves into a cut list does not look like new work.
"""
import datetime
import functools
import json
import re
import shutil
import time

import away
import config
import loader
import repair
import slack
import system

FILE = config.STATE / "hunt" / "watch.json"
ROWS = config.STATE / "hunt" / "rows.json"  # what each source has now, for `flncli board news`
RULES = {"review": "normal", "ci": "normal", "conflict": "normal", "issue": "normal", "note": "small", "ask": "small",
         **config.CFG.get("models", {})}


STATES = ("issue", "ci", "conflict")  # rows that say how something is now. The others say that something happened, and that stays true
AWAY, READS = 1800, 3  # seconds and complete reads without such a row, before it is really gone
LAG = 7200  # seconds a search may be behind
SPAN = 14  # days. An older mention or comment is no news, unless the user was away for longer
TALK = ("mention", "said", "again")  # the rows that end with an answer of the user


def when(text):
    """An ISO time as a number of seconds, or 0."""
    try:
        return datetime.datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0


def words(n):
    """Everything people wrote on a PR or issue, the oldest first: [(when, who, link, text)]. Bots do not count."""
    lines = [x for t in (n.get("reviewThreads") or {}).get("nodes") or [] for x in t["comments"]["nodes"]]
    got = [*(n.get("comments") or {}).get("nodes", []), *(n.get("reviews") or {}).get("nodes", []), *lines, *([{**n, "url": n["url"]}] if "body" in n else [])]
    return sorted((x["createdAt"], x["author"]["login"], x.get("url") or n["url"], x.get("body") or "") for x in got if x.get("author") and x["author"]["__typename"] == "User")


def names(text, me):
    """Does this text name the user? What it only quotes does not count."""
    text = re.sub(r"^[ \t]*>.*$", "", re.sub(r"```.*?```", "", text, flags=re.S), flags=re.M)
    return bool(re.search(rf"(?<![\w/.-])@{re.escape(me)}(?![\w/-])", text, re.I))


def waiting(n, me):
    """What waits for the user's answer there: the newest text that names them, else the newest of somebody else, written after the last word of the user."""
    said = words(n)
    mine = max((x[0] for x in said if x[1].lower() == me.lower()), default="")
    new = [x for x in said if x[0] > mine and x[1].lower() != me.lower()]
    named = [x for x in new if names(x[3], me)]
    if not new:
        return None
    at, by, url, text = (named or new)[-1]
    return {"at": at, "by": by, "url": url, "text": " ".join(re.sub(r"<!--.*?-->|!?\[([^\]]*)\]\([^)]*\)", r"\1", text, flags=re.S).split())[:120], "named": bool(named), "other": not named and bool(re.search(r"(?<![\w/.-])@\w", text))}


def github(data):
    out = {}
    for p in data["open"]:
        base = {"from": "GitHub", "ref": p["ref"], "title": p["title"], "url": p["url"]}
        if p["ci"] in ("FAILURE", "ERROR"):
            out[f"ci:{p['ref']}"] = {**base, "kind": "ci", "sig": p["head"]}
        if p["conflict"]:
            out[f"conflict:{p['ref']}"] = {**base, "kind": "conflict", "sig": p["head"]}
        if p["said"]:
            out[f"review:{p['ref']}"] = {**base, "kind": "review", "sig": p["said"], "by": p["said_by"]}
    for i in data["issues"]:
        out[f"issue:{i['ref']}"] = {**{k: v for k, v in i.items() if k != "ask"}, "kind": "issue", "from": "GitHub", "sig": "assigned"}
        if (a := i.get("ask")) and _lately(a["at"]):  # a comment that names only others is an update, everything else is said to the user
            out[f"said:{i['ref']}"] = _asked(i, a, "note" if a["other"] else "ask")
    assigned = {i["ref"] for i in data["issues"]}
    for i in data.get("mentioned", []):
        a = i.get("ask")
        if i["ref"] in assigned:
            continue
        if a and a["named"] and _lately(a["at"]):
            out[f"mention:{i['ref']}"] = _asked(i, a, "ask")
        elif i.get("unclear"):  # GitHub says that the user is named there, but not in what was read: told once, and not as sure
            out[f"mention:{i['ref']}"] = {**_asked(i, {"at": i["at"], "by": "", "url": i["url"], "text": "names you", "named": False}, "ask"), "sig": "there"}
    for i in data.get("reviewed", []):
        if i["since"]:
            out[f"again:{i['ref']}"] = {"from": "GitHub", "kind": "ask", "ref": i["ref"], "title": f"{_short(i)} · answered or changed after your review"[:240], "url": i["url"], "by": i["by"], "at": i["since"], "sig": i["round"]}
    looked = {k: x["ref"] for k, x in {**{f"mention:{i['ref']}": i for i in data.get("mentioned", [])}, **{f"said:{i['ref']}": i for i in data["issues"]}, **{f"again:{i['ref']}": i for i in data.get("reviewed", [])}}.items()}
    for k, url in _told().items():  # told before, and since then the user answered
        if k in looked and k not in out:
            out[k] = {"ref": looked[k], "url": url, "settled": "You answered"}
    return out


def span():
    return max(SPAN, away.days())


def _lately(at):
    return time.time() - when(at) < span() * 86400


def _short(i):
    return f"{i['ref'].split('/')[-1]} {i['title']}"


def _asked(i, a, kind):
    return {"from": "GitHub", "kind": kind, "ref": i["ref"], "title": f"{_short(i)} · {a['text'] or 'wrote to you'}"[:240], "url": a["url"], "by": a["by"], "at": a["at"], "sig": a["at"], **({"named": True} if a["named"] else {})}


def _told():
    """{id: link} of the talk that the last round had."""
    try:
        rows = json.loads(ROWS.read_text())["rows"].get("github") or {}
        return {k: x["url"] for k, x in rows.items() if k.split(":")[0] in TALK}
    except (OSError, ValueError, KeyError):
        return {}


def over(data):
    """The ids of all rows about what GitHub says is closed. They are forgotten at once, so the same issue is news again when it is opened again."""
    ended = {x["ref"] for x in data["closed"]} | {k for k, s in (data.get("after") or {}).items() if s in ("CLOSED", "MERGED")}
    return [f"{kind}:{ref}" for ref in ended for kind in (*STATES, "review", *TALK)]


slack_rows = slack.rows  # for your own source: [(link, title), ...]


def _by_id(read):
    """A module gives a list of rows with an `id`, or the same {id: row} as your own source."""
    @functools.wraps(read)
    def rows():
        got = read()
        if not isinstance(got, list):
            return got
        ids = [x.get("id") if isinstance(x, dict) else None for x in got]
        return {str(i or f"{n + 1} without id"): x if i else None for n, (i, x) in enumerate(zip(ids, got))}  # None is reported by `usable`
    return rows


def from_modules(force=False):
    return {k: _by_id(f) for k, f in loader.sources(force).items()}


def sources():
    found = {**from_modules(), **config.sources()}  # your own source wins over a module with its name
    if "slack" not in found and shutil.which("claude") and loader.has("slack"):
        found["slack"] = slack.read
    return found


def _state():
    """What was seen last time. Only a missing file is a first look: after a damaged one everything new would pass for old, without a word."""
    try:
        state = json.loads(FILE.read_text())
    except FileNotFoundError:
        return {}
    except ValueError:
        state = None
    return state if isinstance(state, dict) else repair.own(FILE)


def known(source):
    return source in _state()


FIELDS = ("kind", "from", "ref", "title", "url", "sig")


def usable(rows):
    """The good rows, and what is wrong with the others. One bad row must not hide the rest."""
    good, bad = {}, []
    for k, x in rows.items():
        wrong = [f for f in FIELDS if not isinstance(x, dict) or not isinstance(x.get(f), str)]
        if wrong or not x["ref"]:
            bad.append(f"row {k}: {', '.join(wrong) or 'ref'} missing or not text")
        else:
            good[k] = x
    return good, bad


def tries(new, prs, save=True):
    """Count failed fixes for each PR. After three, stop waking the agent: the user must look at the cause.
    (what to tell, the PRs that are stuck, the counts). `save`: False when the news is not told yet. Then `counted` keeps them afterwards."""
    state = _state()
    count = state.get("_tries", {})
    good = {f"ci {p['ref']}" for p in prs if p["ci"] == "SUCCESS"} | {f"conflict {p['ref']}" for p in prs if p.get("mergeable", "MERGEABLE") == "MERGEABLE" and not p["conflict"]}
    refs = {p["ref"] for p in prs}  # right after a push GitHub knows nothing yet, and that is not a success
    now = {k: n for k, n in count.items() if k.split(" ")[1] in refs and k not in good}
    out = []
    for x in new:
        if x["kind"] in ("ci", "conflict"):
            k = f"{x['kind']} {x['ref']}"
            now[k] = x["try"] = now.get(k, 0) + 1
            if x["try"] > 3:
                continue
        out.append(x)
    if save:
        counted(now)
    return out, {k.split(" ")[1] for k, n in now.items() if n > 3}, now


def counted(now):
    state = _state()
    if now != state.get("_tries", {}):
        system.save(FILE, json.dumps({**state, "_tries": now}, ensure_ascii=False))


def last_read(source):
    """When this source was last read well, in seconds, or 0."""
    try:
        d = json.loads(ROWS.read_text())
        return when((d.get("read") or {}).get(source) or d.get("at"))
    except (OSError, ValueError, AttributeError):
        return 0


def changes(source, now):
    """What is new or changed since last time. `remember` saves it, only after the news is safely on the page.
    `new` marks a row that was not there before, `late` one that is older than the last check and was not seen then."""
    state = _state()
    old, ended = state.get(source), (state.get("_ended") or {}).get(source) or []
    if old is None:
        return []
    out, read = [], last_read(source)
    for k, x in now.items():
        if old.get(k) != x["sig"]:
            late = k not in old and k not in ended and x.get("at") and read and when(x["at"]) < read - LAG
            out.append({**{f: v for f, v in x.items() if f != "sig"}, "size": RULES.get(x["kind"], "small"), **({"new": True} if k not in old else {}), **({"late": "It is older than the last check, and was not seen then"} if late else {})})
    return out


def remember(source, now, over=(), whole=True):
    """Save what is known. When may a row that is gone be news again?

    - Its source says that it is closed or settled (`over`): forgotten at once
    - It says how something is now (STATES), and READS complete reads over AWAY seconds did not have it: forgotten. The ticket was given to somebody else, or the check passed
    - Everything else stays known: it was missing for a short time, the read was not complete (`whole`), or it is a message, which does not happen twice"""
    state = _state()
    old, over = state.get(source), set(over) - set(now)
    was = (state.get("_open") or {}).get(source)
    if was is None:  # written by 1.0.1, which did not keep the kind of a row. The usual ids say it
        was = {k: [0, 0] for k in old or {} if k.split(":")[0] in STATES}
    open_ = {k: [0, 0] for k, x in now.items() if x.get("kind") in STATES}
    for k, (since, n) in was.items():
        if k in now or k in over:
            continue
        since, n = (since or int(time.time()), n + 1) if whole else (since, n)
        if since and n >= READS and time.time() - since >= AWAY:
            over.add(k)
        else:
            open_[k] = [since, n]
    gone = {k: v for k, v in (old or {}).items() if k not in now and k not in over}
    merged = {**dict(list(gone.items())[-1000:]), **{k: x["sig"] for k, x in now.items()}}
    ended = (state.get("_ended") or {}).get(source) or []  # known once and over since then. Its time is old when it is opened again, and it is not late
    now_ended = [k for k in dict.fromkeys([*ended, *(k for k in old or {} if k in over)]) if k not in now][-300:]
    if merged != old or open_ != (state.get("_open") or {}).get(source) or now_ended != ended:
        state[source] = merged
        state["_ended"] = {**(state.get("_ended") or {}), source: now_ended}
        state["_open"] = {**(state.get("_open") or {}), source: open_}
        system.save(FILE, json.dumps(state, ensure_ascii=False))
