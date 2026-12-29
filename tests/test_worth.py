"""Optional work is offered only after somebody looked whether it is worth doing, with proof that can be found."""
import datetime
import json
import shutil
import unittest

import home
import board
import groups
import worth
from test_core import flncli
from test_page_modules import ALL, run

SRC = home.ROOT / "worth-src.py"
YES = {"verdict": "yes", "impact": 2, "size": "S", "who": "Customers with an old link", "nothing": "They see an empty page", "other": "None", "against": "The page is replaced in spring",
       "free": "No PR and no ticket", "first": "Add the case", "proof": [{"says": "The case is missing", "file": str(SRC), "line": 2, "text": "LINKS = {}"}]}
NO = {"verdict": "no", "why": "It repairs itself", "proof": [{"says": "Seen once", "url": "https://example.com/1"}]}
AT = lambda days=0: (datetime.datetime.now().astimezone() - datetime.timedelta(days=days)).isoformat(timespec="seconds")


class Worth(unittest.TestCase):
    def setUp(self):
        SRC.write_text("# links\nLINKS = {}\n", encoding="utf-8")
        self.keys = []

    def tearDown(self):
        for k in self.keys:
            (board.SD / f"{k}.json").unlink(missing_ok=True)

    def put(self, key, **c):
        self.keys.append(key)
        return flncli("board", "put", key, given=json.dumps(c))

    def new(self, key, **c):
        self.put(key, title=f"Find {key}", stage="candidate", turn="you", action="Fix it", **c)

    def read(self, key):
        return board.load(board.SD / f"{key}.json")

    def test_what_a_verdict_needs(self):
        self.assertEqual((worth.wrong(YES), worth.wrong(NO), worth.wrong({"verdict": "unknown", "missing": "Who decides"})), ("", "", ""))
        for bad in ({}, {"verdict": "maybe"}, {**YES, "who": " "}, {**YES, "impact": 9}, {**YES, "size": "XL"}, {**YES, "proof": []}, {**YES, "impact": 1, "size": "M"}, {**NO, "why": ""}, {**NO, "proof": None}, {"verdict": "unknown"}, "yes"):
            self.assertTrue(worth.wrong(bad), bad)

    def test_a_proof_must_be_there(self):
        proof = lambda **p: worth.wrong({**YES, "proof": [{**YES["proof"][0], **p}]})
        self.assertEqual(proof(line=5), "")  # a few lines off is still found
        self.assertIn("is not at", proof(text="LINKS = None"))
        self.assertIn("cannot be read", proof(file="worth-src.py"))
        self.assertIn("cannot be read", proof(file=str(home.ROOT / "nowhere.py")))
        self.assertTrue(proof(says=""))
        self.assertTrue(worth.wrong({**NO, "proof": [{"says": "x", "url": "javascript:alert(1)"}]}))

    def test_a_find_is_offered_only_after_a_yes(self):
        self.new("WO-1")
        self.assertEqual(groups.group(self.read("WO-1")), "lead")
        with self.assertRaisesRegex(AssertionError, "nothing saved"):
            self.put("WO-1", worth={**YES, "who": ""})
        self.put("WO-1", worth=YES)
        self.assertEqual(groups.group(self.read("WO-1")), "candidate")
        old = {**self.read("WO-1"), "judge_told": AT(9)}
        old["worth"]["at"] = AT(8)
        self.assertEqual((groups.group(old), worth.due(old)), ("lead", True))  # a yes gets old
        self.assertFalse(worth.due({**old, "judge_told": AT()}))

    def test_a_no_puts_it_away_and_it_stays_away(self):
        self.new("WO-2", url="https://github.com/example/shop/pull/902")
        self.put("WO-2", worth=NO)
        self.assertEqual((groups.group(self.read("WO-2")), self.read("WO-2")["was"]["stage"]), ("dropped", "candidate"))
        with self.assertRaisesRegex(AssertionError, "It repairs itself"):
            self.new("WO-3", url="https://github.com/example/shop/pull/902")
        self.new("WO-2")  # something new: it is looked at again
        self.assertEqual((groups.group(self.read("WO-2")), worth.due(self.read("WO-2")), "worth" in self.read("WO-2")), ("lead", True, False))

    def test_the_user_can_overrule_a_no(self):
        self.new("WO-4")
        self.put("WO-4", worth=NO)
        with board.locked("WO-4") as s:
            board.put_back(s)
        self.assertEqual(groups.group(self.read("WO-4")), "candidate")
        with self.assertRaisesRegex(AssertionError, "The user put this back"):
            self.put("WO-4", worth=NO)

    def test_work_that_started_gets_no_verdict(self):
        self.put("WO-5", title="In work", stage="code", turn="claude", action="Go on")
        with self.assertRaisesRegex(AssertionError, "has not started"):
            self.put("WO-5", worth=NO)

    def test_only_the_best_few_are_offered(self):
        items = [{"key": f"K{n}", "stage": "candidate", "since": f"2030-01-{n + 10}", "worth": {**YES, "impact": 3 if n == 6 else 2, "at": AT()}} for n in range(7)]
        worth.limit(items)
        self.assertEqual([c["key"] for c in items if groups.group(c) == "candidate"], ["K0", "K1", "K2", "K3", "K6"])
        self.assertFalse(any(worth.due({k: v for k, v in c.items() if k != "over"}) for c in items))

    def test_a_helper_is_asked_once(self):
        self.new("WO-6")
        got = [e for e in json.loads(flncli("board", "wait", "--seconds", "5")) if e.get("key") == "WO-6"]
        self.assertEqual([e["type"] for e in got], ["judge"])
        self.assertFalse(worth.due(self.read("WO-6")))
        self.assertTrue(self.read("WO-6")["judge_told"])

    def test_earlier_offers_are_told(self):
        rows = [{"key": "A", "title": "Old", "skipped": True, "skip_why": "small", "was": {"stage": "candidate"}}, {"key": "B", "title": "Took", "picked": AT()}, {"key": "C", "title": "No", "dropped": True, "worth": NO}, {"key": "D", "title": "A review", "skipped": True}]
        text = worth.offers(rows)
        for part in ("A | ? | Old | Not worth the time", "B | ? | Took", "C | ? | No | It repairs itself"):
            self.assertIn(part, text)
        self.assertNotIn("A review", text)


