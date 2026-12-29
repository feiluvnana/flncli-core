"""What the usage record says, counted without a model. A fact needs enough data and always has its numbers; nothing is guessed.

`change` marks what flncli could do better: `flncli improve` takes it as a reason to look. The page translates TEXTS (modules/usage/vi.json).
"""
import collections
import datetime

import stats

DAYS, FEW, MOST = 30, 5, 0.8  # days looked at, the least number of cases, and what "nearly always" is
OPENED, DEAD, WAITED, PAIRED, SOON = 4, 10, 14, 10, 120  # opens without an action, clicks on nothing, days before "never used", cases of a pair, and its seconds
TEXTS = {
    "skip": "Skipped: {0} of {1} {2} ({3}). flncli could show fewer of them", "stuck": "Opened 4 times or more with nothing done: {0}. It may not be clear what to do",
    "style": "You changed {0} of {1} texts before they were sent. flncli does not know your style well yet", "own": "You answered {0} of {1} questions in your own words. The offered answers do not fit",
    "again": "Pressed again within 2 seconds: \"{0}\", {1} of {2} times. It may be slow or not show that it worked", "error": "An error was shown {0} times after \"{1}\"",
    "dead": "Clicked {0} times on {1}, which does nothing", "search": "{0} of {1} searches found nothing", "unsent": "Started and not sent: {0} texts, sent: {1} ({2})",
    "setting": "You changed the setting {0} {1} times", "pair": "After \"{0}\" you nearly always use \"{1}\" ({2} of {3} times). It could be one step",
    "unused": "{0} parts were never used in {1} days", "opened": "You open an item {0} after it became your turn (the middle of {1} times)", "answered": "You answer a proposal {0} after it became your turn (the middle of {1} times)",
    "hours": "You use flncli most from {0} to {1} o'clock ({2}% of {3} uses)", "longest": "You look at \"{0}\" the longest: {1}", "narrow": "{0} of {1} times the window was narrow"}
KINDS = {"routine": "routines", "own": "own tasks", "channel": "channel lines", "team": "team requests", "message": "messages", "pr": "pull requests", "review": "reviews", "issue": "issues", "other": "items"}
PASSIVE = {"link", "k", "mod", "split", "ex", "c", "ccancel", "fill", "pastmore", "period", "metric", "reveal"}  # what moves around the page and decides nothing
TOGGLES = {"k", "mod", "split", "ex", "c", "fill", "fold:menu"}  # two clicks in a row are normal here, and what follows says nothing


def _time(seconds):
    return f"{max(1, round(seconds / 60))} min" if seconds < 5400 else f"{round(seconds / 3600)} h" if seconds < 172800 else f"{round(seconds / 86400)} days"


