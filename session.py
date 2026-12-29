"""A fresh chat by itself. A long chat costs more with every message and forgets more, and everything that matters is on the page.

flncli stays the parent of the agent, which keeps the terminal and does not notice: both are in one process group, so Ctrl-C, a new window
size, Ctrl-Z and a closed terminal reach the agent as if it had been started directly. When the chat is long and nothing runs or waits,
flncli ends it and starts itself again, so there is a new one, which goes on with `flncli board resume`. When anything is unclear, the old chat stays."""
import json
import os
import re
import select
import signal
import sys
import time

import agents
import board
import config
import helpers
import stats
import system

EVERY = 15  # seconds between two looks
TYPED = 10 * 60  # seconds without a key press
SILENT = 2 * 60  # seconds without a new line in the chat
APART = 30 * 60  # seconds between two fresh chats
KILLED = 12 * 3600  # seconds without a sign after which a helper that never said its last word does not run any more
ENDS = () if system.WINDOWS else (signal.SIGTERM, signal.SIGHUP)
CLEAN = "\x1b[?1000l\x1b[?1002l\x1b[?1003l\x1b[?1006l\x1b[?1004l\x1b[?2004l\x1b[<u\x1b[>4;0m\x1b[?25h\x1b[0m"  # mouse, focus, paste and keyboard modes off, cursor on


def possible(name):
    """Only for an agent whose chats flncli can read, in a real terminal, on a system with process groups."""
    return bool(not system.WINDOWS and agents.ALL[name].get("fresh") and sys.stdin.isatty() and sys.stdout.isatty())


