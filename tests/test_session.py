"""flncli as the parent of the agent: the same as a direct start, and a fresh chat when the old one is long. The agent is a small made-up program in a pseudo terminal."""
import json
import os
import re
import select
import signal
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from home import CORE, ROOT  # noqa: E402
import agents  # noqa: E402
import board  # noqa: E402
import config  # noqa: E402
import helpers  # noqa: E402
import session  # noqa: E402
import stats  # noqa: E402
import system  # noqa: E402

AGENT = '''
import os, signal, sys, termios, time
say = lambda *a: print("AGENT", *a, flush=True)
signal.signal(signal.SIGWINCH, lambda *a: say("size", os.get_terminal_size(0).columns))
signal.signal(signal.SIGINT, lambda *a: say("interrupt"))
signal.signal(signal.SIGCONT, lambda *a: say("goes on"))
def end(*a):
    say("ends politely")
    sys.exit(5)
signal.signal(signal.SIGTERM, end)
say("ready", os.getpid(), os.environ.get("BASH_MAX_OUTPUT_LENGTH", "-"), "known" if os.environ.get("FLNCLI_CHAT") == str(os.getpid()) else "unknown")
if "raw" in sys.argv:
    mode = termios.tcgetattr(0)
    mode[3] &= ~(termios.ECHO | termios.ICANON | termios.ISIG)
    termios.tcsetattr(0, termios.TCSANOW, mode)
if "code" in sys.argv: sys.exit(7)
if "killed" in sys.argv: signal.signal(signal.SIGTERM, signal.SIG_DFL); os.kill(os.getpid(), signal.SIGTERM)
if "stop" in sys.argv: os.kill(os.getpid(), signal.SIGSTOP)
for _ in range(300): time.sleep(0.1)
'''
# a small shell with job control, because a program without one above it cannot be stopped with Ctrl-Z
SHELL = '''
import os, signal, sys, time
signal.signal(signal.SIGTTOU, signal.SIG_IGN)
pid = os.fork()
if not pid:
    os.setpgid(0, 0)
    time.sleep(0.2)
    signal.signal(signal.SIGTTOU, signal.SIG_DFL)
    os.execv(sys.executable, [sys.executable, "-X", "utf8", sys.argv[1], *sys.argv[2:]])
os.setpgid(pid, pid); os.tcsetpgrp(0, pid)
print("SHELL started", pid, flush=True)
while True:
    _, s = os.waitpid(pid, os.WUNTRACED)
    if os.WIFSTOPPED(s):
        os.tcsetpgrp(0, os.getpgrp()); print("SHELL stopped", flush=True); time.sleep(0.3)
        os.tcsetpgrp(0, pid); os.killpg(pid, signal.SIGCONT)
        continue
    os.tcsetpgrp(0, os.getpgrp())
    print("SHELL ended", "signal" if os.WIFSIGNALED(s) else "code", os.WTERMSIG(s) if os.WIFSIGNALED(s) else os.WEXITSTATUS(s), flush=True)
    break
'''
RUN = f'''
import sys
sys.path.insert(0, {str(CORE)!r})
from pathlib import Path
import session, system
folder = Path(sys.argv[1])
if "fresh" in sys.argv:
    session.EVERY, session.APART, session.why_not = 0.2, 0.5, lambda *a: ""
    session.used = lambda path: (91234, True)
    system.HOME = folder
session.agents.environment = lambda name: {{"BASH_MAX_OUTPUT_LENGTH": "12000"}}
session.run([sys.executable, str(folder / "agent.py"), *sys.argv[2:]], "old-chat", "fake", ["--model", "small"])
'''
FLNCLI = 'import os, sys, termios\nprint("NEXT", sys.argv[1:], "since" if float(os.environ["FLNCLI_SINCE"]) else "", bool(termios.tcgetattr(0)[3] & termios.ECHO), flush=True)\nsys.exit(3)\n'


