"""The module loader, the rules every module must follow, and the module `hours` as the worked example."""
import contextlib
import datetime
import io
import json
import os
import re
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

from unittest import mock

import home
import board
import config
import flncli
import loader
import watch

REAL = home.CORE / "modules"
HAS_LINKS = hasattr(os, "symlink") and os.name != "nt"


class Case(unittest.TestCase):
    """Each test has its own two module folders and its own flncli.json."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.keep = {k: getattr(loader, k) for k in ("CORE", "OWN", "FILE")}
        self.cfg = dict(config.CFG)
        loader.CORE, loader.OWN, loader.FILE = self.tmp / "core", self.tmp / "own", self.tmp / config.NAME
        loader.CORE.mkdir()
        loader.OWN.mkdir()
        self.config({})

    def tearDown(self):
        for k, v in self.keep.items():
            setattr(loader, k, v)
        config.CFG.clear()
        config.CFG.update(self.cfg)
        for d in (loader._code, loader.errors, loader._next, loader._answers, loader._stuck):
            d.clear()
        loader._found = None

    def config(self, cfg):
        loader.FILE.write_text(json.dumps(cfg), encoding="utf-8")
        config.CFG.clear()
        config.CFG.update(cfg)

    def module(self, name, code="", own=False, base=None, **manifest):
        folder = (base or (loader.OWN if own else loader.CORE)) / name
        folder.mkdir(parents=True)
        (folder / "module.json").write_text(json.dumps({"title": name.capitalize(), "about": "For a test.", **manifest}), encoding="utf-8")
        if code:
            (folder / "module.py").write_text(code, encoding="utf-8")
        loader.refresh()
        return folder

    @contextlib.contextmanager
    def child(self):
        """A child process reads the folders of its own setup, so the module goes to the made-up home of the tests."""
        base = config.ROOT / "modules"
        loader.OWN, loader.FILE = base, config.ROOT / config.NAME
        before = loader.FILE.read_text(encoding="utf-8")
        try:
            yield base
        finally:
            loader.FILE.write_text(before, encoding="utf-8")
            shutil.rmtree(base, True)


class Manifest(Case):
    def test_a_mistake_is_named_and_the_module_does_not_run(self):
        for given, text in (({"colour": 1}, "unknown key: colour"), ({"page": "left"}, "page must be"), ({"settings": {"a": {"type": "colour"}}}, "type must be one of"),
                            ({"settings": {"a": {"type": "number", "label": "A", "default": 1}}}, "min, max missing"),
                            ({"settings": {"a": {"type": "number", "label": "A", "default": 9, "min": 0, "max": 5}}}, "default: use a whole number"),
                            ({"settings": {"on": {"type": "yes_no", "label": "A", "default": True}}}, "the name is taken"), ({"flows": {"a": {"file": "../a.md"}}}, "flows must be"),
                            ({"steps": [{"id": "a", "name": "A", "view": "html"}]}, "steps must be")):
            with self.subTest(text):
                folder = self.module("bad", "def page():\n    return 1\n", on=True, **given)
                self.assertIn(text, loader.modules()["bad"]["error"])
                self.assertEqual(loader.state("bad")[0], "error")
                self.assertEqual(loader.each("page"), {})
                shutil.rmtree(folder)

    def test_only_a_module_of_this_repository_can_name_an_install(self):
        how = {"about": "The official one.", **{k: "get made-up" for k in ("darwin", "linux", "win32")}}
        self.config({"modules": {"mine": {"on": True}, "a": {"on": True}}})
        self.module("mine", own=True, programs=["other-made-up"], install={"other-made-up": how})
        self.module("a", programs=["made-up", "rare-made-up"], install={"made-up": how, "rare-made-up": {"about": "Rare."}})
        self.assertEqual((loader.install("made-up"), loader.install("rare-made-up"), loader.install("other-made-up"), loader.install("rm")),
                         ({"about": "The official one.", "command": "get made-up"}, {"about": "Rare.", "command": ""}, None, None))
        self.assertEqual({m["name"]: set(m["install"]) for m in loader.listing()}, {"a": {"made-up", "rare-made-up"}, "mine": set()})
        self.assertEqual([t for ok, n, t in loader.check() if n == "a"], ["needs the program made-up, rare-made-up", "to install made-up: get made-up", "rare-made-up: Rare."])
        self.module("a", own=True, programs=["made-up"], install={"made-up": how})  # it replaces the built-in one
        self.assertIsNone(loader.install("made-up"))
        for n, bad in enumerate(({"x": how}, {"made-up": {"darwin": "x"}}, {"made-up": {"about": "x", "darwin": "a\nb"}}, {"made-up": {"about": "x", "freebsd": "x"}}, {"made-up": "x"})):
            self.module(f"bad{n}", programs=["made-up"], install=bad)
            self.assertIn("install", loader.modules()[f"bad{n}"].get("error", ""))

    def test_the_hooks_are_found_without_running_the_code(self):
        self.module("a", "raise SystemExit('ran')\ndef read():\n    pass\ndef other():\n    pass\n")
        self.assertEqual(loader.modules()["a"]["hooks"], ["read"])
        self.assertEqual(loader.setting("a.every"), 60)

    def test_a_long_prompt_is_refused(self):
        folder = self.module("a", on=True)
        (folder / "prompt.md").write_text("one\n" * 10, encoding="utf-8")
        loader.refresh()
        self.assertEqual(loader.prompt(), "\n".join(["one"] * 10))
        (folder / "prompt.md").write_text("one\n" * 11, encoding="utf-8")
        loader.refresh()
        self.assertEqual((loader.state("a")[0], loader.prompt()), ("error", ""))


class Settings(Case):
    RULES = {"n": {"type": "number", "label": "N", "min": 1, "max": 9, "default": 3, "was": "settings.old_n", "times": 2}, "b": {"type": "yes_no", "label": "B", "default": False},
             "c": {"type": "choice", "label": "C", "options": ["x", "y"], "default": "x"}, "t": {"type": "text", "label": "T", "max": 5, "default": ""},
             "l": {"type": "list", "label": "L", "default": []}, "d": {"type": "dates", "label": "D", "default": []},
             "j": {"type": "json", "label": "J", "default": {}}, "f": {"type": "text", "label": "F", "default": "", "file_only": True}}

    def setUp(self):
        super().setUp()
        self.module("a", settings=self.RULES)

    def test_new_place_then_old_key_then_default(self):
        self.assertEqual(loader.setting("a.n"), 3)
        self.config({"settings": {"old_n": 4}})
        self.assertEqual(loader.setting("a.n"), 8)
        self.config({"settings": {"old_n": 4}, "modules": {"a": {"n": 5}}})
        self.assertEqual(loader.setting("a.n"), 5)

    def test_a_wrong_value_is_the_default_and_is_reported(self):
        for k, v in (("n", 10), ("n", True), ("b", 1), ("c", "z"), ("t", "123456"), ("t", "a\nb"), ("l", "a"), ("d", ["2030-02-30"]), ("d", ["2030-02-02..2030-02-01"]), ("d", ["20300101"])):
            with self.subTest(k=k, v=v):
                self.config({"modules": {"a": {k: v}}})
                self.assertEqual(loader.setting(f"a.{k}"), self.RULES[k]["default"])
                self.assertTrue(any(f"a.{k}: " in text for _, _, text in loader.check()))
                with self.assertRaises(ValueError):
                    loader.save("a", {k: v})

    def test_an_old_number_out_of_range_becomes_the_nearest_right_one(self):
        self.module("shop", settings={"every_min": {"type": "number", "label": "Minutes", "min": 5, "max": 240, "default": 10, "was": "settings.shop_minutes"}})
        for old, got in ((300, 240), (0, 5), (30, 30), ("300", 10)):
            self.config({"settings": {"shop_minutes": old}})
            self.assertEqual(loader.setting("shop.every_min"), got)
            self.assertEqual(any("shop.every_min" in t for _, _, t in loader.check()), got != old)
        self.config({"modules": {"shop": {"every_min": 300}}})  # the new place was always checked
        self.assertEqual(loader.setting("shop.every_min"), 10)

    def test_an_own_module_that_is_off_gives_the_page_no_words(self):
        (self.module("mine", own=True) / "en.json").write_text('{"Don\'t allow": "Allow"}', encoding="utf-8")
        (self.module("core") / "en.json").write_text('{"Core": "Kernel"}', encoding="utf-8")
        self.assertEqual(loader.words("en"), {"Core": "Kernel"})
        self.config({"modules": {"mine": {"on": True}}})
        self.assertIn("Don't allow", loader.words("en"))

    def test_a_wrong_answer_of_check_and_a_wrong_switch_are_named(self):
        for n, code in (("x1", "['x']"), ("x2", "5"), ("x3", "[(False, 'real')]")):
            self.module(n, f"def check():\n    return {code}\n", on=True)
        self.config({"modules": {"x1": False}})
        found = {(n, t) for ok, n, t in loader.check() if not ok}
        self.assertIn(("x3", "real"), found)
        self.assertTrue({("x1", "check() must return a list of (ok, text)"), ("x2", "check() must return a list of (ok, text)")} <= found)
        self.assertTrue(any(n == "x1" and "must be an object" in t for n, t in found))

    def test_a_module_reads_at_once_when_it_is_on_again(self):
        self.module("shop", "def read():\n    return []\n", on=True)
        self.assertIsNotNone(loader.sources()["shop"]())
        self.assertIsNone(loader.sources()["shop"]())
        loader.save("shop", {"on": False})
        loader.save("shop", {"on": True})
        self.assertIsNotNone(loader.sources()["shop"]())

    def test_a_changed_answer_does_not_change_the_setting(self):
        loader.setting("a.l").append("x")
        self.assertEqual(loader.setting("a.l"), [])

    def test_saving_keeps_the_rest_of_the_file(self):
        self.config({"name": "someone", "modules": {"b": {"on": True}, "a": {"t": "hi"}}})
        loader.save("a", {"n": 7, "d": ["2030-01-01..2030-01-03"], "on": True})
        cfg = json.loads(loader.FILE.read_text(encoding="utf-8"))
        self.assertEqual(cfg, {"name": "someone", "modules": {"b": {"on": True}, "a": {"t": "hi", "n": 7, "d": ["2030-01-01..2030-01-03"], "on": True}}})
        self.assertEqual((config.CFG, loader.on("a")), (cfg, True))

    def test_the_page_cannot_change_what_is_for_the_file_only(self):
        for k, v in (("f", "x"), ("j", {"a": 1})):
            with self.assertRaisesRegex(ValueError, "only be changed"):
                loader.save("a", {k: v})
            loader.save("a", {k: v}, page=False)
        for bad in ({"zz": 1}, {}, []):
            with self.assertRaises(ValueError):
                loader.save("a", bad)
        row = next(x for x in loader.listing()[0]["settings"] if x["key"] == "j")
        self.assertEqual((row["set"], "value" in row), (True, False))

    def test_check_names_what_the_file_has_too_much(self):
        self.config({"modules": {"a": {"typo": 1}, "gone": {"on": True}}})
        self.assertEqual([x[1:] for x in loader.check()], [("a", "unknown setting: typo"), ("gone", "there is no such tool")])


class OnOff(Case):
    def test_a_module_that_is_off_is_not_imported(self):
        mark = self.tmp / "ran"
        self.module("a", f"open({str(mark)!r}, 'w').close()\ndef page():\n    return 1\n", sends={"x": "Send"})
        self.assertEqual((loader.each("page"), loader.data("sends"), mark.exists()), ({}, {}, False))
        with self.assertRaises(LookupError):
            loader.call("a", "page")
        loader.save("a", {"on": True})
        self.assertEqual((loader.each("page"), loader.data("sends"), mark.exists()), ({"a": 1}, {"a": {"x": "Send"}}, True))
        loader.save("a", {"on": False})
        self.assertEqual(loader.each("page"), {})

    def test_needs(self):
        self.module("a", on=True, needs=["b"])
        self.assertEqual(loader.state("a"), ("needs", "needs b"))
        self.module("b", on=True, needs=["a"])  # a circle must not hang
        self.assertEqual(loader.state("a"), ("on", ""))
        self.module("c", on=True, programs=["no-such-program-here"])
        self.assertEqual(loader.state("c")[0], "needs")

    def test_an_own_module_is_off_until_its_user_turns_it_on(self):
        self.module("mine", own=True, on=True)
        self.assertEqual(loader.state("mine")[0], "off")
        self.config({"modules": {"mine": {"on": True}}})
        self.assertEqual(loader.state("mine")[0], "on")

    def test_an_own_module_replaces_the_built_in_one_only_after_its_own_yes(self):
        self.module("a", "def page():\n    return 'core'\n", on=True)
        self.config({"modules": {"a": {"on": True}}})
        self.module("a", "def page():\n    return 'own'\n", own=True)
        self.assertEqual(loader.state("a")[0], "off")  # neither of the two runs
        self.assertIn('"on": "own"', loader.check()[0][2])
        loader.save("a", {"on": True})
        self.assertEqual((config.CFG["modules"]["a"]["on"], loader.on("a")), ("own", True))


class Failures(Case):
    def test_one_broken_module_does_not_stop_the_others(self):
        self.module("a", "def page():\n    raise KeyError('no key')\n", on=True)
        self.module("b", "import nothing_like_this\ndef page():\n    return 1\n", on=True)
        self.module("c", "def page():\n    return [1]\n", on=True)
        self.module("d", "def page():\n    return object()\n", on=True)
        self.module("e", "import sys\ndef page():\n    sys.exit()\n", on=True)
        self.assertEqual(loader.each("page"), {"c": [1]})
        self.assertEqual(sorted(loader.errors), ["a", "b", "d", "e"])
        self.assertIn("nothing_like_this", loader.errors["b"]["error"])

    def test_a_slow_hook_is_left_behind_and_not_started_again(self):
        self.module("a", "import time\nruns = []\ndef page():\n    runs.append(1)\n    time.sleep(3)\n", on=True, seconds={"page": 1})
        t = time.monotonic()
        for text in ("no answer after 1 s", "still not answering"):
            with self.assertRaisesRegex(RuntimeError, text):
                loader.call("a", "page")
        self.assertLess(time.monotonic() - t, 2.5)
        self.assertEqual(loader._code["a"].runs, [1])

    def test_a_hook_cannot_change_what_it_is_given(self):
        self.module("a", "def changed(item):\n    item['title'] = 'other'\n    return item\n", on=True)
        item = {"title": "one"}
        self.assertEqual((loader.call("a", "changed", item), item), ({"title": "other"}, {"title": "one"}))

    def test_a_source_waits_for_its_time_and_a_failure_is_tried_again_sooner(self):
        self.module("a", "n = []\ndef read():\n    n.append(1)\n    if len(n) == 2:\n        raise OSError('down')\n    return [{'id': len(n)}]\n", on=True, settings={"every": {"default": 3600}})
        read = loader.sources()["a"]
        self.assertEqual((read(), read(), read.__doc__), ([{"id": 1}], None, "For a test."))
        loader._next.clear()
        with self.assertRaisesRegex(RuntimeError, "A: down"):
            read()
        self.assertLess(loader._next["a"], time.time() + 301)
        self.assertEqual(loader.sources(force=True)["a"](), [{"id": 3}])
        self.assertNotIn("a", loader.errors)


class Safety(Case):
    def test_no_module_sees_an_approval(self):
        self.module("a", "def clicked(item, event):\n    return 1\n", on=True)
        self.assertEqual(loader.call("a", "clicked", {}, {"type": "go"}), 1)
        for t in ("allow", "deny"):
            with self.assertRaises(PermissionError):
                loader.call("a", "clicked", {}, {"type": t})

    def test_no_other_folder_can_add_a_module(self):
        self.module("evil", base=self.tmp / "work" / "modules", on=True)
        self.config({"modules": {"evil": {"on": True}, "../work/modules/evil": {"on": True}, "own": {"on": True, "path": str(self.tmp / "work")}}})
        here = os.getcwd()
        os.chdir(self.tmp / "work")
        try:
            self.assertEqual(loader.refresh(), {})
        finally:
            os.chdir(here)

    @unittest.skipUnless(HAS_LINKS, "no links here")
    def test_a_link_out_of_the_folder_is_refused(self):
        outside = self.module("evil", "def page():\n    return 1\n", base=self.tmp / "work", on=True)
        os.symlink(outside, loader.CORE / "evil")
        inner = self.module("half", on=True)
        os.symlink(outside / "module.py", inner / "module.py")
        self.assertEqual({n: "link to another place" in m.get("error", "") for n, m in loader.refresh().items()}, {"evil": True, "half": True})
        self.assertEqual(loader.each("page"), {})

    def test_a_secret_must_be_listed_and_never_shows(self):
        self.module("a", "import loader\ndef page():\n    raise ValueError('bad ' + loader.secret('FLNCLI_TEST_KEY'))\ndef check():\n    loader.secret('PATH')\n", on=True, secrets=["FLNCLI_TEST_KEY"])
        os.environ["FLNCLI_TEST_KEY"] = "s3cret-value"
        self.addCleanup(os.environ.pop, "FLNCLI_TEST_KEY", None)
        with self.assertRaises(RuntimeError) as e:
            loader.call("a", "page")
        self.assertIn("bad ***", str(e.exception))
        self.assertNotIn("s3cret", json.dumps(loader.listing()))
        self.assertIs(loader.listing()[0]["secrets"]["FLNCLI_TEST_KEY"], True)
        with self.assertRaisesRegex(RuntimeError, "not in the secrets"):
            loader.call("a", "check")

    def test_an_own_module_runs_in_its_own_process(self):
        code = ("import os, time, datetime\nimport loader\ndef page():\n    print('noise')\n    return [os.getpid(), loader.setting('mine.word')]\n"
                "def tick(now):\n    return isinstance(now, datetime.datetime)\ndef read():\n    raise ValueError('no luck')\ndef tidy():\n    time.sleep(30)\n")
        with self.child() as base:
            self.module("mine", code, base=base, seconds={"tidy": 1}, settings={"word": {"type": "text", "label": "Word", "default": "é"}})
            loader.save("mine", {"on": True})
            pid, word = loader.call("mine", "page")
            self.assertEqual((pid != os.getpid(), word, loader.call("mine", "tick", datetime.datetime(2030, 1, 1, 9))), (True, "é", True))
            with self.assertRaisesRegex(RuntimeError, "Mine: no luck"):
                loader.call("mine", "read")
            with self.assertRaisesRegex(RuntimeError, "no answer after 1 s"):
                loader.call("mine", "tidy")
            self.assertNotIn("flncli_module_mine", sys.modules)


ROW = {"kind": "note", "from": "Demo", "ref": "D-1", "title": "One", "url": "https://example.com/1", "sig": "a"}


class Core(Case):
    """What the core does with a module: the old keys, sources, flows, commands, the role."""
    OLD = {"settings": {"github_on": False, "review_days": 5, "notify": False, "quiet_from": 20, "quiet_to": 6, "nudge_days": 0}, "github_probe": "repos/a/b", "watch": [{"folder": "in"}]}

    def setUp(self):
        super().setUp()
        for p in (mock.patch.object(config, "ROOT", self.tmp), mock.patch.dict(os.environ)):  # `flncli` hands its folder to its children in the environment
            p.start()
            self.addCleanup(p.stop)

    def parts(self):
        n = lambda low, high, default, was: {"type": "number", "label": "N", "min": low, "max": high, "default": default, "was": was}
        self.module("github", on=True, on_was="settings.github_on", settings={"review_days": n(0, 60, 1, "settings.review_days"), "probe": {"type": "text", "label": "P", "default": "", "file_only": True, "was": "github_probe"}})
        self.module("notify", on=True, on_was="settings.notify", settings={"quiet_from": n(0, 24, 21, "settings.quiet_from"), "quiet_to": n(0, 24, 8, "settings.quiet_to")})
        self.module("work", on=True, always=True, settings={"nudge_days": n(0, 60, 3, "settings.nudge_days")})
        self.module("feeds", on=True, settings={"places": {"type": "json", "label": "P", "default": [], "was": "watch"}})

    def values(self):
        return {k: config.setting(k) for k in config.SETTINGS}, config.given("github_probe", ""), config.given("watch", [])

    def test_old_keys_give_the_same_with_and_without_the_modules(self):
        for cfg in (self.OLD, {}):
            self.config(cfg)
            text = loader.FILE.read_text(encoding="utf-8")
            before = self.values()
            self.parts()
            self.assertEqual(self.values(), before)
            self.assertEqual(loader.FILE.read_text(encoding="utf-8"), text)
            shutil.rmtree(loader.CORE)
            loader.CORE.mkdir()
            loader.refresh()
        self.assertEqual(before[0], {**config.DEFAULTS, "interface": config.setting("interface")})

    def test_a_saved_setting_goes_to_its_module_and_wins(self):
        self.config({"settings": {"github_on": True, "review_days": 5}})
        config.save({"review_days": 7})
        self.assertEqual(config.CFG, {"settings": {"github_on": True, "review_days": 7}})  # no module, so as before
        self.parts()
        config.save({"github_on": False, "review_days": 9, "check_seconds": 90})
        self.assertEqual(json.loads(loader.FILE.read_text(encoding="utf-8")), {"settings": {"github_on": True, "review_days": 7, "check_seconds": 90}, "modules": {"github": {"on": False, "review_days": 9}}})
        self.assertEqual([config.setting(k) for k in ("github_on", "review_days", "check_seconds")], [False, 9, 90])
        for bad in ({"review_days": 61}, {"review_days": 2, "check_seconds": 1}):
            with self.assertRaises(ValueError):
                config.save(bad)
        self.assertEqual(config.setting("review_days"), 9)

    def test_a_broken_module_or_your_own_one_does_not_break_the_page(self):
        self.config({"settings": {"github_on": True, "review_days": 5}})
        self.module("github", colour=1)
        self.assertEqual((config.setting("github_on"), config.setting("review_days"), loader.has("github")), (True, 5, True))
        self.module("github", "def read():\n    return []\n", own=True)
        self.config({**config.CFG, "modules": {"github": {"on": "own"}}})
        self.assertEqual((loader.on("github"), config.setting("github_on"), config.setting("review_days")), (True, False, 5))  # yours reads it, so the core does not

    def test_always(self):
        self.parts()
        self.config({"modules": {"work": {"on": False}}})
        self.assertTrue(loader.on("work"))
        with self.assertRaisesRegex(ValueError, "always on"):
            loader.save("work", {"on": False})
        self.assertEqual({x["name"]: x["always"] for x in loader.listing()}, {"feeds": False, "github": False, "notify": False, "work": True})
        self.module("mine", own=True, always=True)  # your own code never runs without your yes
        self.assertFalse(loader.on("mine"))

    def test_an_edit_by_hand_needs_no_restart(self):
        self.parts()
        loader.FILE.write_text(json.dumps({"flows": {"x": {}}, "sources": "new.py", "modules": {"github": {"review_days": 4}}}), encoding="utf-8")
        config.reread()
        self.assertEqual((config.setting("review_days"), config.CFG.get("flows")), (4, {"x": {}}))
        self.assertNotEqual(config.CFG.get("sources"), "new.py")  # new code runs after a restart or a click, not because a file changed
        loader.FILE.write_text("{ half", encoding="utf-8")
        config.reread()
        self.assertEqual(config.setting("review_days"), 4)

    def test_rows_of_a_module_reach_the_page_and_go_with_it(self):
        self.module("demo", f"def read():\n    return [{ {**ROW, 'id': 'one'} !r}, {ROW!r}]\ndef tick(now):\n    open({str(self.tmp / 'tick')!r}, 'w').close()\n", on=True, talks=[["demo.example", "Reads"]])
        shutil.copytree(REAL / "hours", loader.CORE / "hours", ignore=shutil.ignore_patterns("__pycache__"))
        loader.refresh()
        gh = board.Github()
        with mock.patch("shutil.which", return_value=None):
            gh.round()
            self.assertEqual(list(gh.rows["demo"]), ["one"])
            self.assertIn("1 rows left out. row 2 without id", gh.seen["demo"]["error"])
            self.assertIn("demo", board.snapshot(gh)["checks"])
            self.assertTrue((self.tmp / "tick").exists())
            self.assertIn(["demo.example", "Reads"], board.talks())
            self.assertIn("demo", [x["name"] for x in board.about()["sources"]])
            gh.fails["demo"] = 3
            loader.save("demo", {"on": False})
            gh.round()
        self.assertNotIn("demo", {**gh.rows, **gh.seen, **gh.fails, **board.snapshot(gh)["checks"]})
        self.assertNotIn(["demo.example", "Reads"], board.talks())

    def test_a_source_of_yours_wins_over_a_module_of_that_name(self):
        self.module("tickets", "def read():\n    return []\n", on=True)
        mine = lambda: {}
        with mock.patch.object(config, "sources", return_value={"tickets": mine}):
            self.assertIs(watch.sources()["tickets"], mine)

    def test_a_switch_does_not_change_the_version(self):
        self.parts()
        before = board.version()
        loader.save("github", {"on": True, "review_days": 3})
        self.assertEqual(board.version(), before)
        self.config({**config.CFG, "work_dir": "other"})
        self.assertNotEqual(board.version(), before)

    def start(self, *args):
        """(the role of the assistant, what was printed) for one `flncli ...`."""
        role = []
        with mock.patch("agents.pick", return_value="claude"), mock.patch("agents.command", side_effect=lambda *a, **k: role.extend(a) or sys.exit(0)), \
                mock.patch("flncli.open_page"), mock.patch.object(sys, "argv", ["flncli", *args]), contextlib.redirect_stdout(io.StringIO()):
            try:
                flncli.main()
            except SystemExit as e:
                role.append(str(e))
        return next((x for x in role if "## Spend few tokens" in str(x)), role[-1] if role else "")

    def test_a_flow_a_command_and_words_for_the_role(self):
        folder = self.module("demo", f"def command(args):\n    with open({str(self.tmp / 'ran')!r}, 'w') as f:\n        f.write(' '.join(args))\n", flows={"learn": {"file": "learn.md"}})
        (folder / "learn.md").write_text("Learn", encoding="utf-8")
        (folder / "prompt.md").write_text("- Say demo", encoding="utf-8")
        loader.refresh()
        self.assertIn("Unknown: demo", self.start("demo", "a"))
        self.assertNotIn("learn", config.flows())
        plain = self.start()
        self.assertNotIn("Say demo", plain)
        loader.save("demo", {"on": True})
        self.start("demo", "a", "b")
        self.assertEqual((self.tmp / "ran").read_text(), "a b")
        self.assertEqual(config.flows()["learn"], {"name": "Learn", "file": str(folder / "learn.md")})
        role = self.start()
        self.assertLess(role.index("## Work"), role.index("- Say demo"))
        self.assertLess(role.index("- Say demo"), role.index("## Spend few tokens"))
        self.assertEqual("\n".join(x for x in role.splitlines() if "Say demo" not in x and "learn.md" not in x), "\n".join(plain.splitlines()))

    def test_notifications(self):
        self.config({"settings": {"quiet_from": 0, "quiet_to": 24}})
        self.assertTrue(board.quiet())
        self.config({"settings": {"quiet_from": 0, "quiet_to": 0}})
        self.assertFalse(board.quiet())
        self.module("notify", "def quiet(now):\n    return True\n", on=True)
        self.assertTrue(board.quiet())
        loader.save("notify", {"on": False})
        self.assertFalse(board.quiet())  # else the icon would announce everything when they are on again

    def test_tidy_and_improve_are_commands_with_and_without_a_module(self):
        with mock.patch("tidy.report", return_value="old") as report:
            self.start("tidy")
            self.assertTrue(report.called)
            self.module("tidy", f"def command(args):\n    open({str(self.tmp / 'ran')!r}, 'w').close()\n", on=True)
            report.reset_mock()
            self.start("tidy")
            self.assertEqual((report.called, (self.tmp / "ran").exists()), (False, True))
            loader.save("tidy", {"on": False})
            self.assertIn("Unknown: tidy", self.start("tidy"))


class Rules(unittest.TestCase):
    """Every module in this repository."""
    NETWORK = ("urlopen", "http.client", "import requests", "socket.", "smtplib")
    TALKS = set()  # modules that open a connection themselves; each needs "talks" in its module.json

    def test_each_module_follows_the_rules(self):
        folders = [f for f in sorted(REAL.iterdir()) if f.is_dir() and f.name != "__pycache__"]
        self.assertTrue(folders)
        for f in folders:
            with self.subTest(f.name):
                m = loader._manifest(f, False)
                self.assertNotIn("error", m)
                code = "\n".join(p.read_text(encoding="utf-8") for p in f.glob("*.py") if not p.name.startswith("test_"))
                self.assertIsNone(re.search(r"^\s*(import|from) (board|flncli_module_)", code, re.M), "a module never imports the page or another module")
                self.assertEqual(any(w in code for w in self.NETWORK), f.name in self.TALKS)
                self.assertTrue(f.name not in self.TALKS or m["talks"])
                shown = {m["title"], m["about"], *(r[k] for key, r in m["settings"].items() if key != "every" for k in ("label", "help") if r.get(k)),
                         *(o for r in m["settings"].values() for o in r.get("options", [])), *(s["name"] for s in m.get("steps", [])), *(t[1] for t in m["talks"]), *(r["about"] for r in m["install"].values()), *([m["tab"]["name"]] if "tab" in m else [])}
                self.assertEqual(shown - set(json.loads((f / "vi.json").read_text(encoding="utf-8"))), set(), "vi.json lacks these texts")


class Hours(Case):
    def setUp(self):
        super().setUp()
        shutil.copytree(REAL / "hours", loader.CORE / "hours", ignore=shutil.ignore_patterns("__pycache__"))
        loader.refresh()

    def at(self, day, hour):
        return loader.working(datetime.datetime(2030, 1, day, hour, 30))  # 2030-01-07 is a Monday

    def test_the_old_keys_still_work(self):
        self.assertEqual([self.at(7, h) for h in (8, 9, 19, 20)], [False, True, True, False])
        self.config({"settings": {"slack_from": 7, "slack_to": 10}, "days_off": ["2030-01-08..2030-01-09"]})
        self.assertEqual([self.at(7, 7), self.at(7, 10), self.at(8, 8), self.at(9, 8), self.at(10, 8)], [True, False, False, False, True])

    def test_days(self):
        self.assertEqual([loader.working(datetime.date(2030, 1, d)) for d in (11, 12, 13)], [True, False, False])
        loader.save("hours", {"days": ["sat"], "days_off": ["2030-01-19"]})
        self.assertEqual([loader.working(datetime.date(2030, 1, d)) for d in (11, 12, 19)], [False, True, False])

    def test_a_night_shift_belongs_to_the_day_it_starts(self):
        loader.save("hours", {"from": 22, "to": 6})
        self.assertEqual([self.at(7, 3), self.at(7, 12), self.at(7, 23), self.at(12, 3), self.at(12, 23)], [False, False, True, True, False])

    def test_off_means_always_and_so_does_a_failure(self):
        self.assertFalse(self.at(12, 3))
        loader.save("hours", {"on": False})
        self.assertTrue(self.at(12, 3))
        loader.save("hours", {"on": True})
        (loader.CORE / "hours" / "module.py").write_text("def working(now):\n    raise OSError\n", encoding="utf-8")
        loader._answers.clear()
        self.assertTrue(self.at(12, 3))
        self.assertIn("hours", loader.errors)

    def test_check(self):
        self.assertEqual(loader.check(), [])
        loader.save("hours", {"days": []})
        self.assertIn("no working day", loader.check()[0][2])


if __name__ == "__main__":
    unittest.main()
