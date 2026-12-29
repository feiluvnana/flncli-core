"""News: what is worth knowing and asks for nothing. From Slack to the page, and away again."""
import contextlib
import datetime
import html
import io
import json
import re
import shutil
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

import home  # noqa: F401  a made-up setup, before the program is imported
import board
import config
import history
import loader
import recap
import slack
import stats
import system
import tidy
import watch
from test_page_modules import ALL, run

TODAY = datetime.date.today()
DAY = lambda n: str(TODAY + datetime.timedelta(days=n))
SHOWN = lambda n: f"Away on {(d := TODAY + datetime.timedelta(days=n)).day} {d:%b}: "


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        for target, name, value in ((config, "STATE", self.dir), (board, "SD", self.dir), (board, "LATER", self.dir / "later.json"), (history, "DIR", self.dir / "history"), (slack, "FILE", self.dir / "slack.json"),
                                    (stats, "LOG", self.dir / "log.jsonl"), (watch, "ROWS", self.dir / "rows.json"), (config, "CFG", {**config.CFG, "modules": {}}), (board, "ARCHIVED", {"at": None, "items": []})):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.gh = object.__new__(board.Github)

    def tell(self, *rows):
        self.gh.tell([{"kind": "fyi", "from": "Slack", "url": "https://team.slack.com/archives/C1/p1", **x} for x in rows])

    def item(self, key):
        return board.load(self.dir / f"{key}.json")

    def change(self, key, **fields):
        with board.locked(key) as s:
            s.update(fields)

    def events(self):
        return [e for f in self.dir.glob("*.json") for e in board.load(f).get("inbox", [])]


class FromSlack(Case):
    def check(self, texts, answers, **settings):
        """One check. `texts`: [(channel, thread, ts, from, text)], `answers`: {number: what the model says about it}."""
        def found(c, thread, ts, who, text):
            url = f"https://team.slack.com/archives/{c}/p{ts.replace('.', '')}" + (f"?thread_ts={thread}&cid={c}" if thread != ts else "")
            return f"### Result 1 of 9\nChannel: #{c.lower()} (ID: {c})\nFrom: {who} (ID: {who})\nMessage_ts: {ts}\nPermalink: [link]({url})\nText:\n> {text}"
        self.asked = []
        model = lambda tool, prompt, *a: self.asked.append(prompt) or "\n".join(json.dumps({"n": n, **d}) for n, d in answers.items())
        config.CFG["modules"] = {"slack": {"on": True, **settings}}
        with mock.patch.object(slack, "turn", lambda *a: []), mock.patch.object(slack.agents, "text", model), \
                mock.patch.object(slack, "pages", lambda *a: ([(["\n".join(found(*x) for x in texts)], True)], "UME")):
            return slack.check()

    def at(self, n):
        self.start = getattr(self, "start", int(time.time()) - 60)
        return f"{self.start + n}.000100"

    def test_news_is_one_row_for_each_thread_and_can_come_with_a_request(self):
        t = [("C1", self.at(0), self.at(0), "Ann", "we go with the blue cart"), ("C1", self.at(0), self.at(1), "Ann", "no, the green one"), ("C2", self.at(2), self.at(2), "Bo", "<@UME> please look, the plan changed"),
             ("C2", self.at(2), self.at(3), "Bo", "the plan is out"), ("C1", self.at(4), self.at(4), "UME", "I did it"), ("C9", self.at(5), self.at(5), "Cy", "<@UME> released")]
        rows = self.check(t, {0: {"news": "Blue cart"}, 1: {"news": "Green  cart\nit is"}, 2: {"ask": "wants a look", "news": "Plan changed"}, 3: {"news": "The plan is out"}, 4: {"news": "Mine"}, 5: {"news": "Released"}}, named_only=["C9"])
        self.assertEqual(len(self.asked), 1)  # the same question finds the requests
        self.assertEqual([(x["ref"], x["title"], x["by"]) for x in rows.values() if x["kind"] == "fyi"], [(f"slack-C1-{self.at(0).replace('.', '')}-news", "Green cart it is", "Ann · #c1"), (f"slack-C2-{self.at(2).replace('.', '')}-news", "Plan changed", "Bo · #c2")])  # not told again by the later message there
        self.assertEqual([x["name"] for x in rows["slack:C9:all"]["refs"]], ["@you: <@UME> released · Cy"])  # no news from that channel, but it names the user
        self.assertEqual([x["title"] for x in rows.values() if x["kind"] == "ask"], ["wants a look"])
        self.assertEqual(watch.usable(rows)[1], [])
        self.assertTrue(next(x for x in rows.values() if x["kind"] == "fyi")["url"].startswith("https://team.slack.com/archives/C1/p"))

    def test_everybody_who_is_away_on_a_day_is_one_row(self):
        say = lambda n: ("C1", self.at(n), self.at(n), f"P{n}", "I am off")
        away = lambda who, when, day, until=None: {"away": who, "when": when, "day": day, **({"until": until} if until else {})}
        rows = self.check([say(n) for n in range(7)], {0: away("Ann", "whole day", DAY(2)), 1: away("Bo", "morning", DAY(2)), 2: away("Cy", "late", DAY(-1)), 3: away("Di", "all week", DAY(-1), DAY(3)),
                                                       4: away("Ed", "", "soon"), 5: away("Fay", "", DAY(99)), 6: away("ann", "from 15:00", DAY(2))})
        self.assertEqual({x["day"]: x["title"] for x in rows.values()}, {DAY(2): SHOWN(2) + "Bo (morning), ann (from 15:00)", DAY(0): SHOWN(0) + "Di (all week)"})
        self.assertEqual(len({x["ref"] for x in rows.values()}), 2)
        old = json.loads(slack.FILE.read_text(encoding="utf-8"))
        system.save(slack.FILE, json.dumps({**old, "rows": {k: {**x, "since": time.time() - 9 * 86400} for k, x in old["rows"].items()}}))
        rows = self.check([say(8)], {0: away("Gus", "", DAY(2))})  # days later the others of that day are still known
        self.assertEqual(rows[f"slack:away:{DAY(2)}"]["title"], SHOWN(2) + "Bo (morning), ann (from 15:00), Gus")

    def test_few_news_and_the_settings(self):
        t = [("C1", self.at(n), self.at(n), "Ann", f"fact {n}") for n in range(9)]
        self.assertEqual([x["title"] for x in self.check(t, {n: {"news": f"Fact {n}"} for n in range(9)}).values()], [f"Fact {n}" for n in range(9 - slack.TOLD, 9)])
        self.assertIn(f"{datetime.date.fromtimestamp(float(self.at(0)))}", self.asked[0])
        slack.FILE.unlink()
        self.check(t, {}, news_about=["Moon shop"])
        self.assertIn("Moon shop", self.asked[0])
        slack.FILE.unlink()
        self.assertEqual(self.check(t, {0: {"news": "Fact"}, 1: {"away": "Ann", "day": DAY(1)}}, news=False, news_about=["Moon shop"]), {})
        self.assertNotIn('"news"', self.asked[0])
        self.assertNotIn("Moon shop", self.asked[0])