@unittest.skipIf(system.WINDOWS, "Windows starts the agent directly")
class Terminal(unittest.TestCase):
    def start(self, *how):
        import pty
        folder = Path(tempfile.mkdtemp()).resolve()
        for name, text in (("agent.py", AGENT), ("shell.py", SHELL), ("run.py", RUN), ("flncli.py", FLNCLI)):
            (folder / name).write_text(text)
        pid, self.fd = pty.fork()
        if not pid:
            os.execv(sys.executable, [sys.executable, str(folder / "shell.py"), str(folder / "run.py"), str(folder), *how])
        self.text = ""
        self.addCleanup(self.close, pid)
        return self

    def close(self, pid=0):
        for f in (lambda: os.close(self.fd), lambda: pid and os.kill(pid, signal.SIGKILL), lambda: pid and os.waitpid(pid, 0)):
            try:
                f()
            except OSError:
                pass

    def see(self, what, seconds=15):
        """Read until this pattern came, and give its first group."""
        end = time.time() + seconds
        while not (m := re.search(what, self.text)):
            if time.time() > end:
                self.fail(f"{what!r} did not come: {self.text!r}")
            if select.select([self.fd], [], [], 0.2)[0]:
                try:
                    self.text += os.read(self.fd, 65536).decode(errors="replace")
                except OSError:
                    break
        self.assertTrue(m, self.text)
        self.text = self.text[m.end():]
        return m[1] if m.groups() else m[0]

    def test_it_ends_like_the_agent(self):
        self.start("code").see("SHELL ended code 7")
        self.start("killed").see("SHELL ended signal 15")

    def test_the_agent_has_the_terminal(self):
        import fcntl
        import struct
        import termios
        self.start().see(r"AGENT ready \d+ 12000 known")  # the page asks whether this process still lives
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 133, 0, 0))
        self.see("AGENT size 133")
        os.write(self.fd, b"\x03")  # Ctrl-C ends neither of them when the agent does not want to
        self.see("AGENT interrupt")
        time.sleep(0.3)
        os.write(self.fd, b"\x03")
        self.see("AGENT interrupt")

    def test_suspend_and_go_on(self):
        self.start().see("AGENT ready")
        for _ in range(2):
            os.write(self.fd, b"\x1a")  # Ctrl-Z
            self.see("SHELL stopped")
            self.see("AGENT goes on")
        self.start("raw", "stop").see("SHELL stopped")  # an agent which reads the keys itself stops only itself
        self.see("AGENT goes on")

    def test_a_signal_for_flncli_is_one_for_the_agent(self):
        pid = int(self.start().see(r"SHELL started (\d+)"))
        self.see("AGENT ready")
        os.kill(pid, signal.SIGTERM)
        self.see("AGENT ends politely")
        self.see("SHELL ended code 5")

    def test_a_closed_terminal_ends_both(self):
        pid = int(self.start().see(r"SHELL started (\d+)"))
        agent = int(self.see(r"AGENT ready (\d+)"))
        self.close()
        for p in (pid, agent):
            for _ in range(100):
                try:
                    os.kill(p, 0)
                except ProcessLookupError:
                    break
                time.sleep(0.1)
            else:
                os.kill(p, signal.SIGKILL)
                self.fail("it still runs")

    def test_a_fresh_chat_starts_by_itself(self):
        self.start("raw", "fresh").see("AGENT ready")
        self.see("AGENT ends politely")
        self.see(r"that chat was long \(91k tokens\).*claude --resume old-chat")
        self.see(re.escape("NEXT ['--no-open', '--agent', 'fake', '--model', 'small'] since True"))  # the terminal shows again what is typed
        self.see("SHELL ended code 3")


class Words(unittest.TestCase):
    def test_a_fresh_chat_starts_no_sweep(self):
        import flncli
        got = []
        flows = {"work": {"name": "Work", "file": "flows/work.md", "modes": {"morning": "What I must do today"}, "default": "morning"}}
        with mock.patch.dict(config.CFG, {"flows": flows}), mock.patch.object(flncli, "agents", agents, create=True), mock.patch.object(flncli, "open_page", lambda *a: None), mock.patch.object(flncli, "new_chat", lambda *a: ["--id", "c-1"]), mock.patch.object(session, "possible", lambda n: True), \
             mock.patch.object(session, "run", lambda line, *a: got.append(" ".join(line))), mock.patch.object(system, "become", lambda *a: None), mock.patch.object(board, "sweep_starts") as swept, mock.patch.object(sys, "argv", ["flncli.py", "--agent", "fake"]):
            flncli.main()
            self.assertIn("for: morning", got[-1])
            swept.assert_called_once()
            with mock.patch.dict(os.environ, {"FLNCLI_SINCE": "5"}):
                flncli.main()
        swept.assert_called_once()
        self.assertNotIn("morning", got[-1].partition("Follow it for")[2])
        self.assertIn("flncli board resume", got[-1])


class Last(unittest.TestCase):
    def test_a_question_anywhere_in_the_last_words_is_open(self):
        path = Path(tempfile.mkdtemp()) / "c.jsonl"
        for text, done in (("Which one?\n1. Merge\n2. Keep both", False), ("Shall I drop it, or keep it? Tell me and I go on.", False), ("どちらですか？ 教えてください", False), ("Done. See https://example.com/a?b=1 for it.", True), ("All is done.", True)):
            path.write_text(json.dumps({"type": "assistant", "message": {"stop_reason": "end_turn", "content": [{"type": "text", "text": text}]}}) + "\n")
            self.assertIs(session.used(path)[1], done, text)


