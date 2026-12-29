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

    def test_questions_without_a_text_are_repaired_or_archived(self):
        row = {"from": "T-1", "round": "", "title": "A", "at": OLD, "verdict": "partial"}
        practice.PAST.write_text(json.dumps({"a": {**row, "id": "q1", "topic": "Fees"}, "b": {**row, "id": "q2", "topic": "Lost"}}))
        practice.FILE.write_text(json.dumps({"1": {"question": "Who pays?", "area": "Cart", "topic": "Fees", "from": "T-1", "due": "2099-01-01", "asked": 1, "missed": 1}}))
        self.put("T-1", stage="quiz", turn="you", challenge={"total": 2, "items": [{"id": "q1", "topic": "Fees", "verdict": "partial"}, {"id": "q2", "topic": "Lost"}]})
        tidy.run()
        self.assertEqual({i: q["question"] for i, q in self.read("practice/past.json").items()}, {"a": "Who pays?"})
        self.assertEqual(list(self.read("archive/practice-past.json")), ["b"])
        c = self.read("T-1.json")["challenge"]
        self.assertEqual((c["total"], [q["question"] for q in c["items"]]), (1, ["Who pays?"]))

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

    def test_two_items_about_the_same_work_become_one(self):
        self.put("T-31", stage="action", turn="others", title="Export the list", url="https://tracker.example.com/T-31", since="2030-01-01T09:00:00+09:00")
        self.put("ask-31", stage="action", turn="you", title="Please look at T-31", summary="The export fails", url="https://tracker.example.com/T-31", since="2030-01-02T09:00:00+09:00", **{"from": "Slack"})
        self.put("said-31", stage="action", turn="you", title="Same", url="https://tracker.example.com/T-31", seq=1, inbox=[{"seq": 1, "type": "note", "text": "wait"}])
        (self.dir / "history").mkdir()
        (self.dir / "history" / "ask-31.jsonl").write_text('{"at": "2", "kind": "did", "what": "Read the thread"}\n')
        (self.dir / "history" / "T-31.jsonl").write_text('{"at": "3", "kind": "said"}\n')
        with mock.patch("history.DIR", self.dir / "history"):
            self.assertEqual(tidy.run(), ["ask-31: merged into T-31, the same work"])
            self.assertEqual(tidy.run(), [])
        kept = self.read("T-31.json")
        self.assertEqual((kept["turn"], kept["summary"], kept["signals"][0]["title"]), ("you", "The export fails", "Please look at T-31"))
        self.assertFalse((self.dir / "ask-31.json").exists())
        self.assertTrue((self.dir / "said-31.json").exists())  # the user just wrote there
        self.assertEqual(json.loads(next((self.dir / "archive" / "items").glob("ask-31-*[0-9].json")).read_text())["summary"], "The export fails")
        self.assertIn("Read the thread", (self.dir / "history" / "T-31.jsonl").read_text().splitlines()[0])

    def test_asks_once_a_day_and_only_with_a_reason(self):
        self.assertFalse(tidy.start())
        self.put("a", stage="code", turn="claude", title="English")
        self.assertEqual(len(tidy.check()), 2)
        self.assertTrue(tidy.start())
        self.assertFalse(tidy.start())


if __name__ == "__main__":
    unittest.main()
