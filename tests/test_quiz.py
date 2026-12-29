#!/usr/bin/env python3
"""Practice and PR challenges: multiple choice, marked on this computer. Run: python3 tests/test_quiz.py"""
import datetime
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import home  # noqa: E402, F401
import practice  # noqa: E402

AT = "2030-01-01T10:00:00+09:00"


def question(i, **more):
    return {"id": f"q{i}", "area": "Cart", "aspect": "Empty", "question": f"What does line {i} return?", "code": {"path": "cart.py", "line": i, "text": "return 0"},
            "choices": ["`0`", "`None`", "`1`", "an error"], "right": "`0`", "why": "It is `0`", "remember": "The sum of nothing is 0.", **more}


def challenge(n, key="me-1", **more):
    return {"key": key, "title": "A PR", "stage": "quiz", "challenge": {"current": "q1", "items": [question(i) for i in range(1, n + 1)]}, **more}


def due_now():
    cards = practice.load()
    for c in cards.values():
        c["due"] = "2000-01-01"
    practice.FILE.write_text(json.dumps(cards))


class Quiz(unittest.TestCase):
    def setUp(self):
        for f in (practice.FILE, practice.PAST):
            f.unlink(missing_ok=True)

    def test_a_click_is_marked_here_and_wakes_nobody(self):
        s = challenge(2, "practice", kind="practice", round=AT)
        self.assertFalse(practice.answer(s, "q1", "`0`", AT))
        self.assertTrue(practice.answer(s, "q2", None, AT))
        self.assertEqual([q["verdict"] for q in s["challenge"]["items"]], ["pass", "wrong"])
        self.assertEqual(s["challenge"]["items"][1]["answers"], [{"text": "I don't know", "pick": None, "at": AT, "verdict": "wrong"}])
        self.assertNotIn("inbox", s)
        practice.go_on(s)
        self.assertFalse(any(q.get("again") for q in s["challenge"]["items"]), "practice repeats on a later day, not at once")

    def test_a_bad_click_changes_nothing(self):
        s = challenge(2)
        practice.answer(s, "q1", "`1`", AT)
        before = json.dumps(s), practice.FILE.read_text()
        for qid, pick in (("q1", "`0`"), ("q2", "made up"), ("q9", "`0`")):
            with self.assertRaises(ValueError):
                practice.answer(s, qid, pick, AT)
        self.assertEqual((json.dumps(s), practice.FILE.read_text()), before)

    def test_next_twice_skips_no_question(self):
        s = challenge(3)
        practice.answer(s, "q1", "`0`", AT)
        practice.go_on(s)
        practice.go_on(s)
        self.assertEqual(s["challenge"]["current"], "q2")

    def test_missed_ones_are_asked_again_at_the_end(self):
        s = challenge(5)
        for i in range(1, 6):
            self.assertFalse(practice.answer(s, f"q{i}", "`1`" if i == 2 else "`0`", AT) and i < 5)
            practice.go_on(s)
        q = s["challenge"]["items"][1]
        self.assertEqual((s["challenge"]["current"], q["again"], practice.hidden(q)), ("q2", True, True))
        row = next(x for x in practice.past([s]) if x["from"] == "me-1" and x["question"] == q["question"])
        self.assertFalse(set(practice.ANSWER) & set(row), "past practice must not give the answer away")
        self.assertTrue(practice.answer(s, "q2", "`0`", AT))
        self.assertEqual(practice.result(s), {"passed": True, "first_try": "4/5", "missed": [
            {"id": "q2", "aspect": "Empty", "question": q["question"], "right_in_the_end": True}]})
        self.assertEqual([(c["asked"], c["missed"]) for c in practice.load().values()], [(1, 1)], "the second try is not counted")

    def test_not_passed(self):
        few = challenge(4)  # 3 of 4 is under 80%
        for i in range(1, 5):
            practice.answer(few, f"q{i}", "`1`" if i == 1 else "`0`", AT)
        practice.go_on(few)
        practice.answer(few, "q1", "`0`", AT)
        self.assertFalse(practice.result(few)["passed"])
        twice = challenge(5)
        for i in range(1, 6):
            practice.answer(twice, f"q{i}", "`1`" if i == 1 else "`0`", AT)
        practice.go_on(twice)
        self.assertTrue(practice.answer(twice, "q1", None, AT), "asked again once, not for ever")
        self.assertFalse(practice.result(twice)["passed"])

    def test_order_of_choices(self):
        def order(q):
            q = json.loads(json.dumps(q))
            practice.shuffle("me-1", q)
            return q["choices"]
        s = challenge(12)
        q = s["challenge"]["items"][0]
        before = order(q)
        self.assertEqual(before, order(q))
        self.assertEqual(sorted(before), sorted(q["choices"]))
        self.assertGreater(len({order(x).index("`0`") for x in s["challenge"]["items"]}), 1)
        practice.answer(s, "q1", "`1`", AT)
        self.assertEqual(before, order(q), "nothing may move under the mouse")

    def test_a_missed_question_comes_back_without_a_model(self):
        s = challenge(1)
        practice.answer(s, "q1", "`1`", AT)
        self.assertEqual(practice.ready(), [])
        due_now()
        back = practice.ready()
        self.assertEqual([{k: q[k] for k in practice.CONTENT} for q in back], [{k: question(1)[k] for k in practice.CONTENT}])
        items = [{"id": "q1", "card": back[0]["card"]}]
        practice.complete(items, None)
        self.assertEqual(items[0]["choices"], question(1)["choices"])
        practice.answer({"key": "practice", "kind": "practice", "challenge": {"items": items}}, "q1", "`0`", AT)
        self.assertEqual([c["asked"] for c in practice.load().values()], [2])
        due_now()
        practice.drop(back[0]["card"])
        self.assertEqual(practice.ready(), [])

    def test_new_questions_are_whole(self):
        for k in practice.NEEDED:
            q = question(1)
            del q[k]
            with self.assertRaisesRegex(ValueError, k):
                practice.complete([q], [])
        with self.assertRaises(ValueError):
            practice.complete([question(1, right="`9`")], [])
        with self.assertRaises(ValueError):
            practice.complete([{"id": "q1", "card": "nothere"}], [])
        old = {"id": "q1", "question": "Why?", "points": ["because"]}
        practice.complete([{**old, "verdict": "pass"}, {"id": "q1", "area": "Cart"}], [old])
        with self.assertRaises(ValueError):
            practice.complete([{"id": "q1", "question": "Another?"}], [old])

    def test_cards_from_before_have_no_choices(self):
        practice.record("practice", {"question": "Explain it", "area": "Cart"}, "wrong", datetime.date(2000, 1, 1))
        self.assertEqual(practice.ready(), [])
        with self.assertRaisesRegex(ValueError, "choices"):
            practice.complete([{"id": "q1", "card": next(iter(practice.load()))}], [])

    def test_a_marked_written_question_is_left_alone(self):
        s = challenge(1)
        s["challenge"]["items"].insert(0, {"id": "q0", "topic": "Why", "verdict": "partial"})
        self.assertTrue(practice.answer(s, "q1", "`0`", AT))
        practice.go_on(s)
        self.assertEqual(practice.result(s), {"passed": True, "first_try": "1/1", "missed": []})

    def test_a_question_without_text_is_filled_from_its_card_or_not_shown(self):
        cards = {"1": {"question": "Who pays the fee?", "area": "Cart", "topic": "Fees", "from": "T-1", "due": "2099-01-01", "asked": 1, "missed": 1}}
        practice.FILE.write_text(json.dumps(cards))
        row = {"from": "T-1", "round": "", "title": "A", "at": AT, "verdict": "partial"}
        practice.PAST.write_text(json.dumps({"a": {**row, "id": "q1", "topic": "Fees"}, "b": {**row, "id": "q2", "topic": "Nobody knows"}}))
        [q] = practice.past()
        self.assertEqual((q["question"], q["old"], q["marked"], q["verdict"], q["set"]), ("Who pays the fee?", True, True, "partial", "challenge"))
        self.assertNotIn("choices", q)
        s = {"key": "T-1", "challenge": {"items": [{"id": "q2", "topic": "Nobody knows"}]}}
        self.assertEqual((practice.left(s), practice.readable(s)), ([], []), "an empty question never waits for the user")

    def test_a_stored_text_is_never_lost(self):
        s = challenge(1, "T-1")
        practice.answer(s, "q1", "`0`", AT)
        practice.keep(s, over=True)
        s["challenge"]["items"] = [{"id": "q1", "topic": "Empty", "verdict": "pass"}]
        practice.keep(s, over=True)
        self.assertEqual([q["question"] for q in practice.past()], ["What does line 1 return?"])
        s["challenge"]["items"] = [question(7) | {"id": "q1", "verdict": "pass"}]
        practice.keep(s, over=True)
        self.assertEqual(sorted(q["question"] for q in practice.past()), ["What does line 1 return?", "What does line 7 return?"])

    def test_practice_and_challenge_are_counted_apart(self):
        s = challenge(2, "T-1")
        practice.answer(s, "q1", "`1`", AT)
        practice.answer(s, "q2", "`0`", AT)
        self.assertEqual([(a["asked"], a["missed"]) for a in practice.summary() if a["area"] == "Cart"], [], "a challenge is no progress in practice")
        due_now()
        self.assertEqual([(a["asked"], a["due"]) for a in practice.summary() if a["area"] == "Cart"], [(0, 1)], "but what was missed comes back there")
        practice.keep(s, over=True)
        p = challenge(1, "practice", kind="practice", round=AT)
        p["challenge"]["items"][0]["question"] = "Who may cancel?"
        practice.answer(p, "q1", "`0`", AT)
        practice.keep(p, over=True)
        self.assertEqual({q["question"]: q["set"] for q in practice.past()}["Who may cancel?"], "practice")
        self.assertEqual({q["set"] for q in practice.past() if q["from"] == "T-1"}, {"challenge"})

    def test_unanswered_questions_are_kept(self):
        s = challenge(3, "practice", kind="practice", round="r1", topic="Cart")
        practice.answer(s, "q1", "`0`", AT)
        practice.keep(s, over=True)
        items, topic = practice.again("r1")
        self.assertEqual(([q["id"] for q in items], topic), (["q2", "q3"], "Cart"))
        self.assertEqual(items[0]["choices"], question(2)["choices"])


if __name__ == "__main__":
    unittest.main()