@unittest.skipIf(system.WINDOWS, "Windows starts the agent directly")
class When(unittest.TestCase):
    """The old chat stays unless everything is clear."""
    def setUp(self):
        import pty
        home = Path(tempfile.mkdtemp())
        for p in (mock.patch.dict(os.environ, {"HOME": str(home)}), mock.patch.object(stats, "LOG", home / "log.jsonl"), mock.patch.object(board, "SD", home / "state"), mock.patch.object(board, "LISTEN", home / "state" / ".listening"),
                  mock.patch.object(board, "READ_LATER", home / "state" / ".events"), mock.patch.object(board, "held", lambda: self.holds)):
            p.start()
            self.addCleanup(p.stop)
        (home / "state").mkdir()
        self.holds, self.chat = [], helpers.folder() / "c-1.jsonl"
        self.chat.parent.mkdir(parents=True)
        self.write(90_000)
        board.LISTEN.write_text("token c-1")
        master, self.tty = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, self.tty)
        self.typed(20)

    def typed(self, minutes):
        self.key = time.time() - minutes * 60
        os.utime(os.ttyname(self.tty), (self.key, self.key))

    def write(self, tokens, text="Done.", stop="end_turn", *after, silent=5):
        row = {"type": "assistant", "message": {"model": "m", "stop_reason": stop, "usage": {"input_tokens": 1, "cache_read_input_tokens": tokens - 1}, "content": [{"type": "text", "text": text}]}}
        self.chat.write_text("".join(json.dumps(x) + "\n" for x in ({"type": "user", "message": {"content": "hi"}}, row, *after)))
        os.utime(self.chat, (time.time() - silent * 60,) * 2)

    def why(self, since=0):
        return session.why_not("c-1", since, self.tty)

    def test_only_when_everything_is_clear(self):
        self.assertEqual(self.why(), "")
        self.write(70_000)
        self.assertEqual(self.why(), "short enough")
        self.write(90_000, "Done.", "end_turn", {"type": "system", "subtype": "compact_boundary"})
        self.assertEqual(self.why(), "short enough")  # it was just summarized
        self.write(90_000, silent=1)
        self.assertEqual(self.why(), "the chat is at work")
        for how in (("Which one do you want?",), ("Run it", "tool_use"), ("Done.", "end_turn", {"type": "user", "message": {"content": "next"}})):
            self.write(90_000, *how)
            self.assertEqual(self.why(), "the chat waits for something")
        self.write(90_000)
        self.typed(5)
        self.assertEqual(self.why(), "the user typed")
        self.typed(20)
        self.assertEqual(self.why(since=time.time()), "this terminal does not say when the user typed")
        self.chat.unlink()
        self.assertIn("not clear", self.why())

    def test_nothing_runs_or_waits(self):
        board.LISTEN.write_text("token c-2")  # another chat listens, or this one was cleared
        self.assertEqual(self.why(), "the chat does not listen")
        board.LISTEN.write_text("token c-1")
        team = self.chat.with_suffix("") / "subagents"
        team.mkdir(parents=True)
        (team / "agent-1.jsonl").write_text(json.dumps({"type": "user", "timestamp": "2030-01-01T00:00:00Z", "message": {"content": "Do AB-1"}}) + "\n")
        self.assertEqual(self.why(), "a helper runs")
        os.utime(team / "agent-1.jsonl", (time.time() - 3600,) * 2)
        self.assertEqual(self.why(), "a helper runs")  # it may wait for a yes in the terminal
        os.utime(team / "agent-1.jsonl", (time.time() - 13 * 3600,) * 2)
        self.assertEqual(self.why(), "")
        self.holds = ["AB-1"]
        self.assertEqual(self.why(), "an Allow is not used yet")
        self.holds = []
        (board.SD / "AB-1.json").write_text(json.dumps({"key": "AB-1", "title": "x", "stage": "code", "turn": "claude", "seq": 1, "seen": 0, "inbox": [{"seq": 1, "type": "note", "at": board.now()}]}))
        self.assertEqual(self.why(), "something is not read yet")
        (board.SD / "AB-1.json").unlink()
        board.READ_LATER.write_text(json.dumps([{"chat": "c-1", "events": []}]))
        self.assertEqual(self.why(), "something is not read yet")
        board.READ_LATER.unlink()
        (board.SD / board.guard.FAILED).write_text("{}")
        self.assertEqual(self.why(), "the chat stopped with an error")
        (board.SD / board.guard.FAILED).unlink()
        with mock.patch.dict(config.CFG, {"modules": {"assistant": {"fresh": False}}}):
            self.assertEqual(self.why(), "turned off")

    def test_a_key_press_is_seen(self):
        """The system writes down when a program read from the terminal."""
        self.assertLess(os.stat(os.ttyname(self.tty)).st_atime, time.time() - 600)
        import pty
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        old = time.time() - 3600
        os.utime(os.ttyname(slave), (old, old))
        os.write(master, b"a\n")
        os.read(slave, 10)
        self.assertGreater(os.stat(os.ttyname(slave)).st_atime, time.time() - 30)


if __name__ == "__main__":
    unittest.main()
