"""Which list a task belongs to: groups.py."""
import datetime
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import groups  # noqa: E402

DAY = (datetime.datetime.now().astimezone() + datetime.timedelta(days=5)).isoformat()

NOW = datetime.datetime.now().astimezone().isoformat()


class Groups(unittest.TestCase):
    def test_group(self):
        for want, c in [
            ("you", {"stage": "code", "turn": "you"}),
            ("claude", {"stage": "code", "turn": "claude"}),
            ("others", {"stage": "ready", "turn": "others", "waits_for": "Mai"}),
            ("others", {"stage": "ready", "turn": "others", "waits_for": "Mai", "hold": True}),
            ("you", {"stage": "test", "turn": "others", "waits_for": "Mai"}),  # the user's test comes first
            ("others", {"stage": "test", "turn": "others", "waits_for": "Mai", "tests": [{"id": "1", "result": "pass"}]}),
            ("you", {"stage": "ready", "turn": "others", "waits_for": "Mai", "send": {"text": "x"}}),  # and so does a yes
            ("others", {"stage": "ready", "turn": "others", "waits_for": "Mai", "send": {"text": "x", "allowed": True}}),
            ("you", {"stage": "ready", "turn": "claude", "todo": [{"id": "1", "text": "Pay"}]}),
            ("claude", {"stage": "ready", "turn": "claude", "todo": [{"id": "1", "text": "You could also pay", "optional": True}]}),
            ("later", {"stage": "code", "turn": "you", "later": DAY}),
            ("later", {"stage": "code", "turn": "others", "hold": True}),
            ("you", {"stage": "code", "turn": "you", "later": "2020-01-01T08:00:00+00:00"}),
            ("fyi", {"stage": "action", "turn": "others", "fyi": True}),
            ("lead", {"stage": "candidate", "turn": "you"}),
            ("candidate", {"stage": "candidate", "turn": "you", "mine": True}),
            ("candidate", {"stage": "candidate", "turn": "you", "worth": {"verdict": "yes", "at": NOW}}),
            ("lead", {"stage": "candidate", "turn": "you", "worth": {"verdict": "yes", "at": "2020-01-01T08:00:00+00:00"}}),
            ("lead", {"stage": "candidate", "turn": "you", "worth": {"verdict": "unknown", "at": NOW}}),
            ("dropped", {"stage": "done", "turn": "done", "dropped": True}),
            ("done", {"stage": "done", "turn": "done", "later": DAY}),
            ("skipped", {"stage": "done", "turn": "done", "skipped": True}),
        ]:
            with self.subTest(c=c):
                self.assertEqual(groups.group(c), want)
                self.assertIn(want, groups.ORDER)

    def test_waiting_needs_a_name(self):
        self.assertTrue(groups.unclear({"stage": "ready"}, {"turn": "others"}))
        for k in ("waits_for", "after", "pr", "later", "fyi", "sent"):
            self.assertEqual(groups.unclear({"stage": "ready", k: "x"}, {"turn": "others"}), "")
        self.assertEqual(groups.unclear({"stage": "ready"}, {"action": "x"}), "")
        self.assertEqual(groups.waits({"waits_for": "Mai", "after": ["a/b#1"]}), {"kind": "who", "text": "Mai"})
        self.assertEqual(groups.waits({"after": ["a/b#1", "a/b#2"]}), {"kind": "after", "text": "a/b#1, a/b#2"})


if __name__ == "__main__":
    unittest.main()
