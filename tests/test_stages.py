"""What the page says about one item, for every stage: it must never contradict itself. Run: python3 tests/test_stages.py"""
import itertools
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import home  # noqa: E402, F401  the made-up setup, before the core is imported
import config  # noqa: E402
import groups  # noqa: E402
import stages  # noqa: E402


def q(id_, verdict="", **more):
    return {"id": id_, "question": "?", **({"verdict": verdict} if verdict else {}), **more}


class Stages(unittest.TestCase):
    def step(self, c, id_):
        return next(s for s in stages.steps(c) if s["id"] == id_)

    def test_the_same_question_again_counts_once(self):
        c = {"stage": "ready", "challenge": {"items": [q("q1", "partial"), q("q2", "pass"), q("q1b", "pass"), q("q3", "pass"), q("q3x", "pass", again="q3")]}}
        self.assertEqual(stages.tally(c), {"total": 3, "open": 0, "right": 3, "first": 2})
        self.assertEqual(self.step(c, "quiz")["text"], "Passed, 2 of 3 right the first time")
        self.assertEqual(self.step(c, "quiz")["state"], "past")
        self.assertEqual(stages.tally({"challenge": {"items": [q("web"), q("we")]}})["total"], 1)
        self.assertEqual(stages.tally({"challenge": {"items": [q("ab"), q("b")]}})["total"], 2)

    def test_a_step_without_a_record_says_nothing(self):
        for stage in ("ready", "done"):
            for s in stages.steps({"stage": stage, "pr": ["team/web#1"]}):
                self.assertEqual(s["text"], "")
                self.assertIn(s["state"], ("past", "now") if s["id"] != "quiz" else ("skipped",))  # nobody asked, so nobody passed

    def test_a_delivered_item_shows_nothing_open_but_its_questions(self):
        challenges = (None, {"items": []}, {"items": [q("q1")]}, {"items": [q("q1", "wrong")]}, {"skipped": True, "items": [q("q1")]})
        tests = ([], [{"id": "1", "do": "x"}], [{"id": "1", "do": "x", "result": "pass"}])
        for stage, ch, ts in itertools.product(("ready", "done"), challenges, tests):
            c = {"stage": stage, "pr": ["team/web#1"], "challenge": ch, "tests": ts, "turn": "others"}
            for s in stages.steps(c):
                if s["id"] == "quiz" and ch and ch["items"] and not ch["items"][0].get("verdict"):
                    self.assertEqual((s["state"], s["text"]), ("next", "1 not answered"))  # also one that was skipped before
                    continue
                self.assertNotRegex(s["text"], "[Nn]ot ")
                self.assertNotEqual(s["state"], "next")
        self.assertEqual(self.step({"stage": "ready", "challenge": {"items": [q("q1")]}}, "quiz")["text"], "1 not answered")
        self.assertEqual(self.step({"stage": "quiz", "challenge": {"items": [q("q1")]}}, "quiz")["text"], "1 not answered")

    def test_every_step_is_listed_and_the_open_one_says_how_far_it_is(self):
        c = {"stage": "test", "turn": "you", "tests": [{"id": "1", "result": "pass"}, {"id": "2"}, {"id": "3"}]}
        self.assertEqual([(s["id"], s["state"]) for s in stages.steps(c)], [("code", "past"), ("test", "now"), ("review", "next"), ("quiz", "next"), ("ready", "next")])
        self.assertEqual(self.step(c, "test")["text"], "1 of 3 tried")
        self.assertEqual(self.step({**c, "tests": [{"id": "1", "result": "pass"}, {"id": "2", "result": "fail"}]}, "test")["text"], "1 of 2 work")

    def test_nobody_checks_what_the_assistant_still_makes(self):
        c = {"stage": "code", "turn": "claude"}
        self.assertEqual([(s["id"], s["state"]) for s in stages.steps(c)][:3], [("make", "now"), ("code", "next"), ("test", "next")])
        self.assertEqual([(s["id"], s["state"]) for s in stages.steps({**c, "turn": "you"})][:2], [("code", "now"), ("test", "next")])
        self.assertEqual([s["state"] for s in stages.steps({**c, "stage": "review"})].count("now"), 1)

    def test_what_went_out_stands_at_the_last_step_while_others_have_it(self):
        c = {"stage": "review", "turn": "others", "sent": "2030-01-01", "prs": [{"ref": "team/web#1", "turn": "you", "action": "Answer the review (2 open comment threads)"}]}
        self.assertEqual([(s["id"], s["state"]) for s in stages.steps(c)], [("code", "past"), ("test", "past"), ("review", "past"), ("quiz", "skipped"), ("ready", "now")])
        self.assertEqual([s["id"] for s in stages.steps({**c, "turn": "claude"}) if s["state"] == "now"], ["review"])
        self.assertEqual(groups.waits(c)["kind"], "reply")  # not "Answer the review": that is what the user did
        self.assertEqual(groups.waits({**c, "sent": ""})["kind"], "pr")

    def test_a_routine_has_steps_only_with_work_on_it(self):
        c = {"stage": "ready", "turn": "you", "from": "Routine"}
        self.assertIsNone(stages.steps(c))
        self.assertEqual(len(stages.steps({**c, "pr": ["team/web#1"]})), 5)

    def test_not_sent_yet_only_when_something_waits_to_be_sent(self):
        look = lambda **c: (stages.label({**c, "group": groups.group(c)}) or ["", "", ""])[2]
        self.assertEqual(look(stage="action", turn="others", sent="2030-01-01"), "Waiting for reply")
        self.assertEqual(look(stage="action", turn="you", sent="2030-01-01"), "Sent")
        self.assertEqual(look(stage="code", turn="claude", sent="2030-01-01"), "")  # the work goes on
        self.assertEqual(look(stage="action", turn="you", send={"text": "Hi"}), "Not sent yet")
        self.assertEqual(look(stage="action", turn="claude", send={"text": "Hi", "allowed": True}), "On its way")
        self.assertEqual(look(stage="code", turn="you", draft="Hi"), "Not sent yet")
        self.assertEqual(look(stage="ready", turn="others", sent="2030-01-01", about={"state": "MERGED"}), "Merged")
        self.assertEqual(look(stage="ready", turn="others", prs=[{"draft": True}]), "Draft")
        for stage, turn in itertools.product(("code", "test", "review", "quiz", "ready", "action"), ("you", "claude", "others")):
            self.assertEqual(look(stage=stage, turn=turn), "")
        self.assertEqual(look(stage="done", send={"text": "Hi"}), "Done")
        self.assertEqual(look(stage="done", skipped=True, sent="2030-01-01"), "Skipped")

    def test_without_the_challenge_nothing_of_it_is_said_and_no_item_is_stuck(self):
        asked = {"items": [q("q1", "pass"), q("q2")]}
        with mock.patch.dict(config.CFG, {"modules": {"challenge": {"on": False}}}):
            for stage in ("code", "test", "review", "ready", "done"):
                c = {"stage": stage, "pr": ["team/web#1"], "challenge": asked}
                self.assertEqual([s["id"] for s in stages.steps(c)], ["code", "test", "review", "ready"])
                self.assertEqual(stages.tally(c), {"total": 0, "open": 0, "right": 0, "first": 0})
            here = {"stage": "quiz", "turn": "you", "challenge": asked}  # it came here before the module was turned off
            self.assertEqual([(s["id"], s["state"], s["text"]) for s in stages.steps(here)][2:], [("review", "past", ""), ("quiz", "now", ""), ("ready", "next", "")])
            self.assertEqual([(s["id"], s["state"]) for s in stages.steps({**here, "stage": "ready"})][2:], [("review", "past"), ("ready", "now")])
            own = [["read", "Read it"], ["quiz", "Questions"], ["ready", "Finish"]]
            self.assertEqual([s["id"] for s in stages.steps({"stage": "ready"}, own)], ["read", "ready"])
        self.assertEqual(stages.tally(here)["total"], 2)  # nothing was lost
        self.assertEqual(self.step({**here, "stage": "ready"}, "quiz")["text"], "1 not answered")


if __name__ == "__main__":
    unittest.main()
