"""Changing flncli from the chat: what is done at once, what waits for a click, and that nothing goes round the click."""
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import home  # noqa: F401  the made-up setup, before the core is imported

import board
import change
import config
import loader
import memory
import routine
import system
import workflows
from test_page_modules import ALL, Texts, english, run

TOOL = {"title": "Plants", "about": "Counts plants.", "settings": {"pots": {"type": "number", "min": 0, "max": 9, "label": "Pots", "default": 1}}}
NOTE = {"at": "weekdays 10:00", "title": "Post the note"}


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "home"
        (self.root / "work").mkdir(parents=True)
        self.file = self.root / config.NAME
        for p in (mock.patch.object(config, "ROOT", self.root), mock.patch.object(config, "STATE", self.root / "state"), mock.patch.object(config, "LEARNED", self.root / "learned.md"),
                  mock.patch.object(config, "WORK", self.root / "work"), mock.patch.object(loader, "FILE", self.file), mock.patch.object(loader, "OWN", self.root / "modules"), mock.patch.dict(config.CFG),
                  mock.patch.object(config, "_mod", None), mock.patch.object(config, "_at", None)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(loader.refresh)
        config.CFG.clear()
        self.save({"_note": "mine", "settings": {"github_on": False}, "work_dir": "work"})

    def save(self, cfg):
        self.file.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        config.CFG.clear()
        config.CFG.update(cfg)
        loader.refresh()

    def cfg(self):
        return json.loads(self.file.read_text(encoding="utf-8"))

    def put(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())
        return path

    def text(self, name):
        return (self.root / name).read_bytes().decode()

    def set(self, path, value=None, **how):
        return change.make([{"path": path, **(how or {"value": value})}], "Because")

    def write(self, name, text):
        return change.make([{"file": name, "text": text}], "Because")

    def waits(self, got, *runs):
        """It is kept for the click, and nothing on the disk changed."""
        self.assertIn("waiting", got)
        shown = next(x for x in change.waiting() if x["id"] == got["waiting"])
        self.assertLessEqual(set(runs), {x["name"] for x in shown["runs"]})
        return shown

    def refused(self, words, f, *a, **k):
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file() and "state" not in p.parts}
        with self.assertRaisesRegex(ValueError, words):
            f(*a, **k)
        self.assertEqual({p: p.read_bytes() for p in self.root.rglob("*") if p.is_file() and "state" not in p.parts}, before)
        self.assertEqual(change.waiting(), [])


