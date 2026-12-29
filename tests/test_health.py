"""The short list of what is not healthy now: the same on the page and in `flncli check`, and empty when all is well."""
import datetime
import json
import os
import shutil
import sys
import time
import unittest
from collections import namedtuple
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from home import CORE  # noqa: E402
import board  # noqa: E402
import config  # noqa: E402
import health  # noqa: E402
import repair  # noqa: E402
import test_page_modules  # noqa: E402
from test_reliable import Clean  # noqa: E402

SD, WORDS = board.SD, json.loads((CORE / "lang" / "vi.json").read_text(encoding="utf-8"))
ago = lambda hours: (datetime.datetime.now().astimezone() - datetime.timedelta(hours=hours)).isoformat(timespec="seconds")


class Health(Clean):
    def setUp(self):
        super().setUp()
        self.gh = board.Github()
        self.gh.looked = board.now()
        SD.mkdir(exist_ok=True)

    def ids(self, gh="mine"):
        rows = health.now(self.gh if gh == "mine" else gh)
        for x in rows:
            self.assertEqual(set(x), {"id", "what", "do", "since"})
            self.assertNotEqual(board.say(x["what"], WORDS), x["what"] if not x["what"].startswith("flncli.json: ") else None)  # every line has its Vietnamese
            if not x["id"].startswith(("part:", "icon")):  # there it is the error itself
                self.assertNotEqual(board.say(x["do"], WORDS), x["do"])
        return {x["id"]: x for x in rows}

    def test_all_is_well(self):
        self.assertEqual(health.now(self.gh), [])
        self.assertEqual(health.now(None), [])

    def test_each_fault_is_in_the_list_and_goes_with_its_cause(self):
        gh = self.gh
        gh.fails, gh.since = {"slack": 3, "check": 4, "short": 1}, {"slack": ago(5)}
        gh.parts = {n: {"since": ago(1), "error": "ValueError: x"} for n in ("news", "remembering news", "finished work", "routines", "tools", "the backup", "tidying", "improving", "recaps", "the list of news")}
        gh.shown = {"since": ago(1), "error": "TypeError: x"}
        gh.thread = mock.Mock(is_alive=lambda: False)
        (SD / "BAD-3.json").write_text("{")
        old = SD / "backup" / "2020-01-01.zip"
        old.parent.mkdir(exist_ok=True)
        old.write_text("")
        os.utime(old, (time.time() - 3 * 86400,) * 2)
        repair.DAMAGED.mkdir(parents=True, exist_ok=True)
        (repair.DAMAGED / f"watch-{datetime.datetime.now():%Y%m%d-%H%M%S}.json").write_text("")
        (repair.DAMAGED / "news-20200101-000000.json").write_text("")  # long ago
        with mock.patch.dict(config.WRONG, {"file": "line 3, column 1: x", "parts": ["agents must be an object"]}), mock.patch.object(health.shutil, "disk_usage", lambda p: namedtuple("D", "free")(90_000_000)):
            got = self.ids()
            self.assertEqual(set(self.ids(None)), {"disk", "setup", "setup:0", "item:BAD-3", "backup", "own:watch.json"})
        self.assertEqual(set(got), {"disk", "setup", "setup:0", "check", "source:slack", "source:check", *(f"part:{n}" for n in gh.parts), "icon", "item:BAD-3", "backup", "own:watch.json"})
        self.assertEqual(got["source:slack"]["since"], gh.since["slack"])
        self.assertIn("flncli board repair BAD-3", got["item:BAD-3"]["do"])
        self.assertIn("90 MB", got["disk"]["what"])
        gh.fails, gh.parts, gh.shown, gh.thread = {}, {}, {}, None
        gh.rescue = {"at": ago(0.5), "step": ""}
        self.assertEqual(list(self.ids())[0], "check")
        gh.rescue["at"] = ago(2)
        gh.looked = ago(9)  # the computer slept: the first check makes the backup
        (SD / "BAD-3.json").unlink()
        self.assertEqual(list(self.ids()), ["own:watch.json"])

    def test_the_page_and_the_icon_get_it(self):
        (SD / "BAD-4.json").write_text("{")
        snap = board.snapshot(self.gh)
        self.assertEqual([x["id"] for x in snap["health"]], ["item:BAD-4"])
        if not shutil.which("node"):
            self.skipTest("needs node")
        shown = test_page_modules.run('sel="today";draw(true);return $("stamp").innerHTML', test_page_modules.ALL, health=[*snap["health"], {"id": "x", "what": "<b>", "do": "", "since": ""}])
        self.assertIn("flncli board repair BAD-4", shown)
        self.assertIn("&lt;b&gt;", shown)
        self.assertNotIn("details", test_page_modules.run('sel="today";draw(true);return $("stamp").innerHTML||""', test_page_modules.ALL, health=[]))


if __name__ == "__main__":
    unittest.main()