class Items(Case):
    def test_it_is_no_work_for_anybody(self):
        self.tell({"ref": "slack-C1-1-news", "title": "Green cart", "by": "Ann", "again": True, "thread": "C1:1"}, {"ref": "slack-away-1", "title": "Away: Bo", "day": DAY(1), "again": True, "thread": "slack:away:1"})
        c = self.item("slack-C1-1-news")
        self.assertEqual((board.groups.group(c), c["title"], c["by"], self.item("slack-away-1")["day"]), ("fyi", "Green cart", "Ann", DAY(1)))
        self.assertEqual(self.events(), [])
        self.assertFalse(recap._due({**c, "refs": [{"url": "x"}]}, "English"))
        self.assertEqual(tidy.check(), [])
        self.assertFalse(board.same.real(c))
        self.assertEqual(board.hidden([{**c, "url": "https://github.com/team/shop/pull/5"}]), set())  # a review that is asked of the user still shows
        board.finish(c["key"], "Seen")
        self.assertEqual(stats.summary()["record"], [])

    def test_seen_news_comes_back_only_when_it_says_something_else(self):
        row = {"ref": "slack-C1-1-news", "title": "Green cart", "again": True, "thread": "C1:1"}
        self.tell(row)
        board.finish(row["ref"], "Seen")
        self.tell({**row, "url": "https://team.slack.com/archives/C1/p2"})
        self.assertEqual(self.item(row["ref"])["stage"], "done")
        self.tell({**row, "title": "Red cart"})
        c = self.item(row["ref"])
        self.assertEqual((c["stage"], c["title"], "closed_by" in c, len(list(self.dir.glob("slack-*.json")))), ("action", "Red cart", False, 1))

    def test_work_and_news_with_one_key(self):
        self.change("TK-1", title="Fix the cart", url="https://example.com/TK-1", stage="code", turn="claude")
        self.tell({"ref": "TK-1", "title": "The cart is out", "url": "https://example.com/TK-1", "from": "Tracker"})
        c = self.item("TK-1")
        self.assertEqual((c["title"], c["stage"], c.get("fyi"), c["signals"][0]["title"]), ("Fix the cart", "code", None, "The cart is out"))
        self.tell({"ref": "TK-2", "title": "A new plan", "url": "https://example.com/TK-2", "from": "Tracker"})
        self.tell({"kind": "ask", "ref": "TK-2", "title": "Read the plan", "url": "https://example.com/TK-2", "from": "Tracker"})  # now somebody wants something
        c = self.item("TK-2")
        self.assertEqual((board.groups.group(c), c["title"]), ("you", "Read the plan"))

    def test_an_answer_about_news_does_not_lose_the_item(self):
        self.tell({"ref": "fact-1", "title": "Green cart"})
        self.change("fact-1", stage="code", turn="claude", back={"stage": "action", "turn": "others"})
        self.tell({"ref": "fact-1", "title": "Red cart"})
        self.assertEqual([self.item("fact-1")[k] for k in ("title", "stage", "turn")], ["Red cart", "code", "claude"])
        self.assertEqual(tidy._news(), [])

    def test_old_news_is_put_away(self):
        old = (datetime.datetime.now().astimezone() - datetime.timedelta(days=4)).isoformat(timespec="seconds")
        put = lambda key, **c: (self.dir / f"{key}.json").write_text(json.dumps({"key": key, "title": key, "stage": "action", "turn": "others", "fyi": True, "updated": board.now(), **c}))
        put("old", updated=old)
        put("asks", updated=old, question={"text": "Which?"})
        put("kept", updated=old, kept=True)
        put("yesterday", day=DAY(-1))
        put("tomorrow", day=DAY(1), updated=old)
        for n in range(tidy.MOST + 2):
            put(f"n{n}", updated=(datetime.datetime.now().astimezone() - datetime.timedelta(hours=n)).isoformat(timespec="seconds"))
        tidy.run()
        gone = {p.stem for p in self.dir.glob("*.json") if self.item(p.stem).get("stage") == "done"}
        self.assertEqual(gone, {"old", "yesterday", f"n{tidy.MOST}", f"n{tidy.MOST + 1}"})
        self.assertFalse((self.dir / "archive" / "old.json").exists())  # it goes there later, like everything that is done
        self.assertEqual(self.events(), [])