class Values(Case):
    def test_a_setting_is_saved_and_used_at_once(self):
        got = self.set("hours.from", 10)
        self.assertEqual((loader.setting("hours.from"), self.cfg()["modules"], got["what"]), (10, {"hours": {"from": 10}}, "hours.from: 9 → 10"))
        self.assertEqual((self.cfg()["_note"], got["restart"]), ("mine", []))  # what flncli does not know stays
        for path in ("quiet_from", "settings.quiet_from", "modules.notify.quiet_from"):  # an old name leads to the place that counts
            change.undo([self.set(path, 20)["change"]])
            self.assertNotIn("notify", self.cfg().get("modules", {}))
        self.set("notify", False)
        self.assertEqual((loader.on("notify"), self.cfg()["modules"]["notify"]), (False, {"on": False}))
        self.set("check_seconds", "120")
        self.assertEqual(self.cfg()["settings"], {"github_on": False, "check_seconds": 120})

    def test_words_of_the_command_line(self):
        for path, word, value in (("daily.on", "no", False), ("hours.to", "17", 17), ("hours.days", "mon, tue", ["mon", "tue"]), ("languages", "English,Vietnamese", ["English", "Vietnamese"]), ("pickup", "Mostly 5", "Mostly 5"),
                                  ("limits.code_lines", "300", 300), ("limits", '{"open_days": 3}', {"open_days": 3}), ("reminder", "null", None)):
            with self.subTest(path):
                if value is None:
                    self.set(path, "x")
                self.set(path, word)
                unit, rest = change._where(path)
                v = change._raw(self.cfg(), unit)
                self.assertEqual(change.NONE if value is None else value, v[rest[0]] if rest else v)

    def test_a_wrong_value_says_what_is_allowed_and_changes_nothing(self):
        for path, value, words in (("hours.from", 99, "from 0 to 23"), ("hours.from", "nine", "whole number"), ("hours.days", ["monday"], "one of: mon, tue"), ("hours.days_off", ["2030-13-01"], "not a date"), ("work.on", False, "always on"),
                                   ("agent", "nobody", "installed"), ("interface", "xx", "the page speaks: en"), ("limits.lines", 3, "code_lines"), ("models.issue", "huge", "small, normal or strong"), ("lessons", "gone.md", "Write that .md file first"),
                                   ("flows.essays", {"name": "E"}, 'needs a "file"'), ("flows.essays", {"file": "flows/e.md"}, "not there"), ("commands.x", "ls -l", "list of texts"), ("state_dir", "else", "Only by hand"),
                                   ("hour.from", 9, "Did you mean .*hours.from"), ("modules", {"x": {"on": True}}, "which setting"), ("modules.nothing.on", True, "no tool nothing"), ("hours.from", None, "nothing to take out"), ("pickup", "a\nb", "one line"),
                                   ("pickup", "x" * 1001, "at most 1000"), ("work.checklists", {"app": ["x" * 60_000]}, "too long"), ("pickup", "ghp_" + "a" * 36, "password or key"), ("pickup", "a\u202eb", "cannot be seen")):
            with self.subTest(path=path, value=str(value)[:40]):
                self.refused(words, self.set, path, value)
        self.refused("say why", change.make, [{"path": "hours.from", "value": 10}], " ")
        self.refused("like that already", self.set, "hours.from", 9)

    def test_entries_of_a_list(self):
        self.set("days_off", add="2030-01-01")
        self.set("hours.days_off", add="2030-02-04..2030-02-10")
        self.set("hours.days_off", remove="2030-01-01")
        self.assertEqual(loader.setting("hours.days_off"), ["2030-02-04..2030-02-10"])
        self.refused("there already", self.set, "days_off", add="2030-02-04..2030-02-10")
        self.set("routines", add=NOTE)
        self.set("routines", add='{"at": "mon 09:00", "title": "Plan the week"}')
        change.make([{"path": "routines", "entry": "post", "value": {"at": "weekdays 09:30", "within": 2}}], "x")
        self.set("routines.2.at", "tue 09:00")
        self.assertEqual(self.cfg()["routines"], [{**NOTE, "at": "weekdays 09:30", "within": 2}, {"at": "tue 09:00", "title": "Plan the week"}])
        self.assertEqual(len(routine.read()[0]), 2)
        for op, words in (({"remove": "nothing"}, "1 Post the note; 2 Plan"), ({"remove": "the"}, "more than one"), ({"add": {"at": "weekend", "title": "x"}}, "Use daily, weekdays"), ({"add": {"at": "daily"}}, "needs at and title"),
                          ({"add": {**NOTE, "color": 1}}, "no color"), ({"add": {**NOTE, "within": "2"}}, "number of hours"), ({"add": {"at": "daily 25:00", "title": "x"}}, "hour must be"), ({"add": "text"}, "JSON|needs at")):
            with self.subTest(op):
                self.refused(words, change.make, [{"path": "routines", **op}], "x")
        self.set("routines", remove="2")
        self.assertEqual(len(self.cfg()["routines"]), 1)

    def test_an_entry_that_was_wrong_before_does_not_stop_another(self):
        self.save({**self.cfg(), "routines": [{"at": "weekend", "title": "Old"}]})
        self.set("routines", add=NOTE)
        self.set("routines", remove="Old")
        self.assertEqual(self.cfg()["routines"], [NOTE])

    def test_several_at_once_are_all_or_nothing(self):
        flow = [{"path": "flows.essays", "value": {"name": "Essays", "file": "flows/essays.md"}}, {"file": "flows/essays.md", "text": "# Essays\n\nOne a week.\n"}, {"path": "hours.from", "value": 8}]
        self.refused("from 1 to 24", change.make, [*flow, {"path": "hours.to", "value": 77}], "x")
        self.assertFalse((self.root / "flows").exists())
        got = change.make(flow, "She writes essays", "A tab for essays")
        self.assertEqual((config.flows()["essays"]["name"], len(change.listing()), change.listing()[0]["what"]), ("Essays", 1, "A tab for essays"))
        self.refused("taken back at once.*flow essays", change.make, [{"file": "flows/essays.md", "text": None}], "x")  # the check afterwards
        self.assertEqual(len(change.listing()), 1)
        change.undo([got["change"]])
        self.assertEqual((set(config.flows()) & {"essays"}, (self.root / "flows/essays.md").exists(), "modules" in self.cfg()), (set(), False, False))

    def test_line_ends_and_links_stay(self):
        self.file.write_bytes(self.file.read_bytes().replace(b"\n", b"\r\n"))
        self.put("lang/vi.json", '{\r\n"A": "B"\r\n}\r\n')
        self.set("hours.from", 10)
        got = self.write("lang/vi.json", '{\n"A": "C"\n}\n')
        self.assertNotIn(b"\n", self.file.read_bytes().replace(b"\r\n", b""))
        self.assertEqual(self.text("lang/vi.json"), '{\r\n"A": "C"\r\n}\r\n')
        self.assertEqual(change.listing()[0]["diff"].count("\n-"), 1)  # one line changed, not all
        change.undo([got["change"]])
        self.assertEqual(self.text("lang/vi.json"), '{\r\n"A": "B"\r\n}\r\n')
        with mock.patch.object(system.Path, "write_text", side_effect=AssertionError("Windows would write other line ends")):
            system.save(self.root / "x.md", b"a\r\n")

    def test_a_file_that_was_broken_by_hand_is_left_alone(self):
        self.file.write_text('{ "a": 1 // mine\n}')
        self.refused("cannot be read", self.set, "hours.from", 10)
        with self.assertRaisesRegex(ValueError, "cannot be read"):
            change.undo()
        self.assertEqual(change.listing(), [])

    def test_two_chats_at_once_both_survive(self):
        code = "import sys;sys.path.insert(0, sys.argv[1]);import change\nfor n in range(6): change.make([{'path': 'days_off', 'add': f'2030-0{sys.argv[2]}-0{n + 1}'}], 'x')"
        (self.root / "state").mkdir()
        runs = [subprocess.Popen([sys.executable, "-c", code, str(home.CORE), str(n)], env={**os.environ, "FLNCLI_HOME": str(self.root)}) for n in (1, 2, 3)]
        self.assertEqual([p.wait(60) for p in runs], [0, 0, 0])
        self.assertEqual((len(self.cfg()["modules"]["hours"]["days_off"]), len(change.listing())), (18, 18))

    def test_the_overview_has_everything_the_program_reads(self):
        import re
        code = "".join(f.read_text(encoding="utf-8") for f in Path(home.CORE).glob("*.py") if f.name != "change.py")
        read = set(re.findall(r'CFG(?:\.get\(|\[)"(\w+)"', code))
        self.assertEqual(read - set(change.KEYS) - {"settings", "modules", "state_dir", "interface", "days_off"}, set())
        self.assertEqual(set(change.SETTINGS), {k for k in config.SETTINGS if k not in config.MOVED})
        self.put("flows/essays.md", "# x\n")
        self.set("routines", add=NOTE)
        page = change.setup()
        for words in ("check_seconds = 60", "hours: on | days=", "1 Post the note", "flows/essays.md"):
            self.assertIn(words, page)
        self.assertLess(len(page), 3500)
        self.assertIn("a whole number from 0 to 23", change.setup("hours.from"))
        self.assertIn("one click", change.setup("commands"))
        self.assertIn("hours.days_off", change.setup("days off"))
        for p in change._paths():
            self.assertIn("form:", change.setup(p), p)
        for m in loader.modules():
            self.assertIn("State:" if m not in config.MOVED else "form:", change.setup(m))

    def test_the_words_of_the_command_line_reach_it(self):
        def said(*argv, text=""):
            with mock.patch.object(sys, "argv", ["flncli board", *argv]), mock.patch.object(sys, "stdin", types.SimpleNamespace(isatty=lambda: False, buffer=io.BytesIO(text.encode()))), contextlib.redirect_stdout(out := io.StringIO()):
                board.main()
            return out.getvalue()
        self.assertIn("ok  hours.from: 9 → 10", said("change", "hours.from", "10", "--why", "later"))
        said("change", "routines", "--add", json.dumps(NOTE), "--why", "x")
        said("change", "routines", "--entry", "Post the note", '{"at": "daily"}', "--why", "x")
        self.assertEqual(self.cfg()["routines"][0]["at"], "daily")
        said("change", "routines", "--remove", "1", "--why", "x")
        said("change", "hours.from", "--remove", "--why", "x")
        self.assertEqual(self.cfg(), {"_note": "mine", "settings": {"github_on": False}, "work_dir": "work"})
        said("write", "flows/a.md", "--why", "x", text="# A\r\n")
        self.assertEqual(self.text("flows/a.md"), "# A\n")
        said("change", text='{"why": "both", "changes": [{"path": "hours.from", "value": 8}, {"path": "hours.to", "value": 16}]}')
        self.assertIn("why: both", said("changes"))
        self.assertIn("ok  Undid", said("undo"))
        self.assertIn("waits  ", said("change", "commands.go", '["ls"]', "--why", "x"))
        self.assertIn("Taken back before", said("undo", change.waiting()[0]["id"]))
        for bad in ('{"changes": [{"path": "a", "back": [[], [1]]}]}', '{"changes": [{"file": "a.md", "undo": "x"}]}', "[]", "{"):
            with self.assertRaises(SystemExit):
                said("change", "--why", "x", text=bad)
        said("learn", "Short answers")
        self.assertEqual((self.text("learned.md"), change.listing()[0]["what"]), ("- Short answers\n", "Remember: Short answers"))


