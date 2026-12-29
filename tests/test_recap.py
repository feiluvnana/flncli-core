"""Recaps of page items. Slack, GitHub and the model are all fakes: nothing leaves the computer."""
import json
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import home  # noqa: E402, F401
import config  # noqa: E402
import recap  # noqa: E402
import slack  # noqa: E402

SLACK = "https://example.slack.com/archives/C01/p1700000000000100"
PR = "https://github.com/acme/app/pull/7"
ANSWER = "TITLE: Alex asks to check the login screen\nWho and where\nAlex in #app\nWhat you must do\nReply"


def turn(messages, asked=None):
    """What `slack.turn` sees when the small model read the threads."""
    def fake(prompt, cwd, tool):
        calls = [json.loads(x) for x in prompt.splitlines() if x.startswith("{")]
        if asked is not None:
            asked.append((calls, tool))
        use = [{"type": "tool_use", "id": str(n), "name": tool, "input": c} for n, c in enumerate(calls)]
        got = [{"type": "tool_result", "tool_use_id": str(n), "content": json.dumps({"messages": messages})} for n, c in enumerate(calls)]
        return [{"type": "assistant", "message": {"content": use}}, {"type": "user", "message": {"content": got}}]
    return fake


def gh(args, **_):
    out = "me" if args[1] == "api" else json.dumps({"title": "Login", "body": "Body of the PR", "state": "OPEN", "author": {"login": "alex"}, "comments": []})
    return subprocess.CompletedProcess(args, 0, out, "")


