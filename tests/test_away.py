"""Coming back after some days off: nothing worth knowing is lost, and one summary on top of Today says what happened. With a made-up clock and made-up answers."""
import contextlib
import datetime
import json
import re
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import home  # noqa: F401  a made-up setup, before the program is imported
import away
import board
import config
import history
import loader
import slack
import stats
import tidy
import watch
from test_page_modules import ALL, Texts, run

AT = lambda text: datetime.datetime.fromisoformat(text).astimezone()
OFF, LAST, BACK = "2026-12-30..2027-01-04", "2026-12-29T18:00", "2027-01-05T09:02"  # a Tuesday, and the Tuesday after it
LINK = "https://team.slack.com/archives/{}/p{}"


class Case(unittest.TestCase):
    off = [OFF]

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.clock = AT(LAST)
        clock = self
        now = lambda: clock.clock.isoformat(timespec="seconds")

        class Then(datetime.datetime):
            @classmethod
            def now(cls, tz=None):
                return clock.clock.astimezone(tz) if tz else clock.clock.replace(tzinfo=None)
        config.CFG.setdefault("modules", {})
        for target, name, value in ((config, "STATE", self.dir), (board, "SD", self.dir), (board, "LATER", self.dir / "later.json"), (history, "DIR", self.dir / "history"), (slack, "FILE", self.dir / "hunt" / "slack.json"),
                                    (stats, "LOG", self.dir / "log.jsonl"), (watch, "ROWS", self.dir / "hunt" / "rows.json"), (watch, "FILE", self.dir / "hunt" / "watch.json"), (board, "ARCHIVED", {"at": None, "items": []}),
                                    (board, "now", now), (away, "_now", lambda: clock.clock), (tidy, "_now", lambda: clock.clock), (slack.time, "time", lambda: clock.clock.timestamp()),
                                    (config, "CFG", {**config.CFG, "modules": {"hours": {"days_off": self.off}, "slack": {"on": True}, "recap": {"on": False}, "improve": {"on": False}}}),
                                    (slack, "due", {"at": 0.0}), (slack, "note", ""), (loader, "HOURS", None), (loader.shutil, "which", lambda name: f"/bin/{name}")):
            p = mock.patch.object(target, name, value, create=name == "HOURS")
            p.start()
            self.addCleanup(p.stop)
        real = loader.working
        p = mock.patch.object(loader, "working", lambda when=None: real(clock.clock.replace(tzinfo=None)))
        p.start()
        self.addCleanup(p.stop)
        (self.dir / "hunt").mkdir()
        self.said, self.answers, self.checks, self.tracker, self.read = [], {}, 0, {}, []
        self.gh = board.Github()

    def write(self, at, text, channel="C1", who="Ann", thread=None):
        """Somebody writes in Slack."""
        self.said.append((AT(at).timestamp() + len(self.said) / 1000, channel, who, text, thread))

    def pages(self, events, wanted):
        """What Slack gives: the oldest first, at most PAGES pages for each search. Only the search of the channels finds something, and mentions."""
        self.checks += 1
        out = []
        for w in wanted:
            word = (w.get("keywords") or [""])[0].replace("ID", "UME")
            hits = [x for x in sorted(self.said) if int(w["after"]) < x[0] <= self.clock.timestamp() and (word in x[3] if word else w.get("only_my_channels"))]
            size, text = 20 * slack.PAGES, lambda x: (f"### Result 1 of 9\nChannel: #{x[1].lower()} (ID: {x[1]})\nFrom: {x[2]} (ID: {x[2]})\nMessage_ts: {x[0]:.6f}\n"
                                                      f"Permalink: [link]({LINK.format(x[1], f'{x[0]:.6f}'.replace('.', ''))}{f'?thread_ts={x[4]}&cid={x[1]}' if x[4] else ''})\nText:\n> {x[3]}")
            out.append((["\n".join(map(text, hits[n:n + 20])) for n in range(0, min(len(hits), size), 20)] or [""], len(hits) <= size))
        return out, "UME"

    def model(self, agent, prompt, *more):
        """The small model: `news`, `decision` and `ask` in a text say what it finds there."""
        out, self.prompt = [], prompt
        for n, text in re.findall(r"^\[(\d+)\] .*?: (.*)$", prompt, re.M):
            if m := re.match(r"(?:(?:<\S+>|@\S*) )?(news|decision|ask) (.*)", text):
                out.append(json.dumps({"n": int(n), "ask": m[2]} if m[1] == "ask" else {"n": int(n), "news": m[2], "kind": "decision" if m[1] == "decision" else "other"}))
        return "\n".join(out) or "NONE"

    def round(self, at=None, times=1, **more):
        """One look of the check at this time. Then the clock goes on for three minutes."""
        for _ in range(times):
            self.clock = AT(at) if at else self.clock
            at = None
            tracker = lambda: dict(self.tracker)
            with mock.patch.object(watch, "sources", lambda: {"tracker": tracker, "slack": slack.read}), mock.patch.object(slack, "turn", lambda *a: []), mock.patch.object(slack, "pages", self.pages), \
                    mock.patch.object(slack.agents, "text", self.model), mock.patch.object(slack, "seed", lambda *a: []), mock.patch.object(config, "setting", self.settings(more.get("github", False))), \
                    mock.patch.object(self.gh, "read", lambda: more["github"][0]), mock.patch.object(self.gh, "ask", lambda text: more["github"][1]):
                self.gh.look()
                self.assertEqual(self.gh.parts, {})
                snap = board.snapshot(self.gh)
            self.clock += datetime.timedelta(minutes=3)
        self.items = {c["key"]: c for c in snap["items"]}
        return snap["away"]

    def settings(self, github):
        real = config.setting
        return lambda name: bool(github) if name == "github_on" else real(name)

    def news(self, v):
        return [(g["about"], [x["title"] for x in g["rows"]]) for g in v["news"]]

    def open_news(self):
        return [c["title"] for f in self.dir.glob("slack-*.json") if (c := board.load(f)).get("fyi") and c.get("stage") != "done"]