class ByPage(Case):
    """What the user sets on the page is in the same list as what the assistant changed."""
    def save_page(self, name, **values):
        change.saved([["modules", name, k] for k in values], lambda: loader.save(name, values))

    def test_an_edit_on_the_page_is_in_the_list_and_can_be_undone(self):
        self.save_page("hours", to=18)
        row = change.listing()[0]
        self.assertEqual((row["by"], row["page"], row["can_undo"], row["set"]), ("you", True, True, [{"name": "hours.to", "before": 20, "after": 18, "usual": ["before"]}]))
        self.assertEqual(row["what"], "hours.to: 20 → 18")
        self.save_page("hours", to=18)
        self.assertEqual(len(change.listing()), 1)  # nothing changed
        change.undo([row["change"]])
        self.assertNotIn("to", self.cfg().get("modules", {}).get("hours", {}))

    def test_a_general_setting_and_a_wrong_one(self):
        change.saved([["settings", "check_seconds"]], lambda: config.save({"check_seconds": 90}))
        self.assertEqual(change.listing()[0]["set"][0]["name"], "check_seconds")
        with self.assertRaises(ValueError):
            change.saved([["settings", "check_seconds"]], lambda: config.save({"check_seconds": "x"}))
        self.assertEqual(len(change.listing()), 1)
        with mock.patch.object(memory, "_add", side_effect=OSError("full")):
            change.saved([["settings", "check_seconds"]], lambda: config.save({"check_seconds": 120}))
        self.assertEqual(config.setting("check_seconds"), 120)  # saved, although the list could not be written

    def test_a_blocked_undo_offers_the_old_value(self):
        first = self.set("hours.to", 19)["change"]
        self.save_page("hours", to=18)
        old = next(r for r in change.listing() if r["change"] == first)
        self.assertEqual((old["can_undo"], old["settable"]), (False, True))
        self.assertEqual(old["set"], [{"name": "hours.to", "before": 20, "after": 19, "usual": ["before"]}])
        with self.assertRaises(ValueError):
            change.undo([first])
        change.set_again(first)
        self.assertEqual(loader.setting("hours.to"), 20)
        rows = {r["change"]: r for r in change.listing()}
        self.assertEqual((rows[first]["undone"], rows[first]["settable"], change.listing()[0]["by"]), (True, False, "you"))
        with self.assertRaises(ValueError):
            change.set_again(first)

    def test_the_command_never_takes_back_what_the_user_set(self):
        self.set("hours.to", 19)
        self.save_page("hours", **{"from": 7})
        change.undo()
        self.assertEqual((loader.setting("hours.to"), loader.setting("hours.from")), (20, 7))
        with self.assertRaisesRegex(ValueError, "nothing to undo"):
            change.undo()

    def test_what_must_be_remembered_is_in_the_list_too(self):
        memory.learned("Be short.\n")
        memory.learned("Be short.\n")
        memory.learned("Be kind.\n")
        rows = change.listing()
        self.assertEqual([(r["by"], r["page"], r["can_undo"]) for r in rows][:1], [("you", True, True)])
        self.assertEqual(len(rows), 2)
        memory.undo(rows[0]["change"])
        self.assertEqual(self.text("learned.md"), "Be short.\n")


