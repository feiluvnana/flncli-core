#!/usr/bin/env python3
"""The challenge of a task: multiple choice, marked on this computer. It never blocks a task and stays open until it is answered. Run: python3 tests/test_quiz.py"""
import datetime
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import home  # noqa: E402, F401
import board  # noqa: E402
import challenge  # noqa: E402
import stages  # noqa: E402

AT = "2030-01-01T10:00:00+09:00"


def question(i, **more):
    return {"id": f"q{i}", "aspect": "Empty", "question": f"What does line {i} return?", "code": {"path": "cart.py", "line": i, "text": "return 0"},
            "choices": ["`0`", "`None`", "`1`", "an error"], "right": "`0`", "why": "It is `0`", "remember": "The sum of nothing is 0.", **more}


def task(n, **more):
    return {"key": "me-1", "title": "A PR", "stage": "quiz", "turn": "you", "challenge": {"current": "q1", "items": [question(i) for i in range(1, n + 1)]}, **more}


class Challenge(unittest.TestCase):
    def test_a_click_is_marked_here(self):
        s = task(2)
        self.assertFalse(challenge.answer(s, "q1", "`0`", AT))
        self.assertTrue(challenge.answer(s, "q2", None, AT))
        self.assertEqual([q["verdict"] for q in s["challenge"]["items"]], ["pass", "wrong"])
        self.assertEqual(s["challenge"]["items"][1]["answers"], [{"text": "I don't know", "pick": None, "at": AT, "verdict": "wrong"}])
        self.assertNotIn("inbox", s)

    def test_a_bad_click_changes_nothing(self):
        s = task(2)
        challenge.answer(s, "q1", "`1`", AT)
        before = json.dumps(s)
        for qid, pick in (("q1", "`0`"), ("q2", "made up"), ("q9", "`0`")):
            with self.assertRaises(ValueError):
                challenge.answer(s, qid, pick, AT)
        self.assertEqual(json.dumps(s), before)

    def test_next_twice_skips_no_question(self):
        s = task(3)
        challenge.answer(s, "q1", "`0`", AT)
        challenge.go_on(s)
        challenge.go_on(s)
        self.assertEqual(s["challenge"]["current"], "q2")

    def test_a_missed_question_is_not_asked_again(self):
        s = task(5)
        for i in range(1, 6):
            over = challenge.answer(s, f"q{i}", "`1`" if i == 2 else "`0`", AT)
            challenge.go_on(s)
        self.assertTrue(over)
        self.assertEqual((challenge.left(s), s["challenge"]["current"]), ([], "q5"))
        self.assertEqual(challenge.result(s), {"passed": True, "right": "4/5", "missed": [{"id": "q2", "aspect": "Empty", "question": "What does line 2 return?"}]})

    def test_the_user_can_take_them_again(self):
        s = task(3)
        for i in range(1, 4):
            if i == 2:
                self.assertRaises(ValueError, challenge.redo, s, False, AT)  # not while some are open
            challenge.answer(s, f"q{i}", "`1`" if i == 2 else "`0`", AT)
        challenge.redo(s, True, AT)
        self.assertEqual(([q["id"] for q in challenge.left(s)], s["challenge"]["current"]), (["q2"], "q2"))
        self.assertEqual(s["challenge"]["rounds"], [{"at": AT, "right": 2, "total": 3}])
        self.assertEqual(len(challenge.answered(s)["items"]), 3)  # one that is open again is never thrown away
        seen = json.loads(json.dumps(s))
        challenge.view(seen)
        self.assertFalse({"right", "why", "answers"} & set(seen["challenge"]["items"][1]))  # the page cannot give it away
        self.assertTrue(challenge.answer(s, "q2", "`0`", AT))
        self.assertEqual([a["verdict"] for a in s["challenge"]["items"][1]["answers"]], ["wrong", "pass"])
        t = stages.tally(s)
        self.assertEqual((t["right"], t["first"], t["open"]), (3, 2, 0))
        self.assertRaises(ValueError, challenge.redo, s, True, AT)  # nothing is missed any more
        challenge.redo(s, False, AT)
        self.assertEqual(len(challenge.left(s)), 3)

    def test_under_80_percent_is_not_passed(self):
        s = task(4)
        for i in range(1, 5):
            challenge.answer(s, f"q{i}", "`1`" if i == 1 else "`0`", AT)
        self.assertFalse(challenge.result(s)["passed"])

    def test_order_of_choices(self):
        def order(q):
            q = json.loads(json.dumps(q))
            challenge.shuffle("me-1", q)
            return q["choices"]
        s = task(12)
        q = s["challenge"]["items"][0]
        before = order(q)
        self.assertEqual(before, order(q))
        self.assertEqual(sorted(before), sorted(q["choices"]))
        self.assertGreater(len({order(x).index("`0`") for x in s["challenge"]["items"]}), 1)
        challenge.answer(s, "q1", "`1`", AT)
        self.assertEqual(before, order(q), "nothing may move under the mouse")

    def test_new_questions_are_whole(self):
        for k in challenge.NEEDED:
            q = question(1)
            del q[k]
            with self.assertRaisesRegex(ValueError, k):
                challenge.complete([q], [])
        with self.assertRaises(ValueError):
            challenge.complete([question(1, right="`9`")], [])
        old = question(1, verdict="pass")
        challenge.complete([{"id": "q1", "aspect": "Cart"}], [old])
        with self.assertRaises(ValueError):
            challenge.complete([question(7) | {"id": "q1"}], [old])

    def test_a_written_question_from_before_is_left_alone(self):
        s = task(1)
        s["challenge"]["items"].insert(0, {"id": "q0", "topic": "Why", "verdict": "partial"})
        self.assertTrue(challenge.answer(s, "q1", "`0`", AT))
        self.assertEqual(challenge.result(s), {"passed": True, "right": "1/1", "missed": []})

    def test_only_a_task_that_stands_at_the_challenge_moves(self):
        for stage, turn in (("quiz", "claude"), ("ready", "you")):
            s = task(1, stage=stage)
            challenge.answer(s, "q1", "`0`", AT)
            board.quiz_over(s)
            self.assertEqual((s["stage"], s["turn"]), (stage, turn))

    def test_every_finished_work_wants_questions(self):
        at = lambda days: (datetime.datetime.now().astimezone() - datetime.timedelta(days=days)).isoformat(timespec="seconds")
        c = {"key": "me-1", "title": "A PR", "stage": "done", "pr": ["a/b#1"], "updated": at(1)}
        self.assertTrue(challenge.wanted(c))
        self.assertTrue(challenge.wanted({**c, "pr": None, "did": [{"what": "Looked for the cause"}]}))
        for no in ({"stage": "ready"}, {"skipped": True}, {"fyi": True}, {"from": "Routine"}, {"no_questions": True}, {"pr": None}, {"updated": at(9)}, {"challenge": {"items": [question(1)]}}):
            self.assertFalse(challenge.wanted({**c, **no}), no)

    def test_the_assistant_hears_once_of_a_finished_work_without_questions(self):
        now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
        file = board.SD / "QW-1.json"
        board.SD.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps({"key": "QW-1", "title": "A PR", "stage": "done", "turn": "done", "did": [{"id": "1", "what": "Fixed it", "why": "It broke"}], "updated": now}))
        try:
            mine = lambda: [e for e in board.wait([], 1) if e.get("key") == "QW-1"]
            got = mine()
            self.assertEqual([e["type"] for e in got], ["quiz_wanted"])
            board.taken(got)
            self.assertEqual(mine(), [])
            self.assertTrue(challenge.wanted(board.load(file)))  # so `resume` still names it to a new chat
            self.assertNotIn("open_from", board.load(file))
        finally:
            file.unlink()

    def test_answered_questions_stay_when_the_open_ones_go(self):
        s = task(3)
        self.assertIsNone(challenge.answered(s))
        challenge.answer(s, "q1", "`1`", AT)
        self.assertEqual([(q["id"], q["why"]) for q in challenge.answered(s)["items"]], [("q1", "It is `0`")])


if __name__ == "__main__":
    unittest.main()