class Leave(Case):
    def test_a_leave_from_the_last_evening_to_seen(self):
        self.tracker = {"note:1": {"kind": "note", "from": "Tracker", "ref": "T-1", "title": "Bo: old", "url": "https://example.com/T-1", "sig": "new"}}
        self.assertIsNone(self.round(LAST))
        self.write("2026-12-29T18:10", "news before the leave")
        self.assertIsNone(self.round("2026-12-29T18:20"))
        self.assertEqual(self.open_news(), ["before the leave"])
        for n in range(9):
            self.write(f"2026-12-30T1{n}:00", f"news fact {n}", "C2")
        self.write("2027-01-02T10:00", "decision the blue cart", "C2", "Bo")
        self.write("2026-12-31T10:00", "<@UME> ask please look at the plan", "C3")
        self.write("2027-01-05T09:03", "news of this morning", "C2")
        self.tracker["note:2"] = {**self.tracker["note:1"], "title": "Bo: is it done?"}
        v = self.round(BACK)  # everything else is on the page before Slack is read
        self.assertEqual((v["from"], v["to"], v["reading"][:16], v["news"], v["new"]), ("2026-12-30", "2027-01-04", AT("2026-12-29T18:20").isoformat()[:16], [], []))
        self.assertEqual([(x["title"], x["did"][0]["what"]) for x in v["work"]], [("T-1 Bo: is it done?", "Commented")])
        v = self.round()
        self.assertEqual((v["reading"], self.items[v["new"][0]]["title"], len(v["new"])), ("", "please look at the plan", 1))
        self.assertEqual(self.news(v), [("#c2", ["the blue cart", *(f"fact {n}" for n in range(9))])])
        self.assertEqual(v["news"][0]["rows"][0]["by"], "Bo")
        self.assertEqual({c["title"] for c in self.items.values() if c["group"] == "fyi"}, {"before the leave", "of this morning"})  # they are in the usual list, and nothing is there twice
        self.assertIn("The user was away from 2026-12-30 to 2027-01-04", away.lines(v)[0])
        again = self.round("2027-01-05T15:00")  # the rest of the day, also after a restart
        self.assertEqual((self.news(again), again["work"]), (self.news(v), v["work"]))
        self.gh = board.Github()
        self.assertEqual(self.news(self.round("2027-01-05T15:30")), self.news(v))
        away.seen([x["key"] for x in v["news"][0]["rows"]] + ["../x", "nobody"])
        self.assertIsNone(self.round("2027-01-05T15:40"))
        self.assertEqual(sorted(self.open_news()), ["of this morning"])  # the usual rules again
        self.assertIsNone(self.round("2027-01-06T09:10"))

    def test_what_was_asked_of_everybody_or_of_a_group_is_in_it_too(self):
        config.CFG["modules"]["slack"] = {"on": True, "groups": ["S1"]}
        self.round(LAST)
        self.write("2026-12-29T18:10", "ask everybody, before the leave", "C4")
        self.round("2026-12-29T18:20")
        self.assertNotIn("The user was away", self.prompt)
        self.write("2026-12-31T10:00", "ask everybody updates the system", "C4", "Bo")
        self.write("2026-12-31T10:05", "<!subteam^S1> ask review for each other", "C4", "Cy")
        self.write("2026-12-31T10:10", "decision the red cart", "C4", "Di")
        self.write("2027-01-05T09:04", "ask everybody, today", "C4")
        self.round(BACK)
        v = self.round()
        self.assertIn("The user was away", self.prompt)
        self.assertEqual([(g["about"], [(x["title"], x["by"], "key" in x) for x in g["rows"]]) for g in v["news"]], [("#c4", [("the red cart", "Di", True), ("review for each other", "Cy", False), ("everybody updates the system", "Bo", False)])])
        away.seen([x["key"] for x in v["news"][0]["rows"] if "key" in x])
        self.assertIsNone(self.round())
        self.assertEqual(self.items["slack-C4-all"]["group"], "candidate")  # it is where it always is

    def test_a_request_to_a_group_stays_in_it_when_its_pr_is_over(self):
        d = {"from": "2026-12-29T18:20:00+09:00", "to": BACK + ":00+09:00"}
        c = {"key": "slack-C4-1", "title": "update the tools", "from": "Slack", "by": "Cy · #c4", "group": "done", "low": True, "since": "2026-12-31T10:00:00+09:00"}
        self.assertEqual(away._news(d, [c]), [])  # the user closed it
        c["closed_by"] = "flncli"
        self.assertEqual([x["title"] for g in away._news(d, [c]) for x in g["rows"]], ["update the tools"])

    def test_what_was_not_worth_doing_is_not_the_users_work(self):
        d = {"from": "2026-12-29T18:20:00+09:00", "to": BACK + ":00+09:00"}
        c = {"key": "T-1", "title": "An alert", "from": "Tracker", "stage": "done", "closed_by": "flncli", "action": "Closed", "updated": "2026-12-31T10:00:00+09:00"}
        self.assertEqual(len(away._work(d, [c])), 1)
        self.assertEqual(away._work(d, [{**c, "dropped": True}]), [])

    def test_the_channels_in_which_the_user_writes_come_first(self):
        self.round(LAST)
        self.write("2026-12-29T18:10", "I am on it", "C5", "UME")
        self.round("2026-12-29T18:20")
        self.write("2026-12-30T10:00", "decision the red cart", "C2")
        self.write("2026-12-30T10:00", "news fact", "C5")
        self.write("2026-12-30T10:05", "ask everybody", "C3")
        self.write("2026-12-30T10:10", "decision the blue cart", "C4")
        self.write("2026-12-30T10:20", "decision the green cart", "C4")
        self.round(BACK)
        self.assertEqual([g["about"] for g in self.round()["news"]], ["#c5", "#c4", "#c2", "#c3"])

    def test_news_that_comes_after_seen_is_shown_alone(self):
        self.round(LAST)
        self.write("2026-12-30T10:00", "news early", "C2")
        for n in range(20 * slack.PAGES):
            self.write((AT("2026-12-30T11:00") + datetime.timedelta(minutes=n)).isoformat(), f"hello {n}")
        self.write("2027-01-04T10:00", "news late", "C2")
        self.write("2027-01-04T10:00", "<@UME> ask look", "C3")
        self.round(BACK)
        v = self.round()
        self.assertEqual((self.news(v), v["reading"][:10], len(v["new"])), ([("#c2", ["early"])], "2026-12-30", 1))
        away.seen([v["news"][0]["rows"][0]["key"]])
        v = self.round()
        self.assertEqual((self.news(v), v["reading"], v["new"], v["work"]), ([("#c2", ["late"])], "", [], []))

    def test_it_goes_by_itself_after_some_workdays(self):
        self.round(LAST)
        for n in range(9):
            self.write("2026-12-31T10:00", f"news fact {n}", f"C{n + 2}")
        self.round(BACK, 2)
        self.assertEqual(sum(len(g["rows"]) for g in self.round("2027-01-07T18:00")["news"]), 9)  # older than NEWS days, and more than MOST
        self.assertIsNone(self.round("2027-01-08T09:10"))
        self.assertEqual(self.open_news(), [])

    def test_the_computer_was_on_all_the_time(self):
        self.round(LAST)
        self.write("2026-12-29T18:10", "news of the evening")
        self.round("2026-12-29T19:00")
        self.tracker = {"issue:T-2": {"kind": "issue", "from": "Tracker", "ref": "T-2", "title": "A new ticket", "url": "https://example.com/T-2", "sig": "a"}}
        for day in ("2026-12-31", "2027-01-02", "2027-01-04"):
            self.write(f"{day}T10:00", f"news of {day}", "C2")
            self.assertIsNone(self.round(f"{day}T12:00"))
        self.assertEqual((self.checks, self.open_news()), (2, ["of the evening"]))  # nobody could see it yet
        self.round("2027-01-05T00:05")
        v = self.round("2027-01-05T09:02")
        self.assertEqual(([x["did"][0]["what"] for x in v["work"]], self.news(v)[0][1][0], v["to"]), (["Assigned to you"], "of 2026-12-31", "2027-01-04"))

    def test_the_evening_before_the_leave_counts(self):
        """Slack is read at work only, the other checks go on until the computer is off."""
        self.round("2026-12-29T17:50")
        self.write("2026-12-29T19:30", "news the key changes on Monday", "C2")
        self.write("2026-12-29T20:20", "news the server moves", "C2")
        with mock.patch.object(loader, "working", lambda when=None: False):
            self.round("2026-12-29T23:50")
            self.round("2026-12-30T07:30")
        self.round(BACK)
        v = self.round()
        self.assertEqual(sorted(x["title"] for g in v["news"] for x in g["rows"]), ["the key changes on Monday", "the server moves"])
        self.assertEqual(v["from"], "2026-12-30")

    def test_what_github_says_after_seen_is_shown_once(self):
        d = {"from": LAST + ":00+09:00", "to": BACK + ":00+09:00"}
        self.clock = AT(BACK)
        away._save(d)
        away.seen([])
        self.assertIsNone(away.view([]))
        away._save({**away._load(), "github": [{"ref": "a/b#1", "title": "b #1", "url": "https://github.com/a/b/pull/1", "did": [{"what": "Changes requested", "by": ["Di"], "n": 1}]}]})
        self.assertEqual([x["title"] for x in away.view([])["work"]], ["b #1"])
        away.seen([])
        self.assertIsNone(away.view([]))

    def test_a_week_with_1500_messages_is_read_the_same_morning(self):
        self.round(LAST)
        for n in range(1500):
            self.write((AT("2026-12-29T19:00") + datetime.timedelta(minutes=5 * n)).isoformat(), f"news fact {n}" if n % 50 == 0 else f"hello {n}", f"C{n % 7}")
        self.round(BACK, 2)
        n = 0
        while (v := self.round())["reading"]:
            n += 1
            self.assertTrue(slack.due["more"])
        self.assertFalse(slack.due["more"])
        self.assertLess(self.clock, AT("2027-01-05T10:00"))
        self.assertEqual(sum(len(g["rows"]) for g in v["news"]), 30)

    def test_what_others_did_to_the_users_own_work(self):
        event = lambda kind, who, at="2027-01-02T10:00:00Z", bot=False, **more: {"__typename": kind, "createdAt": at, "actor": {"login": who, "__typename": "Bot" if bot else "User"}, **more}
        node = lambda n, *events: {"number": n, "title": f"Work {n}", "url": f"https://github.com/team/shop/pull/{n}", "repository": {"nameWithOwner": "team/shop"}, "timelineItems": {"nodes": list(events)}}
        rows = [node(1, event("IssueComment", "bo"), event("IssueComment", "bo"), event("IssueComment", "helper", bot=True), event("PullRequestReview", "cy", state="APPROVED")),
                node(2, event("MergedEvent", "me"), event("ClosedEvent", "me")), node(3, event("ClosedEvent", "bo"), event("MergedEvent", "bo")),
                node(4, event("IssueComment", "bo", AT("2027-01-05T12:00").isoformat())),
                node(5, event("ProjectV2ItemStatusChangedEvent", "bo", status="Ready"), event("ProjectV2ItemStatusChangedEvent", "mover", bot=True, status="Done"), event("AssignedEvent", "bo", assignee={"login": "me"}), event("AssignedEvent", "bo", assignee={"login": "cy"}))]
        lists = lambda n: {"totalCount": len(n), "nodes": n, "pageInfo": {"hasNextPage": False, "endCursor": None}}
        github = ({**{k: [] for k in ("open", "merged", "merged_on", "asked", "issues", "closed")}, "me": "me"}, {"viewer": {"login": "me"}, "open": lists(rows[:4]), "assigned": lists(rows[3:])})
        self.round(LAST, github=github)
        self.assertNotIn("github", away._load())
        with mock.patch.object(away, "_github", side_effect=RuntimeError("no network")), contextlib.suppress(AssertionError):
            self.round(BACK, github=github)
        v = self.round(github=github)  # what could not be asked is asked again
        self.assertEqual([(x["title"], [(d["what"], d.get("to"), d["by"], d["n"]) for d in x["did"]]) for x in v["work"]],
                         [("shop #3 Work 3", [("Merged", None, ["bo"], 1)]), ("shop #1 Work 1", [("Approved", None, ["cy"], 1), ("Commented", None, ["bo"], 2)]),
                          ("shop #5 Work 5", [("Assigned to you", None, ["bo"], 1), ("Moved to", "Done", [], 2)])])