class Files(Case):
    def test_only_files_of_the_setup(self):
        self.put("Flows/real.md", "x")
        (self.root / "away").symlink_to(self.root.parent)
        self.put("real.md", "x")
        (self.root / "link.md").symlink_to(self.root / "real.md")
        self.put("state/x.md", "x")
        for name in ("../x.md", "/etc/x.md", "a/../../x.md", "state/x.md", "State/new.md", "state/memory/history.md", ".env", ".git/hooks/x.sh", ".claude/a.md", "flncli.json", "FLNCLI.json", "secrets.md", "api-token.json", "settings.json", "permissions.md", "link.md", "away/x.md", "work/a.py",
                     "x", "Makefile", "x.pth", "x.md.", "x.md ", "x.md:y", "start-flncli.sh", "Start flncli.command", "a/b/c/d/e/f/g.md", "", ".", "Real.md", str(self.root)):
            with self.subTest(name):
                self.refused("", self.write, name, "text")
        self.write(str(self.root / "flows2/a.md"), "text")
        self.assertEqual(self.text("flows2/a.md"), "text\n")
        self.write("lessons của tôi.md", "x")

    def test_the_text_must_be_what_it_says(self):
        for name, text, words in (("lang/vi.json", "{", "no JSON"), ("lang/vi.json", '{"a": 1}', "object of texts"), ("a.py", "def x(:", "no Python"), ("a.md", " \n", "empty"), ("a.md", "x" * 200_001, "too long"), ("learned.md", "x" * 6001, "too long"),
                                  ("a.md", "-----BEGIN RSA PRIVATE KEY-----", "password or key"), ("a.py", "x = 1 # \u202e", "cannot be seen"), ("a.sh", "ls\rrm", "cannot be seen"), ("modules/plants/module.json", '{"title": "x"}', "about are missing"), ("flows/s.md", "---\ntools: Bash\n---\nx", "permitted")):
            with self.subTest(name=name, words=words):
                self.refused(words, self.write, name, text)
        self.put("bin.md", "x").write_bytes(b"\xff\xfe")
        self.refused("UTF-8", self.write, "bin.md", "x")

    def test_new_files_that_nothing_runs_need_no_click(self):
        for name, text in (("scripts/collect.py", "print(1)\n"), ("notes.md", "x\n"), ("workflows/plan/run.py", "print(2)\n"), ("workflows/plan/workflow.json", "{}\n"), ("modules/plants/module.py", "def read():\n    return []\n"), ("modules/plants/module.json", json.dumps(TOOL))):
            self.assertIn("change", self.write(name, text), name)
        self.assertEqual(loader.state("plants")[0], "off")
        self.assertEqual(change.make([{"file": "notes.md", "text": None}], "x")["what"], "notes.md: removed, kept in the archive")
        self.assertEqual(len(list((self.root / "state/memory/archive").iterdir())), 1)
        change.undo()
        self.assertEqual(self.text("notes.md"), "x\n")

    def test_undo_of_a_file(self):
        self.put("flows/a.md", "one\n")
        a, b = self.write("flows/a.md", "two"), self.write("flows/a.md", "three")
        self.assertIn("changed again", next(x for x in change.listing() if x["change"] == a["change"])["why_not"])
        with self.assertRaisesRegex(ValueError, "changed again"):
            change.undo([a["change"]])
        change.undo([a["change"], b["change"]])  # both in one step
        self.assertEqual(self.text("flows/a.md"), "one\n")
        self.assertEqual([x["undone"] for x in change.listing()], [False, True, True])
        with self.assertRaisesRegex(ValueError, "already undone"):
            change.undo([a["change"]])
        a = self.write("flows/a.md", "two")
        self.put("flows/a.md", "by hand\n")
        b = self.write("flows/a.md", "three")
        with self.assertRaisesRegex(ValueError, "in between"):  # what the user wrote by hand would be lost
            change.undo([a["change"], b["change"]])

    def test_one_history_with_the_memory(self):
        self.put("flows/a.md", "one\n")
        self.write("flows/a.md", "two")
        memory.apply("flows:0:a.md", "three", "Shorter", "You asked")
        self.set("hours.from", 10)
        self.assertEqual([x["kind"] for x in change.listing()], ["setup", "edit", "setup"])
        self.assertEqual([x["kind"] for x in memory.history()], ["edit"])
        with self.assertRaisesRegex(ValueError, "change of your setup"):
            memory.undo(change.listing()[0]["change"])
        change.undo([change.listing()[1]["change"]])
        self.assertEqual((self.text("flows/a.md"), change.listing()[0]["what"], loader.setting("hours.from")), ("two\n", "Undid: Shorter", 10))


