"""What the assistant and its helpers cost, and how it is counted. Standard library only, no agent needed."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import home  # noqa: E402, F401
import agents  # noqa: E402
import config  # noqa: E402
import flncli  # noqa: E402
import stats  # noqa: E402


def answer(id, new, read, out, model="claude-opus-5-6"):
    return {"type": "assistant", "timestamp": "2030-01-02T03:04:05Z", "message": {"id": id, "model": model, "usage": {
        "input_tokens": 1, "cache_creation_input_tokens": new - 1, "cache_read_input_tokens": read, "output_tokens": out}}}


class Tokens(unittest.TestCase):
    def test_chat_gets_light_helpers(self):
        with mock.patch("agents.system.is_script", return_value=False):
            line = agents.command("claude", "chat", "hi", "role", "normal")
            names = agents.helper_names("claude")
        light = json.loads(line[line.index("--agents") + 1])
        light.pop(line[line.index("--agent") + 1])
        self.assertEqual({k: v["model"] for k, v in light.items()}, {"flncli-read": "haiku", "flncli-work": "sonnet", "flncli-check": "opus"})
        for k, h in light.items():
            self.assertTrue(h["prompt"] and h["description"])
            self.assertIn(k, names)
        self.assertFalse({"Edit", "Write"} & {*light["flncli-read"]["tools"], *light["flncli-check"]["tools"]})

    def test_the_chat_itself_can_only_hand_out_work(self):
        """What it reads stays in it all day, so it has no tool to read or change a file. A skill of the user runs in the chat and needs all of them."""
        with mock.patch("agents.system.is_script", return_value=False):
            line, full = (agents.command("claude", "chat", "hi", "role", "normal", full=f) for f in (False, True))
        own = json.loads(line[line.index("--agents") + 1])[line[line.index("--agent") + 1]]
        self.assertIn("Agent", own["tools"])
        self.assertFalse({"Read", "Grep", "Glob", "Edit", "Write", "WebFetch", "Skill"} & {*own["tools"]})
        self.assertNotIn("model", own)  # the user chooses it in Settings
        self.assertNotIn("--agent", full)
        self.assertNotIn(agents.MAIN, json.loads(full[full.index("--agents") + 1]))

    def test_no_helpers_no_option(self):
        with mock.patch("agents.system.is_script", return_value=False), mock.patch.dict(agents.ALL["claude"]):
            del agents.ALL["claude"]["helpers"], agents.ALL["claude"]["main"]
            line = agents.command("claude", "chat", "hi", "role", "normal")
        self.assertFalse({"--agents", "--agent"} & {*line})
        self.assertNotIn("{}", line)

    def test_role_is_filled_in(self):
        seen = {}
        with mock.patch("agents.pick", return_value="claude"), mock.patch("agents.command", side_effect=lambda *a, **k: seen.update(a=a) or sys.exit(0)), \
                mock.patch("flncli.open_page"), mock.patch.object(sys, "argv", ["flncli"]):
            with self.assertRaises(SystemExit):
                flncli.main()
        role = next(x for x in seen["a"] if isinstance(x, str) and "## Spend few tokens" in x)
        self.assertNotRegex(role, r"\{(flows|models|helpers|languages|core|home)\}")
        self.assertIn(", ".join(config.setting("languages")), role)

    def test_helpers_have_room_to_work(self):
        """The helpers of the chat get its limit. One starts with up to 45k tokens, and at 100k it was compacted again and again until it stopped."""
        chat = agents.ALL["claude"]["chat"]
        self.assertGreaterEqual(int(chat[chat.index("--autocompact") + 1]), 150_000)

    def test_every_start_is_a_new_chat(self):
        seen = []
        for _ in range(2):
            with mock.patch("agents.pick", return_value="claude"), mock.patch("agents.command", side_effect=lambda *a, **k: seen.append(a) or sys.exit(0)), \
                    mock.patch("flncli.open_page"), mock.patch.object(sys, "argv", ["flncli"]):
                with self.assertRaises(SystemExit):
                    flncli.main()
        first, second = (next(x for x in a if isinstance(x, list)) for a in seen)
        self.assertEqual((first[0], second[0]), ("--session-id", "--session-id"))
        self.assertNotEqual(first[1], second[1])

    def test_job_has_the_real_model_name(self):
        with mock.patch("stats.log") as log:
            stats.usage("claude", "haiku", {"usage": {"input_tokens": 1, "output_tokens": 2}, "modelUsage": {
                "claude-haiku-5-5-20301001": {"outputTokens": 9}, "claude-opus-5-6[1m]": {"outputTokens": 1}}}, "x")
        self.assertEqual(log.call_args.kwargs["model"], "haiku-5-5")
        self.assertEqual(stats._name("claude-opus-5-6-20301001[1m]"), "opus-5-6")

    def test_start_and_summaries_are_counted_once(self):
        f = Path(tempfile.mkdtemp()) / "a.jsonl"
        full = {"type": "system", "subtype": "compact_boundary"}
        f.write_text("\n".join(json.dumps(x) for x in (answer("m1", 100, 20, 1), answer("m1", 100, 20, 7), answer("m2", 5, 120, 3), full, answer("m3", 50, 10, 2), answer("m3", 50, 10, 4))))
        rows = stats._chat(f)
        self.assertEqual([r["output"] for r in rows], [7, 3, 4])
        self.assertEqual([(r.get("chats"), r.get("start"), r.get("full")) for r in rows], [(1, 120, None), (None, None, None), (None, None, 1)])


if __name__ == "__main__":
    unittest.main()
