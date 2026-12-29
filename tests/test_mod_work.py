"""The modules challenge, chat, memory and work: their settings from an older flncli.json, and what is left when one is off."""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import home  # noqa: E402
import config  # noqa: E402
import loader  # noqa: E402
import memory  # noqa: E402
import pre  # noqa: E402

NAMES = ("challenge", "chat", "memory", "work")
# a made-up flncli.json of 1.0.0
OLD = {"settings": {"review_limit": 7, "nudge_days": 0, "agent": "fake"}, "checklists": {"shop": ["Are the prices with tax?"]},
       "text_rules": {"reply": {"start": "Hello", "lines": 2, "never": ["maybe"]}}, "memory": {"agent": ["notes"]}}


class Modules(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        loader.refresh()
        self.file = self.tmp / config.NAME
        for patch in (mock.patch.dict(config.CFG), mock.patch.object(loader, "FILE", self.file)):
            patch.start()
            self.addCleanup(patch.stop)

    def use(self, cfg):
        self.file.write_text(json.dumps(cfg), encoding="utf-8")
        config.CFG.clear()
        config.CFG.update(cfg)

    def values(self):
        return {f"{n}.{k}": loader.setting(f"{n}.{k}") for n in NAMES for k in loader.modules()[n]["settings"]}

    def test_all_are_on_and_empty_without_any_setting(self):
        self.use({})
        self.assertEqual({n: loader.state(n) for n in NAMES}, {n: ("on", "") for n in NAMES})
        self.assertEqual(self.values(), {"work.review_limit": 0, "work.nudge_days": 3, "work.checklists": {}, "work.text_rules": {}, "memory.places": {}, "challenge.projects": True})

    def test_the_old_keys_still_work_and_the_file_stays_as_it_is(self):
        self.use(OLD)
        before = self.file.read_bytes()
        self.assertEqual(self.values(), {"work.review_limit": 7, "work.nudge_days": 0, "work.checklists": OLD["checklists"], "work.text_rules": OLD["text_rules"],
                                         "memory.places": OLD["memory"], "challenge.projects": True})
        self.assertEqual(memory.sources("agent"), [config.ROOT / "notes"])
        self.assertEqual(pre.words("reply", "Hello\nit is done"), [])
        self.assertEqual(len(pre.words("reply", "Maybe\na\nb")), 3)
        self.assertEqual([x for x in loader.check() if x[1] in NAMES], [])
        self.assertEqual(self.file.read_bytes(), before)

    def test_the_new_place_wins(self):
        self.use(OLD)
        loader.save("work", {"review_limit": 2})
        self.assertEqual((loader.setting("work.review_limit"), loader.setting("work.nudge_days")), (2, 0))
        self.assertEqual(json.loads(self.file.read_text(encoding="utf-8"))["settings"], OLD["settings"])
        self.use({**OLD, "modules": {"work": {"text_rules": {"note": {"chars": 3}}}}})
        self.assertEqual(pre.words("note", "four"), ["4 characters, at most 3"])
        with self.assertRaisesRegex(ValueError, "Known: note"):
            pre.words("reply", "Hello")

    def test_the_limits_are_the_same_as_before(self):
        self.use({})
        for key, low, high in (("review_limit", 0, 20), ("nudge_days", 0, 60)):
            for v in (low, high):
                loader.save("work", {key: v})
                self.assertEqual(loader.setting(f"work.{key}"), v)
            for v in (low - 1, high + 1, True, "3"):
                with self.assertRaises(ValueError):
                    loader.save("work", {key: v})

    def test_the_page_cannot_change_what_is_for_the_file_only(self):
        self.use({})
        for name, key in (("memory", "places"), ("work", "checklists"), ("work", "text_rules")):
            with self.assertRaises(ValueError):
                loader.save(name, {key: {"agent": ["/"]}})

    def test_the_role_speaks_of_questions_only_while_they_are_on(self):
        role = (home.CORE / "assistant.md").read_text(encoding="utf-8")
        self.assertNotRegex(role, r"(?i)challenge|`daily")
        self.use({})
        self.assertIn("- Challenge: ", loader.prompt())
        self.use({"modules": {"challenge": {"on": False}}})
        self.assertNotRegex(loader.prompt(), "(?i)challenge")

    def test_memory_needs_the_chat(self):
        self.use({"modules": {"chat": {"on": False}}})
        self.assertEqual((loader.on("chat"), loader.state("memory")), (False, ("needs", "needs chat")))
        self.assertTrue(loader.on("challenge"))


if __name__ == "__main__":
    unittest.main()