@unittest.skipUnless(shutil.which("node"), "needs node")
class Page(unittest.TestCase):
    def draw(self, **c):
        return run("sel='W-1';return detail()", ALL, items=[{"key": "W-1", "title": "Old links", "stage": "candidate", "turn": "you", "action": "Add the case", "label": None, "group": "candidate", **c}])

    def test_the_reasons_are_shown(self):
        page = self.draw(worth={**YES, "who": "<b>Customers</b>"})
        for part in ("Why it is worth doing", "If nobody does it", "Against it", "LINKS = {}", 'id="pick"'):
            self.assertIn(part, page)
        self.assertNotIn("<b>Customers</b>", page)
        self.assertNotIn("an older reason", self.draw(worth=YES, why="an older reason"))  # the judgement replaces it
        self.assertIn("an older reason", self.draw(why="an older reason"))
        self.assertIn("It repairs itself", self.draw(stage="done", turn="done", group="dropped", dropped=True, worth=NO))

    def test_a_skip_asks_why_in_one_click(self):
        done = {"stage": "done", "turn": "done", "group": "skipped", "skipped": True, "was": {"stage": "candidate"}}
        self.assertIn('data-skipwhy="no_problem"', self.draw(**done))
        self.assertNotIn("data-skipwhy", self.draw(**done, skip_why="small"))
        self.assertNotIn("data-skipwhy", self.draw(**{**done, "was": {"stage": "action"}}))


if __name__ == "__main__":
    unittest.main()