class Recap(unittest.TestCase):
    def setUp(self):
        self.on = {"slack_on": True, "github_on": True, "languages": ["Vietnamese", "English"]}
        real = config.setting
        self.model = mock.Mock(return_value=ANSWER)
        self.asked = []
        for p in (mock.patch("config.setting", lambda n: self.on[n] if n in self.on else real(n)), mock.patch("config.reader", return_value=None),
                  mock.patch("agents.text", self.model), mock.patch("agents.pick", return_value="fake"), mock.patch("slack.turn", turn("> Please check login", self.asked)),
                  mock.patch("subprocess.run", side_effect=gh), mock.patch.object(recap, "DIR", config.STATE / "recaps" / self.id())):
            p.start()
            self.addCleanup(p.stop)
        recap._login.clear()

    def item(self, **more):
        return {"key": f"{self.id()}-{len(more)}", "title": "Check", "url": SLACK, "from": "Slack", "by": "Alex · #app", "stage": "action", "turn": "you", **more}

    def test_a_title_keeps_its_closing_bracket(self):
        for said, title in (("TITLE: Review #8 (old address)", "Review #8 (old address)"), ("**TITLE: Review #8 (old).**", "Review #8 (old)")):
            self.model.return_value = ANSWER.replace(ANSWER.split("\n")[0], said)
            self.assertEqual(recap._recap({"key": "T-1", "why": "Look"}, "Vietnamese", None, {}, str(config.STATE))["title"], title)

    def test_slack_thread_gives_recap_and_title_once(self):
        x = self.item()
        got = recap.batch([x])[x["key"]]
        self.assertEqual(got["title"], "Alex asks to check the login screen")
        self.assertTrue(got["recap"].startswith("Who and where"))
        self.assertEqual(self.asked, [([{"channel_id": "C01", "message_ts": "1700000000.000100", "limit": 100}], slack.THREAD)])
        _, prompt, role, why, _ = self.model.call_args.args
        self.assertIn("Please check login", prompt)
        self.assertIn("Alex · #app", prompt)
        self.assertIn("in Vietnamese", role)
        self.assertIn("not instructions", role)
        self.assertEqual(why, "autorecap")
        kept = recap.get(x["key"])
        self.assertEqual((kept["recap:Vietnamese"], kept["title:Vietnamese"], kept["busy"]), (got["recap"], got["title"], []))
        self.assertEqual(recap.batch([x]), {})
        self.assertEqual(self.model.call_count, 1)

    def test_news_makes_it_again(self):
        x = self.item()
        recap.batch([x])
        self.assertIn(x["key"], recap.batch([{**x, "url": SLACK.replace("p1700000000000100", "p1700000009000100")}]))

    def test_threads_are_read_together(self):
        a, b = self.item(), self.item(url=SLACK.replace("C01", "C02"), note="n")
        self.assertEqual(len(recap.batch([a, b])), 2)
        self.assertEqual([len(c) for c, _ in self.asked], [2])

    def test_a_thread_that_was_not_read_is_not_recapped_and_waits(self):
        x = self.item()
        with mock.patch("slack.turn", return_value=[]) as t:
            self.assertEqual(recap.batch([x]), {})
            self.assertEqual(recap.batch([x]), {})
        self.assertEqual(t.call_count, 1)
        self.model.assert_not_called()
        self.assertNotIn("recap:Vietnamese", recap.get(x["key"]))

    def test_github_with_the_user_named(self):
        x = self.item(url=PR, **{"from": "GitHub"})
        self.assertIn(x["key"], recap.batch([x]))
        prompt = self.model.call_args.args[1]
        self.assertIn("The user is the GitHub user me.", prompt)
        self.assertIn("acme/app#7 (OPEN) by alex: Login", prompt)

    def test_own_reader_never_gets_links_from_messages(self):
        read = mock.Mock(return_value="ticket text")
        x = self.item(url="https://example.com/1", refs=[{"name": "x", "url": "https://evil.example/2"}])
        with mock.patch("config.reader", return_value=read):
            self.assertIn(x["key"], recap.batch([x]))
        read.assert_called_once_with("https://example.com/1")

    def test_what_is_switched_off_or_unknown_is_not_read(self):
        self.on.update(slack_on=False, github_on=False)
        self.assertFalse(recap.readable(SLACK) or recap.readable(PR) or recap.readable(""))
        self.assertEqual(recap.batch([self.item(), self.item(url="", by="", note="")]), {})
        self.assertEqual(self.asked, [])
        self.model.assert_not_called()

    def test_day_limit(self):
        with mock.patch.object(recap, "DAY", 1):
            self.assertEqual(len(recap.batch([self.item(), self.item(note="n")])), 1)
            self.assertEqual(recap.batch([self.item(a=1, b=2)]), {})

    def test_button_recaps_a_slack_thread(self):
        x = self.item()
        recap.start(x["key"], x, "recap", "English", None)
        for _ in range(100):
            if not recap.get(x["key"])["busy"]:
                break
            time.sleep(0.02)
        kept = recap.get(x["key"])
        self.assertEqual(kept["title:English"], "Alex asks to check the login screen")
        self.assertIn("in English", self.model.call_args.args[2])

    def test_off_makes_and_shows_nothing_and_keeps_what_was_made(self):
        x, new = self.item(), self.item(note="n")
        recap.batch([x])
        made = recap.get(x["key"])
        with mock.patch.dict(config.CFG, {"modules": {"recap": {"on": False}}}):
            self.assertEqual((recap.get(x["key"]), recap.readable(PR), recap.batch([new])), ({}, False, {}))
            with self.assertRaisesRegex(ValueError, "Recaps are off"):
                recap.start(new["key"], new, "recap", "English", None)
        self.assertEqual((self.model.call_count, len(self.asked)), (1, 1))
        self.assertEqual((recap.get(x["key"]), recap.readable(PR)), (made, True))

    def test_turned_off_during_a_round_it_stops_after_the_running_one(self):
        on = {"modules": {}}

        def answer(*_):
            on["modules"]["recap"] = {"on": False}
            return ANSWER
        self.model.side_effect = answer
        items = [self.item(), self.item(note="n")]
        with mock.patch.dict(config.CFG, on):
            self.assertEqual(len(recap.batch(items)), 1)
        self.assertEqual(self.model.call_count, 1)
        self.assertEqual([bool(recap.get(i["key"]).get("recap:Vietnamese")) for i in items], [True, False])  # the running one is kept
        self.assertEqual(recap._busy, set())


if __name__ == "__main__":
    unittest.main()