class Commands(Case):
    def main(self, *args, given=""):
        out = io.StringIO()
        with mock.patch.object(board.sys, "argv", ["board", *args]), mock.patch.object(board, "given", lambda: given), contextlib.redirect_stdout(out):
            board.main()
        return out.getvalue()

    def test_seen_is_not_told_to_the_assistant(self):
        self.tell({"ref": "fact-1", "title": "Green cart"})
        self.change("TK-1", title="Work", stage="action", turn="you")
        gh = board.Github()
        with mock.patch.object(board, "page_key", lambda port: "k"):
            server = board.Server(("127.0.0.1", 0), board.handler(0, board.Links(), gh, "o"))
            port = server.server_address[1]
            server.RequestHandlerClass = board.handler(port, board.Links(), gh, "o")
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            act = lambda **b: urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/act", json.dumps(b).encode(), {"X-Board-Token": "k"}), timeout=10).read()
            act(type="seen", key="fact-1")
            self.assertEqual((self.item("fact-1")["stage"], self.item("fact-1")["action"], self.events()), ("done", "Seen", []))
            act(type="reopen", key="fact-1")
            self.assertEqual((board.groups.group(self.item("fact-1")), self.events()), ("fyi", []))
            with self.assertRaises(urllib.error.HTTPError):  # work has no such button
                act(type="seen", key="TK-1")
        self.assertEqual(self.item("TK-1")["stage"], "action")

    def test_the_assistant_adds_and_reads_news(self):
        self.main("put", "plan", given=json.dumps({"title": "The plan is out", "kind": "fyi", "url": "https://example.com/plan"}))
        c = self.item("plan")
        self.assertEqual((board.groups.group(c), "kind" in c), ("fyi", False))
        with self.assertRaisesRegex(SystemExit, "day must be a date"):
            self.main("put", "plan", given=json.dumps({"day": "soon"}))
        (self.dir / ".menu-state").write_text(json.dumps({"you": [], "candidates": 0, "news": ["The plan\nis out"]}))
        self.assertEqual(self.main("today").splitlines()[-2:], ["Can be picked up: 0", "News: The plan is out"])
        watch.ROWS.write_text(json.dumps({"at": "x", "open": [], "asked": [], "rows": {"slack": {"a": {"kind": "fyi", "ref": "f", "title": "Only news", "url": ""}, "b": {"kind": "issue", "ref": "i", "title": "Work", "url": ""}}}}))
        out = self.main("news")
        self.assertIn("Work", out)
        self.assertNotIn("Only news", out)

    def test_the_icon_counts_no_news(self):
        self.tell({"ref": "fact-1", "title": "Green cart"})
        gh = board.Github()
        gh.ready = True

        class End(BaseException):
            pass
        with mock.patch.object(board.time, "sleep", side_effect=End), self.assertRaises(End):
            board.menu_loop(1, gh, board.Links())
        d = json.loads((self.dir / ".menu-state").read_text(encoding="utf-8"))
        self.assertEqual((d["you"], d["working"], d["candidates"], [x.split(" http")[0] for x in d["news"]]), ([], [], 0, ["Green cart"]))
        self.assertEqual(board.daily(board.snapshot(gh)["items"], gh).count("Green cart"), 0)