def used(path):
    """(tokens in the chat now, whether it has said its last word), from the end of its file. (0, False) when that is not clear."""
    size, last = path.stat().st_size, None
    with path.open("rb") as f:
        f.seek(max(0, size - helpers.TAIL))
        lines = f.read().split(b"\n")
    tokens = 0
    for line in lines:
        try:
            d = json.loads(line)
        except ValueError:  # the start is cut off, or the end is not written yet
            continue
        if not isinstance(d, dict) or d.get("isSidechain"):
            continue
        if d.get("type") == "system" and d.get("subtype") == "compact_boundary":
            tokens = 0
        if d.get("type") in ("user", "assistant"):
            last = d
            u = (d.get("message") or {}).get("usage")
            if d["type"] == "assistant" and isinstance(u, dict) and not str(d["message"].get("model")).startswith("<"):
                tokens = sum(u.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens"))
    if not last or last["type"] != "assistant" or last["message"].get("stop_reason") != "end_turn":
        return tokens, False
    said = "".join(x.get("text") or "" for x in last["message"].get("content") or [] if isinstance(x, dict) and x.get("type") == "text")
    return tokens, not re.search(r"\?(?!\w)|？", said)  # a question to the user may still be open


def listens(chat):
    """`wait` of this very chat runs. After /clear or /resume it is another chat, and then nothing is clear any more."""
    try:
        return board.age(board.LISTEN) < 10 and board.LISTEN.read_text().split()[1:] == [chat]
    except OSError:
        return False


def why_not(chat, since=0, terminal=0):
    """What speaks against a fresh chat now, or "" and nothing does. The cheap questions come first."""
    try:
        path = helpers.folder() / f"{chat}.jsonl"
        if not agents.setting("fresh", False):
            return "turned off"
        if time.time() - path.stat().st_mtime < SILENT:
            return "the chat is at work"
        tokens, ended = used(path)
        if tokens < agents.setting("fresh_tokens", 80000):
            return "short enough"
        if not ended:
            return "the chat waits for something"
        key = os.stat(os.ttyname(terminal)).st_atime  # the last time that a program read a key press
        if key < since - TYPED:
            return "this terminal does not say when the user typed"
        if time.time() - key < TYPED:
            return "the user typed"
        if not listens(chat):
            return "the chat does not listen"
        if any(not h["finished"] and time.time() - board.watch.when(h["at"]) < KILLED for h in helpers.look(chat=chat)):  # a silent one may wait for a yes in the terminal
            return "a helper runs"
        if any(board.unread(board.load(p)) for p in board.SD.glob("*.json") if p.name != "improve.json") or any(b.get("chat") == chat and not b.get("seen") for b in board.notes_of(board.READ_LATER, [])):
            return "something is not read yet"
        if board.held():
            return "an Allow is not used yet"
        return "" if not (board.SD / board.guard.FAILED).exists() else "the chat stopped with an error"
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        return f"not clear: {type(e).__name__}"


def start(line, more):
    """The agent as a child in this process group. It gets the signals as a program that a shell starts."""
    args = system.program(line)
    sys.stdout.flush()
    pid = os.fork()
    if not pid:
        try:
            for s in (signal.SIGINT, signal.SIGQUIT, signal.SIGTERM, signal.SIGHUP, signal.SIGCHLD, signal.SIGTSTP):
                signal.signal(s, signal.SIG_DFL)
            signal.pthread_sigmask(signal.SIG_UNBLOCK, ENDS)
            os.execvpe(args[0], args, {**os.environ, **more, system.CHAT: str(os.getpid())})  # the page sees by this when the chat ended
        except OSError as e:
            print(f"{args[0]}: {e.strerror}", file=sys.stderr, flush=True)
        os._exit(127)
    return pid


def stop(pid, seconds=15):
    """End the agent politely, so it saves its chat and puts the terminal back. True when it ended."""
    for s, end in ((signal.SIGTERM, seconds), (signal.SIGKILL, 5)):
        os.kill(pid, s)
        end += time.time()
        while time.time() < end:
            if os.waitpid(pid, os.WNOHANG)[0]:
                return True
            time.sleep(0.05)
    return False


def leave(status):
    """End as the agent ended, also when a signal ended it."""
    if os.WIFSIGNALED(status):
        s = os.WTERMSIG(status)
        if s != signal.SIGKILL:
            signal.signal(s, signal.SIG_DFL)
        import resource
        resource.setrlimit(resource.RLIMIT_CORE, (0, resource.getrlimit(resource.RLIMIT_CORE)[1]))  # one core file is enough
        os.kill(os.getpid(), s)
    sys.exit(os.WEXITSTATUS(status))


def run(line, chat, name, args):
    """Run the agent and end like it. args: what `flncli` needs to start the same chat again."""
    import termios
    since = float(os.environ.pop("FLNCLI_SINCE", 0) or time.time())  # when the user started the first of these chats
    before = termios.tcgetattr(0)
    into, out = os.pipe()
    os.set_blocking(into, False)
    os.set_blocking(out, False)
    signal.set_wakeup_fd(out, warn_on_full_buffer=False)
    for s in (signal.SIGCHLD, signal.SIGINT, signal.SIGQUIT):  # the first only ends the pause below. The others come from the keyboard: the agent gets them too and decides
        signal.signal(s, lambda *a: None)
    signal.pthread_sigmask(signal.SIG_BLOCK, ENDS)  # one that comes right now waits until the agent can get it
    pid, begun = start(line, agents.environment(name)), time.time()
    for s in ENDS:  # meant for the program that the user started, so for the agent
        signal.signal(s, lambda n, _: _send(pid, n))
    signal.pthread_sigmask(signal.SIG_UNBLOCK, ENDS)
    while True:
        done, status = os.waitpid(pid, os.WNOHANG | os.WUNTRACED)
        if done and os.WIFSTOPPED(status):  # Ctrl-Z: the shell must see this process stop
            os.kill(os.getpid(), signal.SIGSTOP)
            _send(pid, signal.SIGCONT)
        elif done:
            leave(status)
        elif select.select([into], [], [], EVERY)[0]:
            while _read(into):
                pass
        elif time.time() - begun > APART:
            config.reread()
            if not why_not(chat, since):
                tokens = used(helpers.folder() / f"{chat}.jsonl")[0]
                if not stop(pid):
                    sys.exit("The old chat did not end. Close this window and start flncli again")
                board.LISTEN.write_text("")  # its `wait` may still run. It gives up now and takes nothing any more
                termios.tcsetattr(0, termios.TCSADRAIN, before)
                print(f"{CLEAN}\r\nflncli: that chat was long ({tokens // 1000}k tokens), so a fresh one goes on from your page. The old one: claude --resume {chat}", flush=True)
                stats.log("fresh", id=chat, tokens=tokens)
                os.environ["FLNCLI_SINCE"] = str(since)
                os.execv(sys.executable, [*system.PYTHON, str(system.HOME / "flncli.py"), "--no-open", "--agent", name, *args])


def _send(pid, s):
    try:
        os.kill(pid, s)
    except ProcessLookupError:
        pass


def _read(fd):
    try:
        return os.read(fd, 512)
    except BlockingIOError:
        return b""