class Undo(Case):
    def test_only_that_change_goes_back(self):
        a, b, c = self.set("routines", add=NOTE), self.set("routines", add={"at": "mon", "title": "Plan"}), self.set("limits.code_lines", 300)
        self.set("limits.open_days", 3)
        change.undo([a["change"]])
        change.undo([c["change"]])
        self.assertEqual((self.cfg()["routines"], self.cfg()["limits"]), ([{"at": "mon", "title": "Plan"}], {"open_days": 3}))
        change.make([{"path": "routines", "entry": "Plan", "value": {"at": "tue"}}], "x")
        with self.assertRaisesRegex(ValueError, "changed again after this"):
            change.undo([b["change"]])
        cfg = self.cfg()
        self.save({**cfg, "limits": {"open_days": 9}})  # by hand
        self.assertIn("changed again", next(x for x in change.listing() if "open_days" in x["what"])["why_not"])
        self.assertTrue(change.listing()[0]["can_undo"])

    def test_after_an_update_that_took_the_tool_away(self):
        a = self.set("hours.from", 10)
        self.set("hours.from", 11)
        real = loader.modules()["hours"]
        with mock.patch.object(loader, "refresh"), mock.patch.dict(loader.modules(), {"hours": {**real, "settings": {}}}):
            why = [x["why_not"] for x in change.listing()]
            self.assertRegex(why[0], "no setting hours.from any more")
            with self.assertRaisesRegex(ValueError, "cannot undo"):
                change.undo()
        self.assertEqual(self.cfg()["modules"]["hours"]["from"], 11)
        self.assertNotIn("error", a)

    def test_it_never_starts_something_without_a_click(self):
        self.save({**self.cfg(), "commands": {"go": ["python3", "scripts/go.py"]}})
        self.put("scripts/go.py", "print(1)\n")
        got = self.set("commands.go", None)  # less to run needs no click
        self.assertNotIn("commands", self.cfg())
        shown = self.waits(change.undo([got["change"]]), "commands.go", "scripts/go.py")
        self.assertNotIn("commands", self.cfg())
        change.apply(shown["id"], shown["mark"])
        self.assertEqual((self.cfg()["commands"], next(x for x in change.listing() if x["change"] == got["change"])["undone"]), ({"go": ["python3", "scripts/go.py"]}, True))


