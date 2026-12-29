import datetime
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import home  # noqa: E402, F401
import board  # noqa: E402
import config  # noqa: E402
import history  # noqa: E402
import practice  # noqa: E402
import tidy  # noqa: E402

OLD = "2020-01-01T10:00:00+00:00"


class Tidy(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        for target, name, value in ((config, "STATE", self.dir), (board, "SD", self.dir), (history, "DIR", self.dir / "history"),
                                    (practice, "PAST", self.dir / "practice" / "past.json"), (practice, "FILE", self.dir / "practice" / "cards.json"),
                                    (config, "CFG", {"daily": {"today": "今日"}})):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        (self.dir / "practice").mkdir()

    def put(self, key, **fields):
        (self.dir / f"{key}.json").write_text(json.dumps({"key": key, "title": "題", "updated": OLD, **fields}))

    def read(self, path):
        return json.loads((self.dir / path).read_text())

    def test_replaced_round_is_archived_and_not_shown_again(self):
        self.put("practice", kind="practice", round="new", stage="quiz")
        q = {"from": "practice", "id": "q1", "title": "", "at": OLD}
        rows = {"a": {**q, "round": "old", "question": "free text", "verdict": "wrong"},
                "b": {**q, "round": "old", "question": "answered", "verdict": "pass", "choices": ["x"]},
                "c": {**q, "round": "new", "question": "current"}}
        practice.PAST.write_text(json.dumps(rows))
        practice.FILE.write_text(json.dumps({"1": {"question": "free text", "area": "a", "topic": "", "from": "practice"}}))
        tidy.run()
        self.assertEqual(sorted(self.read("practice/past.json")), ["b", "c"])
        self.assertEqual(list(self.read("archive/practice-past.json")), ["a"])
        self.assertNotIn("free text", [x["question"] for x in practice.past()])

    def test_earlier_note_and_done_item_are_closed_with_the_old_values_kept(self):
        self.put("note", note=True, due="2020-01-01", stage="ready", turn="you")
        self.put("done", stage="done", turn="you", now="working")
        self.put("today", note=True, due=datetime.date.today().isoformat(), stage="ready", turn="you")
        tidy.run()
        self.assertEqual(self.read("note.json")["stage"], "done")
        self.assertEqual(self.read("done.json")["turn"], "done")
        self.assertNotIn("now", self.read("done.json"))
        self.assertEqual(self.read("today.json")["stage"], "ready")
        self.assertIn("working", (self.dir / "archive" / "tidy.jsonl").read_text())
        self.assertEqual(tidy.run(), [])

    def test_long_history_and_old_notes_move_to_the_archive(self):
        for folder in ("history", "hunt"):
            (self.dir / folder).mkdir()
        (self.dir / "history" / "a.jsonl").write_text("".join(f"{n}\n" for n in range(tidy.HISTORY + 2)))
        for name in ("raw-x.md", "ledger.md"):
            (self.dir / "hunt" / name).write_text("x")
            os.utime(self.dir / "hunt" / name, (0, 0))
        tidy.run()
        self.assertEqual(len((self.dir / "history" / "a.jsonl").read_text().splitlines()), tidy.HISTORY)
        self.assertEqual((self.dir / "archive" / "history-a.jsonl").read_text(), "0\n1\n")
        self.assertTrue((self.dir / "archive" / "hunt" / "raw-x.md").exists())
        self.assertTrue((self.dir / "hunt" / "ledger.md").exists())

    def test_asks_once_a_day_and_only_with_a_reason(self):
        self.assertFalse(tidy.start())
        self.put("a", stage="code", turn="claude", title="English")
        self.assertEqual(len(tidy.check()), 2)
        self.assertTrue(tidy.start())
        self.assertFalse(tidy.start())


if __name__ == "__main__":
    unittest.main()
