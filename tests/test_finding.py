"""No work gets lost on its way from a source to the page: what is forgotten, what is late, what was cut, and what the daily comparison finds."""
import contextlib
import datetime
import json
import re
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import home  # noqa: F401  a made-up setup, before the program is imported
import board
import config
import history
import missed
import ready
import slack
import stats
import system
import watch
from test_page_modules import ALL, run

UTC = lambda days=0.0: (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
USER = lambda login, kind="User": {"__typename": kind, "login": login}
URL = "https://github.com/team/shop/issues/5"
ISSUE = {"kind": "issue", "from": "GitHub", "ref": "team/shop#5", "title": "Cart", "url": URL, "sig": "assigned"}


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        for target, name, value in ((config, "STATE", self.dir), (board, "SD", self.dir), (board, "LATER", self.dir / "later.json"), (history, "DIR", self.dir / "history"), (slack, "FILE", self.dir / "slack.json"),
                                    (slack, "ANSWERS", self.dir / "answers.jsonl"), (stats, "LOG", self.dir / "log.jsonl"), (watch, "FILE", self.dir / "hunt" / "watch.json"), (watch, "ROWS", self.dir / "hunt" / "rows.json"),
                                    (config, "CFG", {**config.CFG, "modules": {}}), (board, "ARCHIVED", {"at": None, "items": []})):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        (self.dir / "hunt").mkdir()
        self.gh = board.Github()

    def put(self, key, folder="", **fields):
        (self.dir / folder).mkdir(exist_ok=True)
        c = {"key": key, "title": key, "stage": "action", "turn": "you", "since": board.now(), "updated": board.now(), **fields}
        (self.dir / folder / f"{key}.json").write_text(json.dumps(c))
        return c

    def item(self, key):
        return board.load(self.dir / f"{key}.json")

    def items(self):
        return {c["key"]: c for c in map(board.load, self.dir.glob("*.json")) if c and c.get("kind") != "news"}

    def events(self):
        return [x["ref"] for e in board.load(self.dir / "news.json").get("inbox", []) for x in e.get("items", [])]

    def reasons(self):
        return [x["why"] for x in missed.left()]


class Forgotten(Case):
    """When a row that was gone is news again."""
    def look(self, rows, **more):
        new = watch.changes("s", rows)
        watch.remember("s", rows, **more)
        return [x["ref"] for x in new]

    def test_opened_again_is_not_late(self):
        old = {"a": {**ISSUE, "at": UTC(20)}}
        self.look({"a": {**ISSUE, "at": UTC()}})
        self.look({}, over=["a"])
        watch.ROWS.write_text(json.dumps({"at": board.now(), "rows": {}}))
        new = watch.changes("s", old)
        self.assertEqual([(x.get("new"), x.get("late")) for x in new], [(True, None)])
        watch.remember("s", old)
        self.assertEqual(json.loads(watch.FILE.read_text())["_ended"], {"s": []})
        self.assertTrue(watch.changes("s", {**old, "b": {**ISSUE, "at": UTC(20)}})[0]["late"])  # one that nobody ever saw

    def test_the_count_of_failed_fixes_waits_for_the_news(self):
        pr, row = {"ref": "me/a#1", "ci": "FAILURE", "conflict": False}, {"kind": "ci", "ref": "me/a#1"}
        for _ in range(5):
            out, stuck, count = watch.tries([dict(row)], [pr], save=False)
        self.assertEqual((len(out), stuck), (1, set()))
        watch.counted(count)
        self.assertEqual(json.loads(watch.FILE.read_text())["_tries"], {"ci me/a#1": 1})

    def test_closed_is_forgotten_at_once_and_a_short_gap_is_not(self):
        self.look({"a": ISSUE})
        self.look({})
        self.assertEqual(self.look({"a": ISSUE}), [])  # one round without it
        self.look({}, over=["a"])
        self.assertEqual(self.look({"a": ISSUE}), ["team/shop#5"])

    def test_work_that_was_really_gone_is_news_and_a_message_is_not(self):
        note = {**ISSUE, "kind": "note", "ref": "n"}
        rows, clock = {"a": ISSUE, "n": note}, [time.time()]
        with mock.patch.object(watch.time, "time", lambda: clock[0]):
            self.look(rows)
            for _ in range(3):
                clock[0] += watch.AWAY
                self.look({}, whole=False)  # nothing is known from a cut list
            self.assertEqual(self.look(rows), [])
            for _ in range(5):
                self.look({})
            self.assertEqual(self.look(rows), [])  # often, but not for long
            self.look({})
            clock[0] += watch.AWAY
            self.look({})
            self.assertEqual(self.look(rows), [])  # long, but read only twice
            for _ in range(3):
                clock[0] += watch.AWAY
                self.look({})
            self.assertEqual(self.look(rows), ["team/shop#5"])

    def test_what_an_older_version_remembers_is_forgotten_too(self):
        watch.FILE.write_text(json.dumps({"s": {"issue:T-1": "assigned", "other": "1"}}))
        with mock.patch.object(watch, "AWAY", 0):
            for _ in range(3):
                self.look({})
        self.assertEqual(set(json.loads(watch.FILE.read_text())["s"]), {"other"})

    def test_a_settled_row_of_a_source_comes_back(self):
        read, look = {}, lambda rows: self.gh.changed("s", lambda: rows, read)
        look({"a": ISSUE})
        for rows in ({"a": ISSUE}, {"a": {**ISSUE, "settled": "Closed"}}):
            look(rows)
            watch.remember("s", read["s"], *self.gh.gone["s"])
        self.assertEqual(self.item("shop-5")["stage"], "done")
        self.gh.tell(look({"a": ISSUE}))
        self.assertEqual((self.item("shop-5")["stage"], self.item("shop-5")["why"], self.events()), ("code", "It was closed, and is open again", ["team/shop#5"]))

    def test_a_ticket_that_is_open_again_brings_its_archived_item_back(self):
        self.put("shop-5", "archive", stage="done", skipped=True, url=URL, now="Found the cause")
        self.gh.tell([{**ISSUE, "new": True, "size": "normal"}])
        self.assertEqual((self.item("shop-5")["stage"], self.item("shop-5")["now"], self.item("shop-5").get("skipped")), ("code", "Found the cause", None))
        self.assertFalse((self.dir / "archive" / "shop-5.json").exists())

    def test_an_old_issue_that_moves_into_the_window_is_not_new_work(self):
        watch.remember("s", {"b": {**ISSUE, "ref": "team/shop#1"}})
        watch.ROWS.write_text(json.dumps({"at": board.now(), "rows": {}, "read": {"s": board.now()}}))
        new = watch.changes("s", {"a": {**ISSUE, "at": UTC(20)}, "c": {**ISSUE, "ref": "team/shop#6", "url": URL + "1", "at": UTC()}})
        self.assertEqual([bool(x.get("late")) for x in new], [True, False])
        self.gh.tell(new)
        self.assertEqual((self.item("shop-5")["stage"], self.item("shop-5")["mine"], self.item("shop-6")["stage"], self.events()), ("candidate", True, "code", ["team/shop#6"]))


class Lists(Case):
    """The one question to GitHub."""
    def node(self, n, **more):
        return {"number": n, "title": f"T{n}", "url": f"https://github.com/team/shop/issues/{n}", "createdAt": UTC(30), "state": "OPEN", "repository": {"nameWithOwner": "team/shop"}, "comments": {"nodes": []}, **more}

    def page(self, nodes, total=None, after=""):
        return {"totalCount": total or len(nodes), "nodes": nodes, "pageInfo": {"hasNextPage": bool(after), "endCursor": after}}

    def read(self, answers, **lists):
        """`lists`: the first page of some lists. `answers`: what each further question gives."""
        empty = {k: {"list": self.page([])} if k in ("open", "merged") else self.page([]) for k in board.SEARCHES}
        asked = []

        def ask(text):
            asked.append(text)
            return {"viewer": {"login": "me"}, **empty, **lists} if len(asked) == 1 else answers.pop(0)
        self.gh.env = {"PATH": ""}  # known already, so `gh` is not asked
        with mock.patch.object(self.gh, "ask", ask):
            return self.gh.read(), asked

    def test_the_next_pages_are_read_and_a_cut_list_is_said(self):
        first = self.page([self.node(n) for n in range(50)], 60, "c1")
        d, asked = self.read([{"assigned": self.page([self.node(n) for n in range(49, 60)], 60)}], assigned=first)
        self.assertEqual((len(d["issues"]), d["cut"], len(asked)), (60, [], 2))
        self.assertIn('after:"c1"', asked[1])
        self.assertNotIn("asked:", asked[1])  # only the list that has more
        d, asked = self.read([{"assigned": self.page([self.node(n * 10)], 999, "c")} for n in range(9, 99)], assigned={**first, "totalCount": 999})
        self.assertEqual((d["cut"], len(asked)), (["54 of 999 assigned issues read"], board.PAGES))
        d, asked = self.read([], assigned=None)  # GitHub could not answer that part
        self.assertEqual((d["cut"], len(asked)), (["Not read: assigned issues"], 1))
        self.gh.data, self.gh.at = d, board.now()
        with mock.patch.object(config, "setting", lambda k, real=config.setting: k == "github_on" or real(k)):
            self.assertEqual(board.snapshot(self.gh)["checks"]["github"]["note"], "Not read: assigned issues")

    def test_everything_is_one_question(self):
        text = board.question()
        self.assertEqual(text.count("viewer{login}"), 1)
        for part in ("mentions:@me", "reviewed-by:@me", "issueCount", "totalCount"):
            self.assertIn(part, text)

    def test_mentions_comments_and_answers_to_reviews(self):
        say = lambda who, days, body="", kind="User", **more: {"createdAt": UTC(days), "url": f"{URL}#c{days}", "body": body, "author": USER(who, kind), **more}
        talk = lambda *x: {"comments": {"nodes": list(x)}}
        pr = lambda n, last, *said, pushed=9, state="COMMENTED": {**self.node(n), "author": {"login": "ann"}, "viewerLatestReview": {"createdAt": UTC(last), "state": state}, "reviews": {"nodes": []}, **talk(*said), "commits": {"nodes": [{"commit": {"committedDate": UTC(pushed)}}]}}
        d, _ = self.read([], assigned=self.page([self.node(1, **talk(say("me", 3), say("ann", 2, "Is the sum right?"))), self.node(2, **talk(say("ann", 3, "x"), say("me", 2))), self.node(3, **talk(say("robot", 1, "@me hi", "Bot"))),
                                                 self.node(4, **talk(say("ann", 1, "@bob please look"))), self.node(9, **talk(say("ann", 1, "x")), state="CLOSED")]),
                         mentioned=self.page([self.node(11, author=USER("ann"), body="x", **talk(say("ann", 2, "@Me can you help?"), say("bob", 1, "me too"))), self.node(12, author=USER("ann"), body="", **talk(say("ann", 2, "@me?"), say("me", 1))),
                                              self.node(13, author=USER("ann"), body="nothing here"), self.node(14, author=USER("ann"), body="@me old", createdAt=UTC(40)), self.node(15, author=USER("ann"), body="> @me quoted\nmail@me.example @me-too")]),
                         reviewed=self.page([pr(21, 2, say("ann", 1)), pr(22, 2, pushed=1), pr(23, 2, say("ann", 3)), pr(24, 2, say("ann", 1), state="APPROVED"), pr(25, 2, say("robot", 1, kind="Bot"))]))
        rows = watch.github(d)
        self.assertEqual({k: (x["kind"], x.get("named", False)) for k, x in rows.items() if not k.startswith("issue:")},
                         {"said:team/shop#1": ("ask", False), "said:team/shop#4": ("note", False), "mention:team/shop#11": ("ask", True), "mention:team/shop#13": ("ask", False), "mention:team/shop#15": ("ask", False), "again:team/shop#21": ("ask", False), "again:team/shop#22": ("ask", False)})
        self.assertNotIn("issue:team/shop#9", rows)  # closed, but the search is behind
        self.assertEqual(rows["mention:team/shop#11"]["title"], "shop#11 T11 · @Me can you help?")
        self.assertEqual(watch.usable(rows)[1], [])
        # the user answered since, and the item closes
        watch.ROWS.write_text(json.dumps({"at": board.now(), "rows": {"github": {"mention:team/shop#12": {"url": "https://github.com/team/shop/issues/12"}}}}))
        self.assertEqual(watch.github(d)["mention:team/shop#12"]["settled"], "You answered")

    def test_an_approval_with_a_remark_is_something_to_read(self):
        node = {**self.node(1), "isDraft": False, "mergeable": "MERGEABLE", "mergeStateStatus": "CLEAN", "reviewDecision": "APPROVED", "updatedAt": UTC(), "reviews": {"nodes": []}, "reviewThreads": {"nodes": []}, "commits": {"nodes": []}}
        yes = lambda body, who="ann": board.Github.pr({**node, "yes": {"nodes": [{"createdAt": UTC(1), "body": body, "author": USER(who)}]}}, "team/shop#1", "me")
        words = json.loads((home.CORE / "lang" / "vi.json").read_text(encoding="utf-8"))
        for body in ("", "LGTM!", "Looks good to me, thanks :tada:"):
            self.assertEqual((yes(body)["action"], yes(body)["said"]), ("Approved. Merge it", ""))
        p = yes("LGTM, but please rename the table first")
        self.assertEqual((p["action"], p["said_by"]), ("Approved, with a remark. Read it, then merge", "ann"))
        self.assertIn(p["action"], words)
        self.assertIn(p["why"], words)
        self.assertIn("review:team/shop#1", watch.github({"open": [p], "issues": []}))


class Told(Case):
    """From a row to the page."""
    def ask(self, **more):
        return {"kind": "ask", "from": "Slack", "ref": "slack-C1-1700000000000100", "title": "Asks", "url": f"https://team.slack.com/archives/C1/p{int(time.time()) + 60}000100", "thread": "C1:1700000000.000100", "again": True, "size": "small", **more}

    def test_a_new_request_of_the_group_reopens_finished_work_and_an_old_one_does_not(self):
        x = self.ask(team=True)
        self.put(x["ref"], stage="done", turn="done", url=x["url"], thread=x["thread"], **{"from": "Slack"})
        self.gh.tell([{**x, "url": "https://team.slack.com/archives/C1/p1700000000000200"}])
        self.assertEqual((self.item(x["ref"])["stage"], self.reasons()), ("done", ["done"]))
        self.gh.tell([x])
        c = self.item(x["ref"])
        self.assertEqual((c["stage"], c["low"], c["why"]), ("candidate", True, board.TEAM))  # to be seen, but not the user's turn

    def test_an_answer_ends_the_waiting(self):
        x = self.ask(named=True)
        self.put(x["ref"], turn="others", waits_for="Ann", named=True, url=x["url"], thread=x["thread"], **{"from": "Slack"})
        self.gh.tell([x])
        self.assertEqual((self.item(x["ref"])["turn"], self.item(x["ref"])["action"]), ("you", "Asks"))

    def test_a_find_that_is_not_offered_hides_neither_a_review_nor_an_assigned_issue(self):
        url = "https://github.com/team/shop/pull/7"
        self.put("lead", stage="candidate", url=url)
        asked = [{"ref": "team/shop#7", "title": "R", "url": url, "asked_at": UTC(1)}]
        self.assertEqual(len(board.reviews(asked, list(self.items().values()))), 1)
        self.gh.tell([{**ISSUE, "ref": "team/shop#7", "url": url, "new": True, "size": "normal"}])
        self.assertTrue(self.item("lead")["mine"])

    def test_a_skipped_review_comes_back_when_it_is_asked_again(self):
        url = "https://github.com/team/shop/pull/7"
        self.put("shop-7", stage="done", skipped=True, url=url, updated=UTC(2))
        shown = lambda days: len(board.reviews([{"ref": "team/shop#7", "title": "R", "url": url, "asked_at": UTC(days)}], list(self.items().values())))
        self.assertEqual((shown(3), shown(1)), (0, 1))
        self.put("other", url=url)  # it is on the page already
        self.assertEqual(shown(1), 0)

    def test_a_mention_on_a_skipped_pr_comes_back(self):
        url = "https://github.com/team/shop/pull/7"
        self.put("shop-7", stage="done", skipped=True, url=url)
        x = {"kind": "ask", "from": "GitHub", "ref": "team/shop#7", "title": "Asks", "url": url + "#c1", "at": UTC(), "size": "small"}
        self.gh.tell([dict(x)])
        self.assertEqual((len(self.items()), self.reasons()), (1, ["skipped"]))
        self.gh.tell([{**x, "named": True}])
        self.assertEqual([c["stage"] for c in self.items().values() if not c.get("skipped")], ["action"])

    def test_the_first_look_shows_every_issue_and_request(self):
        rows = {str(n): {**ISSUE, "ref": f"team/shop#{n}", "url": f"https://github.com/team/shop/issues/{n}"} for n in range(40)}
        offers = {f"o{n}": {**ISSUE, "kind": "choice", "ref": f"f{n}", "url": f"https://files.example/{n}"} for n in range(40)}
        named = {"ask": {**self.ask(named=True), "sig": "1"}, "team": {**self.ask(team=True, ref="slack-C2-1", thread="C2:1"), "url": "https://team.slack.com/archives/C2/p1700000000000100", "sig": "1"}}
        self.gh.changed("s", lambda: {**offers, **rows, **named}, {})
        got = self.items().values()
        self.assertEqual((sum(bool(c.get("mine")) for c in got), sum(c["key"].startswith("f") for c in got)), (40, 30))
        self.assertEqual((self.item("slack-C1-1700000000000100")["stage"], self.item("slack-C2-1")["stage"]), ("action", "candidate"))
        self.assertEqual((self.reasons(), self.events()), (["first_look"] * 10, []))


class Feed(Case):
    def test_a_page_that_is_no_feed_is_an_error_and_not_an_empty_feed(self):
        read = lambda text: mock.patch.object(ready.urllib.request, "urlopen", lambda *a, **k: contextlib.closing(mock.Mock(read=lambda n: text, close=lambda: None)))
        with read(b"<html>Please log in</html>"), self.assertRaises(ValueError):
            ready._rss("a", "https://feed.example/1", "note")()
        with read(b"<rss><channel></channel></rss>"):
            self.assertEqual(ready._rss("b", "https://feed.example/2", "note")(), {})


class FromSlack(Case):
    def check(self, texts, answers, raw=None, **settings):
        """One check. `texts`: [(channel, thread, ts, from, text)], `answers`: [{"n": …}], what the model says."""
        def found(c, thread, ts, who, text):
            url = f"https://team.slack.com/archives/{c}/p{ts.replace('.', '')}" + (f"?thread_ts={thread}&cid={c}" if thread != ts else "")
            return f"### Result 1 of 9\nChannel: #{c.lower()} (ID: {c})\nFrom: {who}{' [BOT]' if who == 'UB' else ''} (ID: {who})\nMessage_ts: {ts}\nPermalink: [link]({url})\nText:\n> {text}"
        self.asked, self.turned = [], []
        config.CFG["modules"] = {"slack": {"on": True, "groups": ["S1", "S2"], **settings}}
        model = lambda tool, prompt, *a: self.asked.append(prompt) or (raw or "\n".join(json.dumps(x) for x in answers))
        turn = lambda prompt, *a: self.turned.append(prompt) or []
        with mock.patch.object(slack, "turn", turn), mock.patch.object(slack.agents, "text", model), mock.patch.object(slack, "facts", lambda urls: {u: self.known[u] for u in urls if u in self.known}), \
                mock.patch.object(slack, "pages", lambda events, wanted: ([(["\n".join(found(*x) for x in texts)], True)], "UME")):
            return slack.check()

    def setUp(self):
        super().setUp()
        self.known, self.t = {}, int(time.time()) - 5000

    def at(self, n):
        return f"{self.t + n}.000100"

    def row(self, n):
        return f"slack:C1:{self.at(n).replace('.', '')}"

    def test_both_forms_of_a_group_are_searched(self):
        words = [x["keywords"][0] for x in slack.searches(9e5, ["S1"]) if x.get("keywords")]
        self.assertEqual(words, ["<@ID>", "<@S1>", "<!subteam^S1>"])
        self.assertTrue(all(x["include_bots"] for x in slack.searches(9e5, ["S1"])[2:]))

    def test_the_first_check_looks_back_further_for_what_names_the_user(self):
        def first(old):
            if old:
                system.save(slack.FILE, json.dumps(old))
            self.check([], [])
            return [int(json.loads(x)["after"]) for x in re.findall(r"^\{.*\}$", self.turned[-1], re.M)]
        ago = lambda at: round((time.time() - at) / 86400)
        self.assertEqual([ago(x) for x in first(None)], [4, 14, 14, 14, 14, 14, 14])
        self.assertEqual({ago(x) for x in first({"at": time.time() - 86400, "me": "UME", "seeded": "yes"})}, {1})  # a setup that runs goes on where it was

    def test_a_person_and_a_group_is_optional_work_until_the_pr_is_done(self):
        url, x = "https://github.com/team/shop/pull/3", [("C1", self.at(1), self.at(1), "U2", "<@U7> <!subteam^S1> review https://github.com/team/shop/pull/3"), ("C1", self.at(2), self.at(2), "U2", "<@U7> <@S2> look")]
        said = [{"n": 0, "ask": "wants a review", "review": True}, {"n": 1, "ask": "wants a look"}]
        rows = self.check(x, said, groups_in_copy=["S2"])
        self.assertEqual((rows[self.row(1)]["team"], rows[self.row(1)]["why"], [r["thread"] for r in rows["slack:C1:all"]["refs"]]), (True, "Your group was asked, together with a person", [f"C1:{self.at(2)}"]))
        self.gh.tell([{**rows[self.row(1)], "size": "small"}])
        self.assertEqual((self.item(rows[self.row(1)]["ref"])["stage"], self.item(rows[self.row(1)]["ref"])["low"]), ("candidate", True))
        old = json.loads(slack.FILE.read_text())
        old["rows"][self.row(1)]["since"] -= 9 * 86400  # it waits longer than other requests are kept
        system.save(slack.FILE, json.dumps(old))
        self.assertIn(self.row(1), self.check([], []))
        self.known[url] = {"approved": UTC()}
        self.assertEqual(self.check([], [])[self.row(1)]["settled"], "Already approved")

    def test_the_newest_pr_above_the_message_is_meant(self):
        pr = lambda n: f"https://github.com/team/shop/pull/{n}"
        self.known = {pr(1): {"over": "Already merged", "over_at": UTC()}, pr(2): {"title": "Second"}}
        top = self.at(1)
        self.check([("C1", top, top, "U2", f"first {pr(1)}"), ("C1", top, self.at(2), "U2", f"next {pr(2)}")], [])
        rows = self.check([("C1", top, self.at(3), "U3", "<@S1> please review this one"), ("C1", top, self.at(4), "U2", f"later {pr(9)}")], [{"n": 0, "ask": "wants a review", "review": True}])
        self.assertEqual([r["url"] for r in rows[self.row(1)]["refs"]], [pr(2)])

    def test_a_request_is_never_dropped_in_silence(self):
        pr = "https://github.com/team/shop/pull/1"
        ask = lambda: self.check([("C1", self.at(1), self.at(1), "U2", f"<@UME> review {pr}"), ("C1", self.at(2), self.at(2), "U2", f"<@S1> review {pr}")], [{"n": n, "ask": "review", "review": True} for n in (0, 1)])
        self.known[pr] = {"over": "Already merged", "over_at": UTC(-1)}
        self.assertEqual([r["name"].split(" · ")[-2] for r in ask()["slack:C1:all"]["refs"]], ["Already merged"] * 2)
        self.assertEqual(self.reasons(), ["over"] * 2)
        slack.FILE.unlink()
        self.known[pr]["over_at"] = UTC(9)  # over long before they asked, so they mean something else
        self.assertIn("another one may be meant", ask()[self.row(1)]["note"])

    def test_what_the_model_leaves_out_keeps_a_trace(self):
        rows = self.check([("C1", self.at(n), self.at(n), "U2", text) for n, text in enumerate(("<@UME> the build is odd", "<@S1> hello", "lunch?", "<@UME> thanks"))] + [("C1", self.at(3), self.at(5), "UME", "welcome")], [])
        self.assertEqual([r["name"] for r in rows["slack:C1:all"]["refs"]], ["@you: <@UME> the build is odd · U2"])
        self.assertEqual(sorted(self.reasons()), ["answered", "no_request", "no_request"])
        self.assertNotIn("build", json.dumps(missed.left()))
        self.check([("C9", self.at(7), self.at(7), "U2", "<@S1> look")], [], named_only=["C9"])
        self.assertEqual(self.reasons()[0], "only_name")
        missed.leave([(f"https://x.example/{n}", "done") for n in range(300)])
        self.assertEqual((len(missed.left()), missed.left()[0]["url"]), (200, "https://x.example/299"))

    def test_one_message_can_be_several_things(self):
        day = f"{datetime.date.today()}"
        x = [("C1", self.at(1), self.at(1), "U2", "<@S1> release tonight, please check. Tom is away")]
        for said in ([{"n": 0, "ask": "check the release"}, {"n": 0, "news": "A release tonight"}, {"n": 0, "away": "Tom", "day": day}], [{"n": 0, "ask": "check the release", "news": "A release tonight", "away": "Tom", "day": day}]):
            slack.FILE.unlink(missing_ok=True)
            self.assertEqual({k: v["kind"] for k, v in self.check(x, said).items()}, {self.row(1): "ask", f"{self.row(1)}:news": "fyi", f"slack:away:{day}": "fyi"})

    def test_a_long_message_to_the_user_is_shown_whole(self):
        text = "x " * 1500 + "THE POINT" + " y" * 300
        self.check([("C1", self.at(1), self.at(1), "U2", f"<@S1> {text}"), ("C1", self.at(2), self.at(2), "U2", text.replace("POINT", "OTHER"))], [])
        self.assertIn("THE POINT", self.asked[0])
        self.assertNotIn("THE OTHER", self.asked[0])

    def test_the_answers_of_the_model_are_kept_with_a_limit(self):
        self.check([("C1", self.at(1), self.at(1), "U2", "hello")], [], raw='{"n": 0, "ask": "odd"}')
        got = json.loads(slack.ANSWERS.read_text().splitlines()[-1])
        self.assertEqual((got["answer"], list(got["links"])), ('{"n": 0, "ask": "odd"}', ["0"]))
        for _ in range(30):
            slack.keep_answer({}, "x" * 19_000)
        self.assertLess(slack.ANSWERS.stat().st_size, slack.ANSWERS_SIZE)
        self.assertTrue(all(json.loads(x) for x in slack.ANSWERS.read_text().splitlines()))

    def test_the_threads_of_the_user_are_learned_once(self):
        link = f"https://team.slack.com/archives/C1/p{self.at(2).replace('.', '')}?thread_ts={self.at(1)}"
        page = {"results": f"### Result 1 of 1\nChannel: #c1 (ID: C1)\nFrom: me (ID: UME)\nMessage_ts: {self.at(2)}\nPermalink: [link]({link})\nText:\n> I do it", "pagination_info": "End of results"}

        def turn(prompt, *a):
            line = next(x for x in prompt.splitlines() if "from:<@UME>" in x)
            return [{"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "a", "name": slack.TOOL, "input": json.loads(line)}]}}, {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "a", "content": json.dumps(page)}]}}]
        with mock.patch.object(slack, "turn", turn):
            self.assertEqual(slack.seed("UME", self.dir), [f"C1:{self.at(1)}"])
        self.check([], [])
        with mock.patch.object(slack, "seed", lambda *a: [f"C1:{self.at(1)}"]):
            rows = self.check([("C1", self.at(1), self.at(3), "U2", "and now?")], [{"n": 0, "ask": "wants to know"}])
        self.assertEqual(rows[self.row(1)]["kind"], "ask")  # their thread, so it is for them
        with mock.patch.object(slack, "seed", side_effect=AssertionError):
            self.check([], [])

    def test_the_state_of_prs_is_one_question(self):
        said = []
        answer = {"data": {"p0": {"pullRequest": {"title": "A", "state": "MERGED", "closedAt": "2030-01-01T00:00:00Z", "latestReviews": {"nodes": []}}}, "p1": None}}
        with mock.patch.object(slack.subprocess, "run", lambda line, **k: said.append(line) or mock.Mock(stdout=json.dumps(answer), returncode=1)):
            got = slack.facts(["https://github.com/team/shop/pull/1", "https://github.com/team/shop/pull/2", 'https://github.com/a"b/shop/pull/2'])
        self.assertEqual((len(said), list(got), got["https://github.com/team/shop/pull/1"]["over"]), (1, ["https://github.com/team/shop/pull/1"], "Already merged"))
        self.assertNotIn('a"b', said[0][-1])


class Missed(Case):
    """The daily comparison."""
    def node(self, n, *said, assigned=(), body=""):
        return {"number": n, "title": f"T{n}", "url": f"https://github.com/team/shop/issues/{n}", "createdAt": UTC(9), "author": USER("ann"), "body": body, "assignees": {"nodes": [{"login": x} for x in assigned]}, "repository": {"nameWithOwner": "team/shop"},
                "comments": {"nodes": [{"createdAt": UTC(d), "url": "", "body": b, "author": USER(who)} for who, d, b in said]}}

    def compare(self, *nodes):
        got = {"involved": {"totalCount": len(nodes), "nodes": list(nodes), "pageInfo": {"hasNextPage": False, "endCursor": ""}}}
        self.gh.data["me"] = "me"
        with mock.patch.object(self.gh, "ask", lambda text: got), mock.patch.object(config, "setting", lambda k, real=config.setting: k == "github_on" or real(k)):
            return missed.run(self.gh)

    def test_what_is_on_no_list_is_found(self):
        self.put("a", url="https://github.com/team/shop/issues/1")
        self.put("b", "archive", stage="done", refs=[{"url": "https://github.com/team/shop/issues/2"}])
        missed.leave([("https://github.com/team/shop/issues/3", "done")])
        nodes = [*map(self.node, (1, 2, 3)), self.node(4, ("me", 1, "done")), self.node(5, ("ann", 1, "@me please")), self.node(6, ("ann", 1, "hm")), self.node(7, assigned=["me"])]
        d = self.compare(*nodes)
        self.assertEqual((d["rows"]["github"], d["found"], d["unread"]), ([7, 3, 1, 3], 3, []))
        self.assertEqual({k: (c["stage"], c.get("mine", False), c["why"]) for k, c in self.items().items() if k.startswith("shop")},
                         {"shop-5": ("action", False, missed.LATE), "shop-6": ("candidate", False, missed.LATE), "shop-7": ("candidate", True, missed.LATE)})
        self.assertEqual(self.events(), ["team/shop#5"])  # only what names the user wakes the assistant
        self.assertEqual(self.compare(*nodes)["found"], 0)
        self.assertEqual([(x["checked"], x["found"]) for x in stats._lines(stats.LOG) if x["kind"] == "missed"], [(7, 3), (7, 0)])
        self.assertNotIn("T5", stats.LOG.read_text().split('"missed"', 1)[1].split("\n")[0])

    def test_a_dropped_row_and_the_users_own_sources_count_too(self):
        watch.ROWS.write_text(json.dumps({"at": board.now(), "rows": {"tracker": {"TK-10": {**ISSUE, "ref": "TK-10", "url": "https://t.example/TK-10"}, "n": {**ISSUE, "kind": "note", "ref": "n", "url": ""}}}}))
        own = mock.Mock(MISSED={"mine": lambda: {"x": {**ISSUE, "kind": "ask", "ref": "TK-19", "url": "https://t.example/TK-19"}}, "broken": lambda: 1 / 0})
        with mock.patch.object(config, "_project", lambda: own):
            d = missed.run(self.gh)
        self.assertEqual((d["rows"], d["found"]), ({"mine": [1, 0, 0, 1], "tracker": [1, 0, 0, 1]}, 2))
        self.assertIn("ZeroDivisionError", d["unread"][0])
        self.assertEqual((self.item("TK-10")["mine"], self.item("TK-19")["stage"]), (True, "candidate"))

    def test_offers_are_spread_over_days(self):
        self.assertEqual(self.compare(*(self.node(n, ("ann", 1, "x")) for n in range(25)))["later"], 5)
        self.assertEqual(len(self.items()), missed.OFFERS)

    def test_once_a_day_and_again_only_after_a_failure(self):
        ran = []
        def run_(gh):
            ran.append(1)
            system.save(missed._file("missed"), json.dumps({"day": f"{datetime.date.today()}", "at": UTC(0.1), "tries": len(ran), "unread": ["x"]}))
        with mock.patch.object(missed, "run", run_):
            for _ in range(9):
                missed.daily(self.gh)
            self.assertEqual(len(ran), missed.TRIES)
            system.save(missed._file("missed"), json.dumps({"day": "2020-01-01", "unread": []}))
            missed.daily(self.gh)
        self.assertEqual(len(ran), missed.TRIES + 1)

    def test_a_module_can_say_what_is_open(self):
        import loader
        self.assertIn("missed", loader.HOOKS)
        with mock.patch.object(loader, "modules", lambda: {"m": {"hooks": ["missed"]}}), mock.patch.object(loader, "on", lambda n: True), mock.patch.object(loader, "call", lambda n, h: [{**ISSUE, "id": "1"}]):
            self.assertEqual(missed.run(self.gh)["rows"]["m"], [1, 0, 0, 1])

    def test_the_report(self):
        with mock.patch.object(config, "_project", lambda: mock.Mock(MISSED={"mine": lambda: {"x": ISSUE}})):
            text = missed.report(self.gh)
        self.assertRegex(text, r"mine +1 +0 +0 +1")
        self.assertIn("Found now: team/shop#5 | Cart", text)

    def test_the_page_shows_it(self):
        entry = {"at": board.now(), "url": "https://github.com/team/shop/issues/3?<b>", "why": "over"}
        page = run("return modulePage()", ALL, missed={"at": board.now(), "found": 2, "unread": [], "left": [entry]}, checks={"github": {"at": board.now(), "note": "30 of 42 assigned issues read"}})
        for text in ("Last full comparison:", "2 found late", "The PR was already approved, merged or closed", "30 of 42 assigned issues read", "&lt;b&gt;"):
            self.assertIn(text, page)
        self.assertNotIn("Last full", run("return modulePage()", ALL))  # an older server
        words = json.loads((home.CORE / "lang" / "vi.json").read_text(encoding="utf-8"))
        for code in set(re.findall(r'"(first_look|skipped|done|no_request|answered|over|only_name|link)"\)', "".join((home.CORE / f).read_text(encoding="utf-8") for f in ("board.py", "slack.py")))):
            self.assertIn(f"{code}:", (home.CORE / "board.html").read_text(encoding="utf-8"))
        self.assertIn(missed.LATE, words)


if __name__ == "__main__":
    unittest.main()