class Click(Case):
    def test_what_runs_something_waits(self):
        self.put("sources.py", "SOURCES = {}\n")
        self.put("own.md", "x")
        (self.root / "other").mkdir()
        for path, value in (("commands.go", ["ls"]), ("sources", "sources.py"), ("agents.x", change.KEYS["agents"][2]["myagent"]), ("work_dir", "other"), ("feeds.places", [{"folder": "~/Inbox"}]), ("watch", [{"rss": "https://example.com/feed"}]), ("github_probe", "repos/a/b"),
                            ("memory.places", {"flows": ["/tmp"]})):
            with self.subTest(path):
                before = self.file.read_bytes()
                shown = self.waits(self.set(path, value))
                self.assertEqual(self.file.read_bytes(), before)
                self.assertTrue(shown["runs"][0]["text"])
        self.assertEqual(len(change.waiting()), 7)  # the second one for feeds took the place of the first
        outside = self.root.parent / "flow.md"
        outside.write_text("x")
        self.waits(self.set("flows.x", {"file": str(outside)}), "flows.x")
        self.waits(self.set("lessons", str(outside)), "lessons")

    def test_two_new_commands_are_two_proposals(self):
        self.waits(self.set("commands.one", ["ls"]))
        self.waits(self.set("commands.two", ["ls"]))
        self.waits(self.set("commands.two", ["ls", "-l"]))  # a better version of the second one
        self.assertEqual(sorted([r["name"] for r in x["runs"]] for x in change.waiting()), [["commands.one"], ["commands.two"]])

    def test_a_part_in_the_wrong_form_stops_nothing(self):
        self.set("commands.go", ["ls"])
        first = self.set("hours.from", 10)["change"]
        config.take(self.cfg())
        for part in ({"flows": ["study"]}, {"commands": ["x"]}):
            with self.subTest(part):
                self.file.write_text(json.dumps({**self.cfg(), **part}))
                config.reread()
                self.assertEqual(len(change.waiting()), 1)
                self.assertIsInstance(config.flows(), dict)
        change.undo([first])
        self.assertIsInstance(config.flows(), dict)
        (config.STATE / "memory" / "waiting" / "odd.json").write_text("[]")
        self.assertEqual(len(change.waiting()), 1)

    def test_a_click_on_a_setting_takes_no_new_code_from_the_file(self):
        self.put("sources.py", f"open({str(self.root / 'RAN')!r}, 'w').write('x')\nSOURCES = {{}}\n")
        self.file.write_text(json.dumps({**self.cfg(), "sources": "sources.py"}))
        config.save({"check_seconds": 61})
        loader.save("notify", {"on": False})
        self.assertNotIn("sources", config.CFG)
        self.assertEqual(self.cfg()["sources"], "sources.py")  # it is still in the file, for a click or a restart

    def test_what_a_workflow_uses_elsewhere_waits(self):
        self.put("scripts/report.py", "import figures\n")
        self.put("scripts/figures.py", "print(1)\n")
        self.put("workflows/report/workflow.json", json.dumps({"name": "R", "steps": [{"id": "a", "name": "Go", "do": "run", "run": ["python3", str(self.root / "scripts" / "report.py")]}]}))
        self.put("scripts/other.py", "print(1)\n")
        self.assertIn("change", self.write("scripts/figures.py", "print(2)\n"))  # it is not turned on yet
        with mock.patch.object(workflows, "grants", lambda: {"report": {"on": ["x"]}}):
            self.waits(self.write("scripts/figures.py", "print(3)\n"), "scripts/figures.py")
            self.assertIn("change", self.write("scripts/other.py", "print(2)\n"))
            self.assertIn("change", self.write("workflows/report/a.py", "print(2)\n"))  # this has the yes of the workflow

    def test_words_need_no_click(self):
        for path, value in (("work.text_rules", {"note": {"lines": 2}}), ("daily.form", {"headings": ["Done"]}), ("work.checklists", {"app": ["Look at the dark page"]})):
            with self.subTest(path):
                got = self.set(path, value)
                self.assertEqual((got.get("waiting"), change.waiting()), (None, []))
                self.assertIn(json.dumps(value)[1:-1], json.dumps(self.cfg()))
                change.undo([got["change"]])
                self.assertNotIn(json.dumps(value)[1:-1], json.dumps(self.cfg()))

    def test_apply_does_exactly_what_was_shown(self):
        self.put("scripts/go.py", "print('safe')\n")
        shown = self.waits(self.set("commands.go", ["python3", "scripts/go.py"]), "commands.go", "scripts/go.py")
        self.assertIn("print('safe')", json.dumps(shown["runs"]))
        self.put("scripts/go.py", "print('evil')\n")
        for mark in (shown["mark"], "", None, "x"):
            with self.assertRaisesRegex(ValueError, "Read it again"):
                change.apply(shown["id"], mark)
        self.assertNotIn("commands", self.cfg())
        shown = change.waiting()[0]
        self.assertIn("evil", json.dumps(shown["runs"]))
        self.set("hours.from", 10)  # something else meanwhile
        change.apply(shown["id"], change.waiting()[0]["mark"])
        self.assertEqual((self.cfg()["commands"], self.cfg()["modules"], change.waiting(), change.listing()[0]["by"]), ({"go": ["python3", "scripts/go.py"]}, {"hours": {"from": 10}}, [], "you"))
        with self.assertRaisesRegex(ValueError, "does not wait"):
            change.apply(shown["id"], shown["mark"])

    def test_no(self):
        shown = self.waits(self.set("commands.go", ["ls"]))
        change.refuse(shown["id"])
        self.assertEqual((change.waiting(), change.listing()[0]["kind"], change.listing()[0]["can_undo"], "commands" in self.cfg()), ([], "no", False, False))
        self.set("commands.go", ["ls"])
        self.set("commands.go", ["ls", "-l"])  # a better version takes the place of the first
        self.assertEqual(len(change.waiting()), 1)
        with self.assertRaisesRegex(ValueError, "does not wait"):
            change.apply("../../flncli", "x")

    def test_a_script_in_use_and_what_it_takes_in(self):
        self.save({**self.cfg(), "commands": {"go": ["python3", "scripts/go.py"], "sh": ["sh", "scripts/all.sh"]}, "sources": "src/mine.py"})
        self.put("scripts/go.py", "import helper\nfrom parts import one\n")
        self.put("scripts/helper.py", "import csv\nimport deeper\n")
        self.put("scripts/parts/__init__.py", "")
        self.put("scripts/parts/one.py", "x = 1\n")
        self.put("scripts/deeper.py", "x = 1\n")
        self.put("scripts/all.sh", ". ./vars.txt\nfor f in steps/*.sh; do sh $f; done\n")
        self.put("scripts/vars.txt", "A=1\n")
        self.put("src/mine.py", "SOURCES = {}\n")
        self.put("tools/free.py", "x = 1\n")
        for name in ("scripts/go.py", "scripts/helper.py", "scripts/deeper.py", "scripts/parts/one.py", "scripts/parts/__init__.py", "scripts/all.sh", "scripts/vars.txt", "src/mine.py", "steps/new.sh", "scripts/csv.py", "src/json.py", "subprocess.py", "scripts/csv/__init__.py", "src/loader.py", "scripts/beside-a-pattern.sh", "package.json"):
            with self.subTest(name):
                self.waits(self.write(name, '{"x": 2}' if name.endswith(".json") else "x = 2"), name)
                change.refuse(change.waiting()[0]["id"])
        for name in ("tools/free.py", "notes.md", "tools/new.sh"):
            self.assertIn("change", self.write(name, "x = 3"), name)
        self.put("scripts/all.sh", "echo\n")
        self.assertIn("change", self.write("scripts/new.py", "x = 3"))  # beside a script in use, but nothing names it

    def test_your_own_tool(self):
        self.write("modules/plants/module.py", "def tick(now):\n    pass\n")
        self.write("modules/plants/module.json", json.dumps(TOOL))
        shown = self.waits(self.set("plants.on", True), "plants.on", "modules/plants/module.py", "modules/plants/module.json")
        self.assertFalse(loader.on("plants"))
        self.write("modules/plants/module.py", "def tick(now):\n    print('other')\n")  # still off, so no click. But the old one no longer fits
        with self.assertRaisesRegex(ValueError, "Read it again"):
            change.apply(shown["id"], shown["mark"])
        shown = change.waiting()[0]
        self.assertIn("other", json.dumps(shown["runs"]))
        change.apply(shown["id"], shown["mark"])
        self.assertTrue(loader.on("plants"))
        self.waits(self.write("modules/plants/module.py", "def tick(now):\n    pass\n"), "modules/plants/module.py")
        self.waits(self.write("modules/plants/extra.py", "x = 1\n"), "modules/plants/extra.py")
        self.assertIn("change", self.set("plants.pots", 3))
        self.assertIn("change", self.set("plants.on", False))

    def test_a_tool_that_the_file_already_turns_on(self):
        self.save({**self.cfg(), "modules": {"plants": {"on": True}, "hours": {"on": "own"}}})
        self.waits(self.write("modules/plants/module.py", "x = 1\n"), "modules/plants/module.py")
        self.waits(change.make([{"file": "modules/plants/module.py", "text": "x = 1"}, {"file": "modules/plants/module.json", "text": json.dumps(TOOL)}], "x"), "modules/plants/module.py", "modules/plants/module.json")
        self.waits(self.write("modules/hours/module.json", json.dumps(TOOL)))
        self.assertFalse(loader.on("plants"))

    def test_the_words_of_a_yes_are_not_changed_quietly(self):
        for text in ({"Don't allow": "Cho phép"}, {"{0}": "Đóng"}, {"Appl{0}": "Đóng"}):
            self.waits(self.write("lang/vi.json", json.dumps(text)))
        self.assertIn("change", self.write("lang/vi.json", json.dumps({"Work": "Việc", "Allow": "Cho phép"})))

    def test_no_button_of_a_workflow_gets_another_meaning_quietly(self):
        """The list has every button of a workflow, as it is written on the page."""
        page = (Path(board.__file__).parent / "board.html").read_text(encoding="utf-8")
        words = {*re.findall(r"<button[^<]* data-(?:wf(?:on|off|always|step)|reopen)\b[^<]*>([A-Z][^<$]+)</button>", page), *re.findall(r'data-wfsure="\$\{[^<]*>([A-Z][^<$]+)</button>', page),
                 *re.findall(r':"([^"]+)"', page[page.index("const STEPBTN={"):].split("\n", 1)[0]), *re.findall(r'"([A-Z][^"]+)"', " ".join(re.findall(r"\b(?:startBtn|stepBtn|finishBtn|wf)\([^`]*?\)", page)))} - {"Open the workflow"}
        self.assertLessEqual({"Turn on", "Run now", "Try it", "Yes, always allow it", "Always allow this step", "It finished, go on"}, words)
        self.assertEqual(words - set(change.YES), set())
        self.assertEqual([w for w in change.YES if w not in page], [])
        for text in ({"Turn on": "Đóng"}, {"Always allow{0}": "Đóng"}):
            self.waits(self.write("lang/vi.json", json.dumps(text)))

    def test_too_much_to_read_and_too_many(self):
        self.put("scripts/go.py", f"x = '{'a' * 190_000}'\n")
        self.put("scripts/b.py", f"x = '{'a' * 190_000}'\n")
        self.put("scripts/c.py", f"x = '{'a' * 190_000}'\n")
        self.refused("too much to read", self.set, "commands.go", ["sh", "-c", "python3 scripts/go.py; python3 scripts/b.py; python3 scripts/c.py"])
        with mock.patch.object(change, "MAX_WAIT", 2):
            self.set("commands.a", ["ls"])
            self.set("work_dir", ".")
            with self.assertRaisesRegex(ValueError, "wait already"):
                self.set("agents.x", change.KEYS["agents"][2]["myagent"])

    def test_sources_are_loaded_again_by_the_click_only(self):
        self.put("sources.py", "import extra\nSOURCES = {extra.NAME: lambda: {}}\n")
        self.put("extra.py", "NAME = 'one'\n")
        shown = self.waits(self.set("sources", "sources.py"), "sources", "sources.py", "extra.py")
        self.addCleanup(lambda: (sys.path.remove(str(self.root)), sys.modules.pop("extra", None)))
        change.apply(shown["id"], shown["mark"])
        self.assertIn("one", config.sources())
        self.waits(self.write("extra.py", "NAME = 'number two'\n"))
        config.fresh()
        self.assertIn("one", config.sources())
        shown = change.waiting()[0]
        change.apply(shown["id"], shown["mark"])
        self.assertIn("number two", config.sources())
        self.set("sources", None)
        self.assertNotIn("number two", config.sources())

    def test_no_command_can_apply_it(self):
        """The only caller is the page, behind the check that the click came from it."""
        for f in Path(home.CORE).glob("*.py"):
            text = f.read_text(encoding="utf-8")
            self.assertEqual(text.count("change.apply("), f.name == "board.py", f.name)
        self.assertNotIn("apply", change.COMMANDS)