class WithoutDaysOff(Case):
    off = []

    def test_a_leave_that_no_setting_knows(self):
        self.round(LAST)
        for n in range(9):
            self.write("2026-12-30T10:00", f"news fact {n}", f"C{n + 2}")
        self.round(BACK)
        v = self.round()
        self.assertEqual((v["from"], v["to"], len(v["news"])), ("2026-12-30", "2027-01-04", 9))

    def test_a_normal_weekend_is_nothing_special(self):
        self.round("2027-01-08T18:00")  # a Friday
        for n in range(9):
            self.write("2027-01-09T10:00", f"news fact {n}", f"C{n + 2}")
        self.assertIsNone(self.round("2027-01-11T09:02"))
        self.assertEqual((away._load(), len(self.open_news()), slack.due["more"]), ({}, 6, False))

    def test_which_gaps_are_an_absence(self):
        day = datetime.date.fromisoformat
        gap = lambda a, b, off=(): mock.patch.dict(config.CFG["modules"]["hours"], days_off=list(off)).__enter__() and away.gap(day(a), day(b))
        for a, b, off, is_one in (("2027-01-08", "2027-01-11", (), False), ("2027-01-08", "2027-01-12", (), True), ("2027-01-05", "2027-01-06", (), False), ("2027-01-05", "2027-01-08", (), False), ("2027-01-05", "2027-01-09", (), True),
                                  ("2027-01-05", "2027-01-07", ("2027-01-06",), True), ("2027-01-08", "2027-01-11", ("2027-01-09",), False), ("2027-01-08", "2027-01-12", ("2027-01-11",), True), ("2027-01-06", "2027-01-05", (), False)):
            self.assertEqual(bool(gap(a, b, off)), is_one, (a, b, off))

    def test_a_state_from_before_this_version(self):
        (self.dir / "hunt" / "rows.json").write_text(json.dumps({"at": AT(LAST).isoformat(), "rows": {}}))
        self.assertEqual(self.round(BACK)["from"], "2026-12-30")
        (self.dir / "hunt" / "away.json").write_text("{")
        self.assertIsNone(self.round())

    def test_a_long_leave_asks_github_further_back(self):
        self.round("2026-12-08T18:00")
        self.assertEqual(watch.span(), watch.SPAN)
        self.round(BACK)
        self.assertEqual(watch.span(), 29)


