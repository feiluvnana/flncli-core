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
import tidy  # noqa: E402

OLD = "2020-01-01T10:00:00+00:00"


class Tidy(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        for target, name, value in ((config, "STATE", self.dir), (board, "SD", self.dir), (history, "DIR", self.dir / "history"),
                                    (config, "CFG", {"daily": {"today": "今日"}})):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        (self.dir / "practice").mkdir()

    def put(self, key, **fields):
        (self.dir / f"{key}.json").write_text(json.dumps({"key": key, "title": "題", "updated": OLD, **fields}))

    def read(self, path):
        return json.loads((self.dir / path).read_text())

    def test_the_old_practice_is_moved_to_the_archive_and_never_over_older_files(self):
        self.put("practice", kind="practice", stage="quiz", challenge={"items": [{"id": "q1", "question": "Why?"}]})
        (self.dir / "practice" / "past.json").write_text('{"a": 1}')
        (self.dir / "archive" / "practice").mkdir(parents=True)
        (self.dir / "archive" / "practice" / "past.json").write_text('{"older": 1}')
        self.assertIn("2 files of the old practice archived", tidy.run())
        self.assertFalse((self.dir / "practice.json").exists() or (self.dir / "practice" / "past.json").exists())
        self.assertEqual(self.read("archive/practice/practice.json")["challenge"]["items"][0]["question"], "Why?")
        self.assertEqual((self.read("archive/practice/past.json"), self.read("archive/practice/past-2.json")), ({"older": 1}, {"a": 1}))
        self.assertEqual(tidy.run(), [])

    def test_questions_without_a_text_are_repaired_or_archived(self):
        (self.dir / "practice" / "cards.json").write_text(json.dumps({"1": {"question": "Who pays?", "why": "The shop does", "topic": "Fees", "from": "T-1"}}))
        self.put("T-1", stage="quiz", turn="you", challenge={"items": [{"id": "q1", "topic": "Fees", "verdict": "partial"}, {"id": "q2", "topic": "Lost"}]})
        tidy.run()
        self.assertEqual([q["question"] for q in self.read("T-1.json")["challenge"]["items"]], ["Who pays?"])
        self.assertIn("Lost", (self.dir / "archive" / "tidy.jsonl").read_text())

    def test_a_question_that_nobody_can_answer_is_archived(self):
        good = {"id": "q2", "question": "Who pays?", "choices": ["The shop", "Ana"], "right": "The shop"}
        told = {"id": "q3", "question": "Why?", "verdict": "pass", "answers": [{"at": "2030-01-01T10:00", "text": "Because"}]}
        self.put("T-1", stage="ready", turn="others", challenge={"total": 3, "items": [{"id": "q1", "question": "Choose one", "verdict": "partial"}, good, told]})
        tidy.run()
        self.assertEqual(self.read("T-1.json")["challenge"], {"total": 2, "items": [good, told]})
        self.assertIn("Choose one", (self.dir / "archive" / "tidy.jsonl").read_text())
        self.assertEqual(tidy.run(), [])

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

    def test_a_finished_item_loses_its_send_and_an_open_one_without_do_is_listed(self):
        self.put("done", stage="done", turn="done", send={"do": "Reply", "to": "Ana", "text": "Never sent"})
        self.put("open", stage="ready", turn="you", updated=board.now(), send={"to": "Ana", "text": "Hello"})
        self.put("good", stage="ready", turn="you", updated=board.now(), send={"do": "Reply", "to": "Ana", "text": "Hello"})
        tidy.run()
        self.assertNotIn("send", self.read("done.json"))
        self.assertIn("Never sent", (self.dir / "archive" / "tidy.jsonl").read_text())
        self.assertEqual(self.read("open.json")["send"]["text"], "Hello")
        self.assertEqual([x.split(":")[0] for x in tidy.check()], ["open"])

    def test_old_practice_files_in_the_archive_move_and_finished_items_stay(self):
        (self.dir / "archive" / "practice").mkdir(parents=True)
        for name, data in (("practice-cards", {"1": {"question": "Who pays?"}}), ("practice-past", {"a": 1}), ("practice", {"key": "practice", "stage": "done"}), ("practice-talk", {"key": "practice-talk", "stage": "done"})):
            (self.dir / "archive" / f"{name}.json").write_text(json.dumps(data))
        (self.dir / "archive" / "practice" / "practice-past.json").write_text('{"older": 1}')
        self.assertIn("3 files of the old practice archived", tidy.run())
        self.assertEqual([p.name for p in (self.dir / "archive").glob("*.json")], ["practice-talk.json"])
        self.assertEqual((self.read("archive/practice/practice-past.json"), self.read("archive/practice/practice-past-2.json")), ({"older": 1}, {"a": 1}))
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

    def test_work_nobody_took_does_not_end_the_waiting(self):
        self.put("T-32", stage="review", turn="others", title="Export the list", action="Wait for Mai", pr=["me/shop#32"])
        self.put("idea-32", stage="candidate", turn="you", title="One old line in the docs", action="Fix it", url="https://github.com/me/shop/pull/32")
        self.assertEqual(tidy.run(), ["idea-32: merged into T-32, the same work"])
        kept = self.read("T-32.json")
        self.assertEqual((kept["turn"], kept["action"], kept["signals"][0]["title"]), ("others", "Wait for Mai", "One old line in the docs"))

    def test_asks_once_a_day_and_only_with_a_reason(self):
        self.assertFalse(tidy.start())
        self.put("a", stage="code", turn="claude", title="English")
        self.assertEqual(len(tidy.check()), 2)
        self.assertTrue(tidy.start())
        self.assertFalse(tidy.start())

    def test_off_asks_nothing_but_the_rules_still_run(self):
        self.put("a", stage="code", turn="claude", title="English")
        self.put("done", stage="done", turn="you")
        for off in ({"tidy": False}, {"modules": {"tidy": {"on": False}}}):
            with mock.patch.dict(config.CFG, off):
                self.assertFalse(tidy.start())
        with mock.patch.dict(config.CFG, {"modules": {"tidy": {"on": False}}}):
            self.assertEqual(tidy.run(), ["done: closed or cleared turn"])
        self.assertTrue(tidy.start())

    def test_without_the_daily_note_its_lines_are_not_checked(self):
        self.put("a", stage="code", turn="claude", title="English")
        with mock.patch.dict(config.CFG, {"modules": {"daily": {"on": False}}}):
            self.assertEqual(len(tidy.check()), 1)


if __name__ == "__main__":
    unittest.main()
