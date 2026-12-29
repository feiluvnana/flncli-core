"""The modules recap, tidy, improve and daily: their manifests, old keys, commands and words for the assistant. What the jobs do is tested in their own files."""
import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import home  # noqa: E402, F401
import config  # noqa: E402
import improve  # noqa: E402
import loader  # noqa: E402
import tidy  # noqa: E402
from test_loader import REAL, Case  # noqa: E402

NAMES = ("recap", "tidy", "improve", "daily")
FORM = {"done": "Before", "today": "Plan", "waiting": "", "line": "* {title}"}


class Jobs(Case):
    def setUp(self):
        super().setUp()
        loader.CORE = REAL  # the real modules, with a made-up flncli.json
        loader.refresh()

    def run_(self, *args):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            ran = loader.command(args[0], list(args[1:]))
        return ran, out.getvalue().strip()

    def test_without_a_setting_all_are_on_and_nothing_is_wrong(self):
        self.assertEqual({n: loader.state(n) for n in NAMES}, dict.fromkeys(NAMES, ("on", "")))
        self.assertEqual(loader.setting("daily.form"), {})  # the note then has its plain headings
        self.assertEqual([x for x in loader.check() if x[1] in NAMES], [])

    def test_the_old_keys_still_count_and_the_file_is_not_changed(self):
        self.config({"tidy": False, "improve": False, "daily": FORM})
        before = loader.FILE.read_bytes()
        self.assertEqual({n: loader.on(n) for n in NAMES}, {"recap": True, "tidy": False, "improve": False, "daily": True})
        self.assertEqual(loader.setting("daily.form"), FORM)
        self.assertEqual(loader.FILE.read_bytes(), before)
        self.config({"tidy": True, "improve": True})
        self.assertTrue(loader.on("tidy") and loader.on("improve"))

    def test_the_new_place_wins(self):
        self.config({"tidy": False, "improve": True, "daily": FORM, "modules": {"daily": {"form": {"today": "Now"}}}})
        loader.save("tidy", {"on": True})
        loader.save("improve", {"on": False})
        self.assertEqual((loader.on("tidy"), loader.on("improve"), loader.setting("daily.form")), (True, False, {"today": "Now"}))
        cfg = json.loads(loader.FILE.read_text(encoding="utf-8"))
        self.assertEqual((cfg["tidy"], cfg["improve"], cfg["daily"]), (False, True, FORM))
        with self.assertRaisesRegex(ValueError, "only be changed"):  # the page shows it but cannot write it
            loader.save("daily", {"form": {}})

    def test_the_commands(self):
        file = self.tmp / "changes.json"
        file.write_text('[{"what": "One", "why": "Two"}]', encoding="utf-8")
        with mock.patch.object(tidy, "report", return_value="moved"), mock.patch.object(improve, "report", return_value="found"), mock.patch.object(improve, "done") as done:
            self.assertEqual((self.run_("tidy"), self.run_("improve"), self.run_("improve", "done", str(file))), ((True, "moved"), (True, "found"), (True, "ok")))
            done.assert_called_once_with([{"what": "One", "why": "Two"}])
            with mock.patch.object(sys, "stdin", io.StringIO("[]")):
                self.assertEqual(self.run_("improve", "done"), (True, "ok"))
            for wrong in ("not json", None):
                file.write_text(wrong, encoding="utf-8") if wrong else file.unlink()
                with self.assertRaisesRegex(SystemExit, "Error: "):
                    self.run_("improve", "done", str(file))

    def test_off_leaves_no_command_and_no_words(self):
        self.assertIn("daily_group", loader.prompt())
        self.config({"modules": {n: {"on": False} for n in NAMES}})
        with mock.patch.object(tidy, "report") as a, mock.patch.object(improve, "report") as b:
            self.assertEqual((self.run_("tidy"), self.run_("improve")), ((False, ""), (False, "")))
        self.assertFalse(a.called or b.called)
        self.assertNotIn("daily", loader.prompt())
        self.assertFalse({"tidy", "improve"} & set(loader._code))


del Case  # its own tests run in test_loader

if __name__ == "__main__":
    unittest.main()