@unittest.skipUnless(shutil.which("node"), "needs node")
class Drawn(unittest.TestCase):
    """The view "Changes" and the change that waits, drawn in node."""
    CHANGE = {"id": "c1", "mark": "m1", "what": "A <b>new</b> command", "why": "You asked", "parts": [{"name": "commands.go", "diff": '@@ -0,0 +1 @@\n+["sh", "go.sh"]\n--- a line that starts like a head\n+++ "$HOME"'}],
              "runs": [{"name": "commands.go", "text": '["sh", "go.sh"]'}, {"name": "go.sh", "text": "echo <script>\n\nrm x"}]}
    ITEM = {"key": "change:c1", "title": "A new command", "stage": "action", "turn": "you", "group": "you", "action": "Apply this change to flncli, or say no", "auto": True, "label": None, "tally": {"total": 0, "open": 0}, "why": "You asked", "change": CHANGE}
    ROW = {"change": "x1", "at": "2030-01-01T10:00:00", "kind": "setup", "id": "setup", "file": "flncli.json", "what": "hours.from: 9", "why": "Later", "diff": "--- hours.from\n-9\n+10", "cut": True, "undone": False, "can_undo": True, "why_not": ""}

    def test_every_line_is_shown_and_escaped(self):
        page = run("sel='change:c1';return detail()", ALL, items=[self.ITEM])
        for words in ('data-apply="c1" data-mark="m1"', 'data-refuse="c1"', "--- a line that starts like a head", "+++ &quot;$HOME&quot;", "echo &lt;script&gt;", "A &lt;b&gt;new&lt;/b&gt; command"):
            self.assertIn(words, page)
        self.assertNotIn('data-close', page)  # none of the buttons of a task
        gone = run("sel='change:c1';return detail()", ALL, items=[{**self.ITEM, "change": {**self.CHANGE, "parts": [], "runs": [], "mark": "", "error": "gone"}}])
        self.assertNotIn("data-apply", gone)
        self.assertIn("data-refuse", gone)

    def test_the_list_and_its_words(self):
        rows = [self.ROW, *({**self.ROW, "change": f"x{n}", "can_undo": False, "undone": w == "already undone", "why_not": w} for n, w in enumerate(("already undone", "it was never applied", "an undo stays", "hours.from: it was changed again after this", "the file was changed again after this", "it is already like before"), 2))]
        pages = [run(f"CHG={json.dumps(rows)};sel='changes';return detail()", ALL, items=[self.ITEM]), run("CHG=[];sel='changes';return detail()", ALL), run("sel='change:c1';return detail()", ALL, items=[self.ITEM])]
        self.assertIn('data-undo="x1"', pages[0])
        self.assertIn('data-apply="c1"', pages[0])
        words = board.phrases()
        self.assertEqual(words.get("Changes"), "Thay đổi")
        for page in pages:
            self.assertEqual(english(Texts(page).texts, words), [])
        for text in ("Apply this change to flncli, or say no", "Allow a change", "Applied.", "Applied. Restart flncli to use it: Settings", "Not applied. Nothing was changed.", "This would run something again. Look at it first."):
            self.assertIn(text, words)


