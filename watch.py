"""The one-minute check. No model is used: it reports only what differs from last time.

- The first look records a baseline and reports nothing
- RULES picks the model size for each kind of news, so no model has to decide
- Approvals, review requests and merges only show on the page. They don't wake the agent

A row is {"kind", "from", "ref", "title", "url", "sig"}; it is news when its sig changes.
Kinds: issue (work for you), ask (a person asks you something), choice (offered, wakes nobody), fyi (worth knowing, nothing to do), note (an update),
review, ci, conflict, or any word of your own. Only issue, ask, choice and fyi put an item on the page by themselves.

fyi is for "News": it wakes nobody, starts nothing and costs no model. A newer row with the same `ref` updates it, and brings it back when its title is
another one. It goes away by itself after some days, or with `day` ("2030-01-31") when that day is over.
"""
import functools
import json
import shutil

import config
import loader
import repair
import slack
import system

FILE = config.STATE / "hunt" / "watch.json"
ROWS = config.STATE / "hunt" / "rows.json"  # what each source has now, for `flncli board news`
RULES = {"review": "normal", "ci": "normal", "conflict": "normal", "issue": "normal", "note": "small", "ask": "small",
         **config.CFG.get("models", {})}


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
        out[f"issue:{i['ref']}"] = {**i, "kind": "issue", "from": "GitHub", "sig": "assigned"}
    return out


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


def tries(new, prs):
    """Count failed fixes for each PR. After three, stop waking the agent: the user must look at the cause."""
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
    if now != count:
        system.save(FILE, json.dumps({**state, "_tries": now}, ensure_ascii=False))
    return out, {k.split(" ")[1] for k, n in now.items() if n > 3}


def changes(source, now):
    """What is new or changed since last time. `remember` saves it, only after the news is safely on the page."""
    old = _state().get(source)
    return [] if old is None else [{**{k: v for k, v in x.items() if k != "sig"}, "size": RULES.get(x["kind"], "small")}
                                   for k, x in now.items() if old.get(k) != x["sig"]]


def remember(source, now):
    """Things that vanish are remembered too, so they aren't news when they return."""
    state = _state()
    old = state.get(source)
    gone = {k: v for k, v in (old or {}).items() if k not in now}
    merged = {**dict(list(gone.items())[-1000:]), **{k: x["sig"] for k, x in now.items()}}
    if merged != old:
        state[source] = merged
        system.save(FILE, json.dumps(state, ensure_ascii=False))