def _middle(numbers):
    return sorted(numbers)[len(numbers) // 2]


def insights():
    """[{"id", "text", "change"}], first what could be better. `id` stays the same while the numbers grow."""
    today = datetime.date.today()
    all_ = sorted((x for x in stats._lines(stats.USED) if isinstance(x, dict) and isinstance(x.get("at"), str)), key=lambda x: x["at"][:19])  # the page sends a little later than the click
    rows, out = [x for x in all_ if x["at"][:10] > (today - datetime.timedelta(days=DAYS)).isoformat()], []
    n, count = lambda x: x.get("n", 1), lambda xs: sum(x.get("n", 1) for x in xs)
    of = lambda *what: [x for x in rows if x.get("what") in what]
    by = lambda xs, *keys: {k: [x for x in xs if tuple(x.get(i) for i in keys) == k] for k in dict.fromkeys(tuple(x.get(i) for i in keys) for x in xs)}
    uses = collections.Counter()
    for x in rows:
        uses[x.get("what")] += n(x)

    def say(kind, *args, about="", change=True):
        out.append({"id": f"{kind}:{about}" if about else kind, "text": TEXTS[kind].format(*args), "change": change})

    # offers: the last decision about each item counts, so a skip that was taken back is none
    did, last = of("did"), {}
    for i, x in enumerate(x for x in did if x.get("on") == "item"):
        last[x.get("key") or i] = x
    for (src, kind), xs in by([x for x in last.values() if x.get("how") != "back"], "src", "kind").items():
        if count(xs) >= FEW and (skipped := count(x for x in xs if x["how"] == "skipped")) >= MOST * count(xs):
            say("skip", skipped, count(xs), KINDS.get(kind, "items"), src or "?", about=f"{src} {kind}")

    opens, seen = collections.Counter(), {}
    for x in rows:
        key, what = x.get("key"), str(x.get("what"))
        if what == "view:item" and key and x.get("group") == "you":
            opens[key] += seen.get(x.get("visit")) != key  # back from another tab of the same item is not opened again
        elif key and (what in ("did", "text") or what in stats.USES and what not in PASSIVE and not what.startswith(("view:", "fold:"))):
            opens.pop(key, None)
        elif key and x.get("group") in ("done", "skipped"):
            opens.pop(key, None)
        if what.startswith("view:"):
            seen[x.get("visit")] = key
    if stuck := [k for k, times in opens.most_common(5) if times >= OPENED]:
        say("stuck", ", ".join(stuck))

    texts, asked = [x for x in did if x.get("on") in ("send", "draft")], [x for x in did if x.get("on") == "question"]
    for kind, xs, how in (("style", texts, "changed"), ("own", asked, "own words")):
        if count(xs) >= FEW and (part := count(x for x in xs if x["how"] == how)) >= MOST * count(xs):
            say(kind, part, count(xs))

    for (on,), xs in by(of("again"), "on").items():
        if on not in TOGGLES and count(xs) >= FEW and count(xs) >= 0.2 * uses[on]:
            say("again", stats.USES.get(on, on), count(xs), uses[on], about=on)
    for (on,), xs in by(of("error"), "on").items():
        if on in stats.USES and count(xs) >= 3:
            say("error", count(xs), stats.USES[on], about=on)
    for (on,), xs in by(of("dead"), "on").items():
        if count(xs) >= DEAD:
            say("dead", count(xs), stats.DEAD.get(on, on), about=on)
    if (found := of("search")) and count(found) >= FEW and (none := count(x for x in found if not x.get("found"))) >= 0.5 * count(found):
        say("search", none, count(found))

    # a text that was left counts only when nothing was sent from the same place later
    spot = lambda x: (x.get("on"), x.get("key") if x.get("on") not in ("chat", "memory", "learned", "add") else None)
    sent = {spot(x): x["at"] for x in of("text")}
    left = {(*spot(x), "" if spot(x)[1] else x["at"]): x for x in of("unsent") if sent.get(spot(x), "") < x["at"]}
    for (on,), xs in by(list(left.values()), "on").items():
        if count(xs) >= FEW and count(xs) >= (went := count(x for x in of("text") if x.get("on") == on)):
            say("unsent", count(xs), went, stats.PLACES.get(on, on), about=on)
    for (name,), xs in by([x for x in did if x.get("on") == "setting" and x.get("name")], "name").items():
        if count(xs) >= 3:
            say("setting", name, count(xs), about=name)

    pairs, total, before = collections.Counter(), collections.Counter(), {}
    for x in rows:
        what, visit = x.get("what"), x.get("visit")
        if not visit or what not in stats.USES or what in TOGGLES:
            continue
        at = datetime.datetime.fromisoformat(x["at"])
        if (was := before.get(visit)) and (at - was[1]).total_seconds() <= SOON and was[0] != what and (what.startswith("fold:") or not what.startswith("view:") and not was[0].startswith("view:")):
            pairs[was[0], what] += 1
        total[what] += 1
        before[visit] = (what, at)
    for (a, b), times in pairs.most_common(3):
        if times >= PAIRED and times >= MOST * total[a]:
            say("pair", stats.USES[a], stats.USES[b], times, total[a], about=f"{a} {b}")

    # good to know, no reason to change anything
    ages = (today - datetime.date.fromisoformat(all_[0]["at"][:10])).days if all_ else 0
    if ages >= WAITED and (never := set(stats.USES) - {x.get("what") for x in all_}):
        say("unused", len(never), ages, change=False)
    first = {}
    for x in rows:
        if x.get("what") == "view:item" and x.get("key") and "wait" in x:
            turn = datetime.datetime.fromisoformat(x["at"]).timestamp() - x["wait"]
            first.setdefault((x["key"], round(turn / 10)), x["wait"])
    for kind, waits in (("opened", list(first.values())), ("answered", [x["wait"] for x in did if x.get("on") in ("send", "draft", "code", "question") and "wait" in x])):
        if len(waits) >= FEW:
            say(kind, _time(_middle(waits)), len(waits), change=False)
    timed = [x for x in rows if x.get("what") in stats.USES and len(x["at"]) > 12]
    hours = collections.Counter(int(x["at"][11:13]) for x in timed)
    top = max(range(24), key=lambda h: sum(hours[(h + i) % 24] for i in range(3)))
    if len(timed) >= 50 and len({x["at"][:10] for x in timed}) >= 5 and (part := sum(hours[(top + i) % 24] for i in range(3)) / len(timed)) >= 0.4:
        say("hours", top, (top + 3) % 24, round(100 * part), len(timed), change=False)
    looked = collections.Counter()
    for x in of("look"):
        looked[x.get("on")] += x.get("sec", 0)
    if looked and (best := looked.most_common(1)[0])[1] >= 600:
        say("longest", stats.USES.get(best[0], best[0]), _time(best[1]), change=False)
    if (visits := of("visit")) and count(visits) >= FEW and (thin := count(x for x in visits if x.get("wide") == "narrow")) >= MOST * count(visits):
        say("narrow", thin, count(visits), change=False)
    return out