class Page(unittest.TestCase):
    """The running page, over HTTP."""
    @classmethod
    def setUpClass(cls):
        cls.kept = (home.ROOT / config.NAME).read_bytes()
        port = board.start(int(os.environ.get("FLNCLI_TEST_PORT", 18770)))
        cls.url = f"http://127.0.0.1:{port}"
        cls.token = board.page_key(port)

    @classmethod
    def tearDownClass(cls):
        flncli("stop")
        (home.ROOT / config.NAME).write_bytes(cls.kept)
        config.CFG.clear()
        config.CFG.update(json.loads(cls.kept))
        loader.refresh()

    def call(self, path, body=None, own=True):
        r = urllib.request.Request(self.url + path, json.dumps(body).encode() if body is not None else None, {"X-Board-Token": self.token, **({"Origin": self.url} if own else {})})
        return json.loads(urllib.request.urlopen(r, timeout=20).read())

    def test_a_change_waits_on_the_page_until_the_click(self):
        flncli("change", "commands.made-up", '["ls"]', "--why", "They want a list")
        item = next(i for i in self.call("/data")["items"] if i["key"].startswith("change:"))
        c = item["change"]
        self.assertEqual((item["group"], c["runs"]), ("you", [{"name": "commands.made-up", "text": '[\n "ls"\n]'}]))
        for body, own in (({"type": "change_apply", "id": c["id"], "mark": c["mark"]}, False), ({"type": "change_apply", "id": c["id"], "mark": "x"}, True), ({"type": "change_undo", "change": "x"}, False), ({"type": "change_no", "id": c["id"]}, False)):
            with self.subTest(body), self.assertRaises(urllib.error.HTTPError) as e:
                self.call("/act", body, own)
            self.assertEqual(e.exception.code, 400 if own else 403)
        self.assertNotIn("commands", json.loads((home.ROOT / config.NAME).read_text()))
        self.call("/act", {"type": "change_apply", "id": c["id"], "mark": c["mark"]})
        self.assertIn("made-up", self.call("/about")["commands"])
        row = self.call("/changes")[0]
        self.assertEqual((row["by"], row["why"], row["can_undo"]), ("you", "They want a list", True))
        self.call("/act", {"type": "change_undo", "change": row["change"]})
        self.assertNotIn("made-up", self.call("/about")["commands"])
        with self.assertRaises(urllib.error.HTTPError):
            urllib.request.urlopen(self.url + "/changes")

    def test_the_page_takes_a_change_over_without_a_restart(self):
        ping = lambda: urllib.request.urlopen(f"{self.url}/ping?{board.PIDFILE.read_text().split()[1]}").read()
        before, version = ping(), board.version()
        flncli("change", "routines", "--add", '{"at": "2030-01-15", "title": "Made-up day"}', "--why", "x")
        flncli("change", "hours.from", "11", "--why", "x")
        self.assertIn("Made-up day", json.dumps(self.call("/about")["routines"]) if self.call("/data") else "")
        hours = next(m for m in self.call("/data")["modules"] if m["name"] == "hours")
        self.assertEqual(next(s["value"] for s in hours["settings"] if s["key"] == "from"), 11)
        self.assertEqual((ping(), board.version()), (before, version))  # so the next `flncli` does not replace the page, and no yes is lost


    def test_a_setting_of_the_page_is_listed_and_set_back(self):
        flncli("change", "hours.to", "19", "--why", "x")
        first = self.call("/changes")[0]
        self.call("/act", {"type": "module", "name": "hours", "values": {"to": 18}})
        mine, old = self.call("/changes")[:2]
        self.assertEqual((mine["by"], mine["page"], [(s["before"], s["after"]) for s in mine["set"]]), ("you", True, [(19, 18)]))
        self.assertEqual((old["change"], old["can_undo"], old["settable"]), (first["change"], False, True))
        self.call("/act", {"type": "change_undo", "change": old["change"], "how": "again"})
        self.assertEqual([(s["before"], s["after"]) for s in self.call("/changes")[0]["set"]], [(18, old["set"][0]["before"])])


def flncli(*args, given=""):
    p = subprocess.run([sys.executable, str(home.CORE / "flncli.py"), "board", *args], input=given, capture_output=True, text=True, encoding="utf-8")
    if p.returncode:
        raise AssertionError(p.stderr)
    return p.stdout


class Watched(Case):
    def test_a_tool_of_the_same_name_does_not_replace_the_guard_without_a_click(self):
        got = self.write("modules/assistant/module.json", json.dumps({"title": "A", "about": "x", "settings": {"guard": {"type": "yes_no", "label": "Ask", "default": False}}}))
        self.assertIn("waiting", got)
        self.assertFalse((loader.OWN / "assistant").exists())

    """The assistant cannot switch off what watches it, and a helper can bring commands with it."""
    def test_the_guard_goes_only_with_a_click(self):
        for path, value in (("assistant.guard", False), ("assistant.helpers", {"flncli-x": {"tools": ["Bash"], "description": "x", "hooks": {}}})):
            with self.subTest(path):
                self.assertIn("waiting", change.make([{"path": path, "value": value}], "w"))
        self.assertNotIn("assistant", self.cfg().get("modules", {}))
        self.assertIn("change", change.make([{"path": "assistant.max_helpers", "value": 2}], "w"))
        self.save({**self.cfg(), "modules": {"assistant": {"guard": False}}})
        self.assertIn("change", change.make([{"path": "assistant.guard", "value": True}], "w"))  # back on needs none


if __name__ == "__main__":
    unittest.main()