@unittest.skipUnless(shutil.which("node"), "needs node")
class Page(unittest.TestCase):
    ITEM = {"key": "W-1", "title": "Fix <b>", "stage": "action", "turn": "you", "action": "Do it", "group": "you", "tally": {}}
    ROW = lambda self, n: {"key": f"n-{n}", "title": f"Fact {n} <b>", "url": f"https://example.com/{n}", "by": "Ann <i>"}

    def away(self, **more):
        return {"from": "2026-12-30", "to": "2027-01-04", "reading": "", "new": ["W-1"], "work": [{"title": "shop #1 <b>", "url": "https://example.com/pr", "did": [{"what": "Approved", "by": ["bo"], "n": 1}, {"what": "Commented", "by": ["cy", "<u>"], "n": 3}, {"what": "Moved to", "to": "<s>", "by": [], "n": 1}]}],
                "news": [{"about": "#general <b>", "rows": [self.ROW(n) for n in range(6)]}, {"about": "#c2", "rows": [self.ROW(9)]}], **more}

    def test_the_summary_is_the_first_thing_of_today(self):
        page = run("return todayPage()", ALL, items=[self.ITEM], away=self.away())
        box = page[page.index('class="box news away"'):page.index('class="next')]
        places = [box.index(x) for x in ("30/12" if "30/12" in box else "12/30", "Needs you now", 'data-k="W-1"', "Your own work", "shop #1", "Worth knowing", "#general", "Fact 0", "3 more", "Fact 5", "#c2", "Fact 9")]
        self.assertEqual(places, sorted(places))
        self.assertEqual(re.findall(r'data-away="([^"]*)"', box), ["n-0 n-1 n-2 n-3 n-4 n-5 n-9"])
        many = run("return awayBox()", ALL, items=[], away=self.away(news=[{"about": f"#c{n}", "rows": [self.ROW(n)]} for n in range(9)]))
        self.assertLess(many.index("#c5"), many.index("3 other channels"))
        self.assertLess(many.index("3 other channels"), many.index("#c6"))
        self.assertEqual([x for x in ("<b>", "<i>", "<u>", "<s>") if x in box], [])
        self.assertIn("<span>3 comments</span> <span data-raw>(cy, &lt;u&gt;)</span>", box)
        self.assertNotIn("Still reading", box)

    def test_it_says_how_far_it_is_and_is_gone_without_an_absence(self):
        box = run("return awayBox()", ALL, items=[], away=self.away(reading="2027-01-02T14:00+09:00", new=[], work=[], news=[]))
        self.assertIn("Still reading Slack, up to", box)
        self.assertNotIn("Nothing new", box)
        self.assertIn("Nothing new waits for you.", run("return awayBox()", ALL, items=[], away=self.away(new=[])))
        self.assertEqual([run("return awayBox()", ALL), run("return awayBox()", ALL, away=None)], ["", ""])

    def test_every_text_is_in_vietnamese(self):
        words = board.phrases()
        for box in (run("return awayBox()", ALL, items=[self.ITEM], away=self.away(reading="2027-01-02T14:00+09:00")), run("return awayBox()", ALL, items=[], away=self.away(new=[]))):
            self.assertEqual([t for t in Texts(box).texts if re.search("[a-z]", t) and board.say(t.strip(), words) == t.strip() and t not in ("Slack",)], [])


if __name__ == "__main__":
    unittest.main()
