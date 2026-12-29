"""The check which decides whether flncli asks for an improvement run. No agent, no page, no model."""
import datetime
import json
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import home  # noqa: E402, F401
import config  # noqa: E402
import history  # noqa: E402
import improve  # noqa: E402
import stats  # noqa: E402


class Improve(unittest.TestCase):
    def setUp(self):
        self.files = [improve.STATE, stats.LOG, stats.USED, config.LEARNED, config.STATE / ".board.log", *history.DIR.glob("*.jsonl")]
        self.was = {f: f.read_bytes() for f in self.files if f.exists()}
        for f in self.files:
            for left in range(50, -1, -1):
                try:
                    f.unlink(missing_ok=True)
                    break
                except PermissionError:  # Windows, while the page of the last test file ends
                    if not left:
                        raise
                    time.sleep(0.1)
        config.STATE.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        for f in [*self.files, *history.DIR.glob("*.jsonl"), *config.STATE.glob("improve-*.json")]:
            f.unlink(missing_ok=True)
        for f, data in self.was.items():
            f.write_bytes(data)

    def test_nothing_new_asks_nothing(self):
        self.assertFalse(improve.start())
        self.assertIn("Nothing new", improve.report())

    def test_asks_once_and_done_consumes(self):
        log = (f'Traceback (most recent call last):\n  File "{config.HOME / "board.py"}", line 7, in round\n    x()\n'
               f'  File "/somewhere/hidden-folder/sources.py", line 2, in x\nKeyError: \'secret\'\n')
        (config.STATE / ".board.log").write_text(log)
        config.LEARNED.write_text("- Fewer buttons\n")
        self.assertTrue(improve.start())
        self.assertFalse(improve.start())  # once a day
        out = improve.report()
        self.assertIn("KeyError at board.py:7 in round", out)
        self.assertIn("Fewer buttons", out)
        self.assertNotIn("secret", out)
        self.assertNotIn("hidden-folder", out)
        improve.done([])
        self.assertEqual(improve.collect()["reasons"], [])

    def test_only_the_users_own_words_about_flncli(self):
        history.DIR.mkdir(parents=True, exist_ok=True)
        at = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
        rows = [("you", "the page has too many buttons"), ("you", "answer Ana today"), ("agent", "bug in the page")]
        (history.DIR / "Z-1.jsonl").write_text("".join(json.dumps({"at": at, "by": by, "kind": "note", "text": t}) + "\n" for by, t in rows))
        self.assertEqual(improve.collect()["reasons"], ["The user wrote: the page has too many buttons"])

    def test_crash_in_a_command_keeps_no_message(self):
        try:
            config.save({"nope": "secret"})
        except ValueError as e:
            improve.crash(e)
        reasons = improve.collect()["reasons"]
        self.assertIn("ValueError at config.py", reasons[0])
        self.assertNotIn("secret", reasons[0])

    def test_done_shows_on_the_page_with_reasons(self):
        with self.assertRaises(ValueError):
            improve.done([{"what": "x"}])
        improve.done([{"what": "a button", "why": "never used", "removed": True}])
        item = json.loads((config.STATE / f"improve-{datetime.date.today()}.json").read_text())
        self.assertEqual((item["did"][0]["what"], item["turn"]), ("Removed: a button", "you"))


    def test_internal_numbers_trigger_and_are_summed_up(self):
        stats.log("fail", source="github", error="TimeoutError")
        for _ in range(3):
            stats.log("tokens", why="run", model="haiku", input=10, output=0, cached=0, written=0)
        out = improve.report()
        self.assertIn("github: TimeoutError", out)
        self.assertIn("3 of 3 model jobs failed or answered nothing", out)
        self.assertIn("run haiku: cost", out)
        self.assertIn("Data: ", out)
        improve.done([])
        self.assertEqual(improve.collect()["reasons"], [])

    def test_a_strong_model_costs_more_and_names_of_one_model_are_one(self):
        run = {"input": 1000, "output": 200}
        cost = [improve._cost({**run, "model": m}) for m in ("haiku", "sonnet", "opus", "", "unheard-of")]
        self.assertLess(cost[0], cost[1])
        self.assertLess(cost[1], cost[2])
        self.assertEqual(cost[3], cost[4])
        self.assertEqual({improve._family(m) for m in ("haiku", "claude-haiku-4-5", "us.anthropic.claude-haiku-4-5-v1:0")}, {"haiku"})

    def test_off_asks_nothing_but_errors_are_still_kept(self):
        config.LEARNED.write_text("- Fewer buttons\n")
        for off in ({"improve": False}, {"modules": {"improve": {"on": False}}}):
            with mock.patch.dict(config.CFG, off):
                self.assertFalse(improve.start())
                try:
                    config.save({"nope": 1})
                except ValueError as e:
                    improve.crash(e)
        self.assertEqual([x["kind"] for x in stats._lines(stats.LOG)], ["crash", "crash"])
        self.assertTrue(improve.start())


if __name__ == "__main__":
    unittest.main()
