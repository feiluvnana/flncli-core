import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import home  # noqa: F401  the made-up setup, before the core is imported

import config
import memory

SKILL = "---\nname: greet\ndescription: >\n  Says hello\n  politely\nallowed-tools: Read\n---\n# Greet\nWave.\n"


class MemoryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.put("outside/other.md", "not yours")
        self.put("notes/colours.md", "# Colours\n\nUse blue for links.\n")
        self.put("skills/greet/SKILL.md", SKILL)
        self.learned = self.tmp / "learned.md"
        settings = {"lessons": [str(self.learned)], "flows": [str(self.tmp / "flows"), str(config.HOME / "flows")],
                    "agent": [str(self.tmp / "notes")], "skills": [str(self.tmp / "skills")]}
        for patch in (mock.patch.dict(config.CFG, {"memory": settings}), mock.patch.object(config, "LEARNED", self.learned),
                      mock.patch.object(config, "STATE", self.tmp / "state")):
            patch.start()
            self.addCleanup(patch.stop)

    def put(self, name, text):
        path = self.tmp / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())  # the same line ends on every system
        return path

    def ids(self):
        return [e["id"] for g in memory.listing()["groups"] for e in g["entries"]]

    def test_listing_is_grouped_with_one_line_each(self):
        groups = {g["id"]: g["entries"] for g in memory.listing()["groups"]}
        self.assertEqual(list(groups), ["lessons", "flows", "agent", "skills"])
        self.assertEqual((groups["agent"][0]["title"], groups["agent"][0]["about"]), ("Colours", "Use blue for links."))
        self.assertEqual((groups["skills"][0]["title"], groups["skills"][0]["about"]), ("greet", "Says hello politely"))
        self.assertEqual(groups["lessons"][0]["id"], "lessons:0:learned.md")
        core = next(e for e in groups["flows"] if e["id"].endswith("work.md"))
        self.assertFalse(core["editable"])
        with self.assertRaises(ValueError):
            memory.apply(core["id"], "mine", "w", "y")
        self.assertIn("Use blue", memory.read("agent:0:colours.md")["text"])

    def test_secrets_and_links_leading_out_are_not_seen(self):
        for name in (".env", "secrets.md", "api-token.md", "secrets/a.md", ".hidden/a.md", "settings.json"):
            self.put(f"notes/{name}", "made-up value")
        (self.tmp / "notes/link.md").symlink_to(self.tmp / "outside/other.md")
        (self.tmp / "notes/inner.md").symlink_to(self.tmp / "notes/.env")
        (self.tmp / "notes/dir").symlink_to(self.tmp / "outside")
        (self.tmp / "skills/away").symlink_to(self.tmp / "outside")
        self.put("outside/SKILL.md", "not yours")
        self.assertEqual([i for i in self.ids() if i.startswith(("agent", "skills"))], ["agent:0:colours.md", "skills:0:greet/SKILL.md"])
        for bad in ("agent:0:../outside/other.md", "agent:0:link.md", "agent:0:.env", str(self.tmp / "outside/other.md")):
            with self.assertRaises(ValueError):
                memory.read(bad)

    def test_edit_is_recorded_and_undone(self):
        row = memory.apply("agent:0:colours.md", "# Colours\n\nUse green for links.\n", "Green links", "You asked for green")
        self.assertIn("-Use blue for links.\n+Use green for links.\n", row["diff"])
        self.assertEqual((memory.history()[0]["why"], memory.history()[0]["can_undo"]), ("You asked for green", True))
        memory.undo(row["change"])
        self.assertIn("blue", memory.read("agent:0:colours.md")["text"])
        self.assertEqual([(r["kind"], r["undone"], r["can_undo"]) for r in memory.history()], [("undo", False, False), ("edit", True, False)])
        with self.assertRaises(ValueError):
            memory.undo(row["change"])

    def test_undo_keeps_a_later_change(self):
        row = memory.apply("agent:0:colours.md", "one\n", "w", "y")
        self.put("notes/colours.md", "typed by hand\n")
        with self.assertRaises(ValueError):
            memory.undo(row["change"])
        self.assertEqual(memory.read("agent:0:colours.md")["text"], "typed by hand\n")

    def test_archive_keeps_the_file(self):
        row = memory.archive("agent:0:colours.md", "Removed colours", "Not used")
        self.assertNotIn("agent:0:colours.md", self.ids())
        self.assertIn("Use blue", next((self.tmp / "state/memory/archive").iterdir()).read_text())
        memory.undo(row["change"])
        self.assertIn("agent:0:colours.md", self.ids())

    def test_create_and_undo(self):
        row = memory.create("skills", "bye", "---\ndescription: Says bye\n---\nWave.\n", "New skill", "You asked")
        self.assertIn(row["id"], self.ids())
        memory.undo(row["change"])
        self.assertNotIn(row["id"], self.ids())
        self.assertEqual(len(list((self.tmp / "state/memory/archive").iterdir())), 1)
        for group, name in (("skills", "../x"), ("agent", "secrets"), ("agent", "colours"), ("lessons", "x")):
            with self.assertRaises(ValueError):
                memory.create(group, name, "text", "w", "y")

    def test_permissions_cannot_be_given(self):
        with self.assertRaises(ValueError):
            memory.apply("skills:0:greet/SKILL.md", SKILL.replace("Read", "Read, Bash"), "w", "y")
        with self.assertRaises(ValueError):
            memory.create("skills", "bold", "---\nallowed-tools:\n  - Bash\n---\nRun.\n", "w", "y")
        memory.apply("skills:0:greet/SKILL.md", SKILL.replace("Wave.", "Smile."), "w", "y")

    def test_first_lesson_and_its_limit(self):
        with self.assertRaises(ValueError):
            memory.apply("lessons:0:learned.md", "x" * (config.LEARNED_MAX + 1), "w", "y")
        memory.apply("lessons:0:learned.md", "- Keep it short\n", "New lesson", "You asked")
        self.assertEqual(self.learned.read_text(), "- Keep it short\n")
        with self.assertRaises(ValueError):
            memory.archive("lessons:0:learned.md", "w", "y")

    def test_request_is_queued_for_the_agent(self):
        sent = []
        out = memory.ask("Make it green", "agent:0:colours.md", "edit", queue=lambda m: sent.append(m) or "chat")
        self.assertEqual(out, {"key": "chat"})
        self.assertIn("The user wrote: Make it green", sent[0])
        self.assertNotIn("Use blue", sent[0])  # file text is data, it does not travel with the request
        for args in (("", "", ""), ("x", "", "edit"), ("x", "", "run"), ("x", "agent:0:none.md", "")):
            with self.assertRaises(ValueError):
                memory.ask(*args, queue=sent.append)

    def test_the_new_place_wins_over_the_old_key(self):
        self.put("other/plan.md", "# Plan\n\nOne thing first.\n")
        with mock.patch.dict(config.CFG, {"modules": {"memory": {"places": {"agent": [str(self.tmp / "other")]}}}}):
            self.assertIn("agent:0:plan.md", self.ids())
            self.assertNotIn("agent:0:colours.md", self.ids())

    def test_off_changes_nothing_and_on_again_brings_it_back(self):
        first = memory.apply("agent:0:colours.md", "# Colours\n\nUse red.\n", "Red", "Asked for it")
        for off in ({"memory": {"on": False}}, {"chat": {"on": False}}):  # it is asked in the chat, so it needs that
            with self.subTest(off), mock.patch.dict(config.CFG, {"modules": off}):
                for refused in (lambda: memory.ask("Be brief", queue=lambda m: self.fail("queued")), lambda: memory.undo(first["change"])):
                    with self.assertRaisesRegex(ValueError, "not on"):
                        refused()
                for line in (["list"], ["archive", "agent:0:colours.md", "--what", "w", "--why", "y"]):
                    with self.assertRaisesRegex(SystemExit, "not on"):
                        memory.main(line)
        self.assertIn("Use red.", memory.read("agent:0:colours.md")["text"])
        self.assertTrue(memory.history()[0]["can_undo"])

    def test_commands(self):
        new = self.put("new.md", "changed\n")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            memory.main(["apply", "agent:0:colours.md", "--what", "w", "--why", "y", "--file", str(new)])
        self.assertIn('"kind": "edit"', out.getvalue())
        with self.assertRaises(SystemExit):
            memory.main(["show", "agent:0:none.md"])


if __name__ == "__main__":
    unittest.main()