@unittest.skipUnless(shutil.which("node"), "needs node")
class Page(unittest.TestCase):
    def news(self, n, **more):
        return [{"key": f"n-{i}", "title": f"Fact {i} <b>", "from": "Slack", "by": "Ann", "url": f"https://example.com/{i}", "stage": "action", "turn": "others", "fyi": True, "group": "fyi", "since": f"2030-01-0{i + 1}", "tally": {}, "label": None, "action": "", **more} for i in range(n)]

    def test_today_has_a_small_box(self):
        work = {"key": "W-1", "title": "Fix", "stage": "action", "turn": "you", "action": "Do it", "group": "you", "tally": {}}
        page = run("return todayPage()", ALL, items=[work, *self.news(7)])
        box = page[page.index('class="box news"'):page.index('class="ask"')]
        self.assertLess(page.index("Do it"), page.index('class="box news"'))
        self.assertEqual(re.findall(r"Fact \d", re.sub(r'title="[^"]*"', "", box)), [f"Fact {n}" for n in (6, 5, 4, 3, 2)])
        self.assertEqual(re.findall(r'data-seen="([^"]*)"', box), ["n-6 n-5 n-4 n-3 n-2", "n-6", "n-5", "n-4", "n-3", "n-2"])
        self.assertEqual(box.count("<button"), 6)
        self.assertNotIn("<b>", box)
        self.assertIn("1 waiting for you", page)
        one = run("return newsBox()", ALL, items=self.news(1))
        self.assertEqual((one.count("<button"), "Seen all" in one), (1, False))
        self.assertEqual(run("return newsBox()", ALL, items=[work]), "")
        self.assertNotIn("<a", run("return newsBox()", ALL, items=self.news(1, url="javascript:alert(1)")))

    def test_the_list_shows_it_open_below_your_turn(self):
        items = [{"key": "W-1", "title": "Fix", "stage": "code", "turn": "claude", "action": "Do it", "group": "claude", "tally": {}}, *self.news(2)]
        page = run("return list()", ALL, items=items)
        self.assertEqual(re.findall(r'data-f="grp:(\w+)" (open)?', page), [("you", "open"), ("fyi", "open"), ("claude", "open")])
        self.assertNotIn('d="undefined"', page)
        self.assertLess(page.index("Fact 1"), page.index("Fact 0"))

    def test_an_open_one_has_its_text_its_link_and_seen(self):
        page = run("sel='n-0';return detail()", ALL, items=self.news(1, can_recap=True))
        main = page[:page.index('class="ask"')]
        self.assertEqual(re.findall(r"<button[^>]*>([^<]*)", main), ["Seen"])
        self.assertIn('href="https://example.com/0"', main)
        self.assertIn("Fact 0", html.unescape(main))
        self.assertIn("Put back", run("sel='n-0';return detail()", ALL, items=self.news(1, stage="done", turn="done", group="done")))

    def test_who_is_away_is_in_the_language_of_the_page(self):
        name = run("return nameOf(D.items[0])", ALL, items=[{"title": "Away on 5 Jan: Ann (sáng)", "fyi": True, "day": "2030-01-05"}], lang=board.phrases(), locale="vi", interface="vi")
        self.assertTrue(name.startswith("Vắng ngày 5 tháng 1") and name.endswith(": Ann (sáng)"), name)


if __name__ == "__main__":
    unittest.main()
