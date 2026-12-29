import datetime
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import home  # noqa: E402, F401
import chats  # noqa: E402
import config  # noqa: E402
import history  # noqa: E402


def line(at, text, by="you", kind="note", **more):
    return {"at": f"2020-01-{at}+00:00", "by": by, "kind": kind, "text": text, **more}


class Chats(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        for target, name, value in ((config, "STATE", self.dir), (history, "DIR", self.dir / "history")):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def write(self, path, *lines):
        path = self.dir / path
        path.parent.mkdir(exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write("".join(json.dumps(x) + "\n" for x in lines))
        return path

    def chat(self, *lines):
        return self.write("history/chat.jsonl", *lines)

    def test_nothing_stored(self):
        self.assertEqual(chats.sessions(), [])

    def test_grouped_newest_first_and_a_late_answer_stays(self):
        self.chat(line("01T09:00:00", "Plan the week\nmore"), line("01T20:00:00", "Done", by="agent", kind="replied"),
                  line("02T09:00:00", "x" * 100))
        new, old = chats.sessions()
        self.assertEqual((old["topic"], old["count"], old["at"]), ("Plan the week", 2, "2020-01-01T09:00:00+00:00"))
        self.assertEqual((len(new["topic"]), new["open"]), (chats.TOPIC, False))
        self.assertEqual([x["text"] for x in chats.read(old["id"])], ["Plan the week\nmore", "Done"])

    def test_import_reads_archive_and_leaves_originals(self):
        archived = self.write("archive/history-chat.jsonl", line("01T09:00:00", "old"))
        current = self.chat(line("01T09:05:00", "newer"))
        before = archived.read_bytes(), current.read_bytes()
        self.assertEqual(chats.sync(), 2)
        self.assertEqual(chats.sync(), 0)
        self.assertEqual((archived.read_bytes(), current.read_bytes()), before)
        self.assertEqual([s["count"] for s in chats.sessions()], [2])

    def test_later_messages_are_added_and_stay_when_the_history_is_gone(self):
        current = self.chat(line("01T09:00:00", "one"))
        chats.sync()
        self.chat(line("01T09:01:00", "two"), line("01T09:01:00", "two"))
        self.assertEqual(chats.sync(), 2)
        current.unlink()
        [session] = chats.sessions()
        self.assertEqual(session["count"], 3)

    def test_seen_and_broken_lines_are_left_out(self):
        current = self.chat(line("01T09:00:00", "hi"), line("01T09:01:00", "Read the answer", kind="seen"))
        with current.open("a") as f:
            f.write('{"at": "2020')
        self.assertEqual(chats.sessions()[0]["count"], 1)

    def test_recent_session_is_open(self):
        at = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
        self.chat({"at": at, "by": "you", "kind": "note", "text": "now"})
        self.assertTrue(chats.sessions()[0]["open"])

    def test_two_sessions_of_one_second_get_their_own_id(self):
        first = chats._new_file(line("01T09:00:00", "a"))
        self.write(f"chats/{first.name}", line("01T09:00:00", "a"))
        self.assertEqual(chats._new_file(line("01T09:00:00", "b")).stem, f"{first.stem}-2")

    def test_a_message_goes_to_the_chat_it_was_written_in(self):
        old, new = chats._new_file(line("01T09:00:00", "")).stem, chats._new_file(line("01T10:00:00", "")).stem
        self.chat(line("01T09:00:00", "one"), line("01T10:00:00", "two", chat=new), line("02T10:00:00", "one more", chat=old),
                  line("02T10:01:00", "to two", by="agent", kind="replied", chat=new), line("02T10:02:00", "from the terminal", kind="said"))
        texts = lambda i: [x["text"] for x in chats.read(i)]
        self.assertEqual(texts(new), ["two", "to two", "from the terminal"])
        self.assertEqual(texts(old), ["one", "one more"])
        self.assertEqual(chats.sync(), 0)
        self.assertEqual(chats.sessions()[0]["id"], new)  # the one used last comes first
        self.assertEqual(chats.before(new, n=1), ["you: from the terminal"])

    def test_a_link_is_no_part_of_the_title(self):
        self.assertEqual([chats._topic([line("01T09:00:00", t)]) for t in ("https://example.com/#a explain this", "https://example.com/a")], ["explain this", "https://example.com/a"])

    def test_where_a_message_goes(self):
        now = datetime.datetime.now().astimezone()
        self.chat(line("01T09:00:00", "old"), {"at": now.isoformat(timespec="seconds"), "by": "you", "kind": "note", "text": "now"})
        [open_, old] = [s["id"] for s in chats.sessions()]
        at = (now + datetime.timedelta(minutes=1)).isoformat(timespec="seconds")
        self.assertEqual((chats.place("", at), chats.place(old, at)), ((open_, False), (old, False)))
        id_, fresh = chats.place("new", at)
        self.assertTrue(fresh and id_ not in (open_, old))
        for bad in ("20000101-000000", "../history/chat"):
            self.assertRaises(ValueError, chats.place, bad, at)

    def test_unknown_or_unsafe_id(self):
        self.chat(line("01T09:00:00", "hi"))
        self.assertEqual(chats.read("../history/chat"), [])
        self.assertEqual(chats.read("20000101-000000"), [])


if __name__ == "__main__":
    unittest.main()
