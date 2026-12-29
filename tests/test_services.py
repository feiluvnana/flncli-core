"""The test environment on the page: only a click runs a command, only the one that was shown, and only own processes are stopped."""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from home import CORE  # noqa: E402
import board  # noqa: E402
import services  # noqa: E402
import system  # noqa: E402
import test_core  # noqa: E402

PY = sys.executable
SLEEP = [PY, "-c", "import time; time.sleep(60)"]


def until(what, seconds=10):
    end = time.time() + seconds
    while time.time() < end:
        if got := what():
            return got
        time.sleep(0.05)
    raise AssertionError("it did not happen in time")


def env(*run, folder=None, **more):
    return [{"id": "app", "label": "The app", "dir": str(folder or CORE), "actions": [{"id": "on", "label": "Start", "run": list(run or SLEEP)}], **more}]


def alive(pid):
    if system.WINDOWS:
        return f" {pid} " in subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True).stdout
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


class Field(unittest.TestCase):
    def test_what_is_refused(self):
        self.assertEqual(services.wrong(env(port=3000)), "")
        action = lambda **x: env(actions=[{"id": "on", "label": "Start", "run": ["a"], **x}])
        bad = {"a text as run": action(run="npm run mock"), "no run": action(run=[]), "a number": action(run=["a", 1]), "a new line": action(run=["a", "b\nc"]), "text that turns around": action(run=["a", "\u202egpj.sh"]),
               "an escape code": action(label="\x1b[2JStart"), "a long part": action(run=["a", "b" * 501]), "many parts": action(run=["a"] * 41), "a field nobody knows": action(shell=True), "auto": env(auto=True),
               "a program elsewhere": action(run=["//evil.example/x"]), "a folder elsewhere": env(folder="//evil.example/x"), "a short folder": env(folder="app"), "a home folder": env(folder="~/app"),
               "a port as text": env(port="3000"), "yes as port": env(port=True), "port 0": env(port=0), "a bad id": action(id="a b"), "one id twice": env() * 2, "many services": [{**env()[0], "id": f"s{n}"} for n in range(7)],
               "many actions": env(actions=[{"id": f"a{n}", "label": "A", "run": ["a"]} for n in range(6)]), "no actions": env(actions=[]), "an object": {"id": "app"}, "a list of texts": ["npm start"]}
        for name, x in bad.items():
            self.assertTrue(services.wrong(x), name)
            self.assertIn("services", board.unfit({"services": x}), name)

    def test_output_is_plain_text_without_secrets(self):
        out = services.clean(b"\x1b[31mred\x1b[0m \x1b]0;title\x07\x1b]8;;http://evil.example\x1b\\link\r\n<b>x</b>\x00\x08\nAPI_TOKEN=abc123\nAuthorization: Bearer abcdefgh1234\n"
                             b"https://me:pw@example.com/x\nghp_abcdefghijkl\n\"password\": \"hunter2\"\n-----BEGIN PRIVATE KEY-----\nabcd\n")
        self.assertEqual(out.split("\n")[:2], ["red link", "<b>x</b>"])  # the page escapes it
        for x in ("abc123", "abcdefgh", "me:pw", "hunter2", "abcd", "\x1b", "\x00"):
            self.assertNotIn(x, out)
        self.assertEqual(services.clean(b"x" * services.KEEP + b"\nlast").strip(), "last")
        self.assertLessEqual(len(services.clean(b"line\n" * 500).split("\n")), services.LINES)

    def test_whole_secrets_are_hidden(self):
        for line, left in (('password="correct horse battery"', 'password=***'), ("SECRET='a b' ok", "SECRET=*** ok"), (r'{"token": "a\"b c", "n": 1}', '{"token": ***, "n": 1}'), (r'"{\"password\": \"a b\"}"', r'"{\"password\": ***}"'),
                           ('password="never closed at all', "password=***"), ("run --token abc --port 3", "run --token *** --port 3"), ("run --db-password 'a b' x", "run --db-password *** x"), ("x -api-key abc", "x -api-key ***"),
                           ("Authorization: Token abc def", "Authorization: ***"), ('{"Authorization": "Token abc def", "a": 1}', '{"Authorization": ***, "a": 1}'), ("Cookie: a=b; session=abc", "Cookie: ***"),
                           ("first\nAbCd\nEfGh\n-----END RSA PRIVATE KEY-----\nlast", "***\nlast"), ("one\n-----BEGIN PRIVATE KEY-----\nAb\n-----END PRIVATE KEY-----\nlast", "one\n***\nlast"),
                           ("Listening on http://localhost:3000", "Listening on http://localhost:3000")):
            self.assertEqual(services.clean(line.encode()), left)
        slow = time.monotonic()
        for x in (b"-", b"token", b'"', b"a-", b"\\"):
            services.clean((x * services.KEEP)[:services.KEEP - 1])
        self.assertLess(time.monotonic() - slow, 15)  # a busy computer needs longer, a bad pattern would need hours

    def test_a_blank_that_python_calls_printable_is_refused(self):
        for x in "\u3164\u115f\u2800\uffa0\u034f\ufe0f":
            for bad in (env("a", f"b{x}c"), env("a" + x), [{**env()[0], "label": f"The{x}app"}], [{**env()[0], "dir": f"{CORE}{x}"}]):
                self.assertTrue(services.wrong(bad), hex(ord(x)))
        self.assertEqual(services.wrong([{**env("cp", "Báo cáo.txt", "資料")[0], "label": "Chạy ⚙️ モック"}]), "")

    @unittest.skipIf(system.WINDOWS, "links need a right there")
    def test_the_name_behind_a_link_is_shown_in_full(self):
        folder = Path(tempfile.mkdtemp()).resolve()
        (folder / "a\u202eb\nc").mkdir()
        (folder / "now").symlink_to(folder / "a\u202eb\nc")
        self.assertEqual(services.view({"key": "E-1", "services": env(folder=folder / "now")})[0]["dir"], str(folder) + r"/a\u202eb\u000ac")

    def test_the_user_sees_all_of_what_is_sent(self):
        good = "Chào Mai, tiếng Vie\u0323\u0302t.\r\n\tとても　葛\U000e0100城\u00a0x 👩‍👩‍👧 ❤️ ❤️‍🔥 1️⃣ 👍🏽 🏳️‍🌈 👁️‍🗨️ 🧑🏽‍💻 🏴\U000e0067\U000e0062\U000e0065\U000e006e\U000e0067\U000e007f \U0001fae9"
        self.assertNotIn("send", board.unfit({"send": {"do": good, "to": good, "text": good, "why": good}}))
        for x in ("a\u202eb", "a\u2066b", "a\u200bb", "a\u200db", "\ufeffa", "a\u00adb", "a\u3164b", "a\ufe0fb", "1\ufe0f", "❤️\ufe0f", "a\U000e0061\U000e0062", "a\rb", "a\x1b[2Jb", "a\u2028b", "a\x00", "葛\U000e0100\U000e0101"):
            self.assertTrue(services.unseen(x), ascii(x))
            for k in ("do", "to", "text", "why"):
                self.assertIn(f"{k} has U+", board.unfit({"send": {"do": "a", "to": "b", "text": "c", "why": "d", k: x}}).get("send", ""), ascii(x))

    def test_a_click_is_the_only_way_to_start(self):
        """A new caller of services.run must be looked at here first."""
        found = [f.name for f in CORE.rglob("*.py") if "tests" not in f.parts and re.search(r"services\.run\(|from services|services\._", f.read_text(encoding="utf-8"))]
        self.assertEqual(sorted(found), ["board.py", "runner.py"])
        runner = (CORE / "runner.py").read_text(encoding="utf-8")  # it only follows and ends what it started itself. It starts in one place, after `may` (tests/test_workflows.py)
        self.assertEqual(set(re.findall(r"services\.(\w+)", runner)) - {"py"}, {"_read", "_over", "_end", "clean", "unseen"})
        self.assertEqual((runner.count("system.background("), runner.count("self.program("), runner.count("self.may(")), (1, 1, 1))
        self.assertEqual((CORE / "board.py").read_text(encoding="utf-8").count("services.run("), 1)


class Processes(unittest.TestCase):
    def setUp(self):
        self.c = {"key": "E-1", "stage": "test", "services": env()}
        self.dir = Path(tempfile.mkdtemp()).resolve()

    def tearDown(self):
        services._end(list(services.RUNS.values()))
        services.RUNS.clear()
        services.LOST.clear()

    def see(self):
        return services.view(self.c)[0]["actions"][0]

    def click(self, mark=None):
        services.run("E-1", lambda: self.c, "app", "on", mark or self.see()["hash"])
        return services.RUNS["E-1", "app", "on"]["p"].pid

    def test_only_the_command_that_was_shown(self):
        old = self.see()["hash"]
        for change in (env(PY, "-c", "print(1)"), env(folder=self.dir)):
            self.c["services"] = change
            with self.assertRaisesRegex(ValueError, "changed"):
                self.click(old)
        for ids in (("app", "off"), ("web", "on")):
            with self.assertRaisesRegex(ValueError, "not there"):
                services.run("E-1", lambda: self.c, *ids, old)
        for mark in ("", None, "0" * 32, ["x"]):
            with self.assertRaisesRegex(ValueError, "changed"):
                services.run("E-1", lambda: self.c, "app", "on", mark)
        self.c["stage"] = "done"
        with self.assertRaisesRegex(ValueError, "not there"):
            services.run("E-1", lambda: self.c, "app", "on", services._command("E-1", self.c["services"][0], self.c["services"][0]["actions"][0])[2])
        self.assertEqual((services.RUNS, services.view(self.c)), ({}, []))

    @unittest.skipIf(system.WINDOWS, "links need a right there")
    def test_a_link_that_points_elsewhere_is_another_command(self):
        for n in ("a", "b"):
            (self.dir / n).mkdir()
        (self.dir / "now").symlink_to(self.dir / "a")
        self.c["services"] = env(folder=self.dir / "now")
        old = self.see()["hash"]
        self.assertEqual(services.view(self.c)[0]["dir"], str(self.dir / "a"))
        (self.dir / "now").unlink()
        (self.dir / "now").symlink_to(self.dir / "b")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.click(old)

    def test_nothing_is_read_by_a_shell(self):
        self.c["services"] = env(PY, "-c", "import sys; print(sys.argv[1:]); sys.exit(3)", "; echo x", "$(id)", folder=self.dir)
        self.click()
        got = until(lambda: (a := self.see())["state"] == "failed" and a.get("out") and a)
        self.assertEqual((got["code"], got["out"]), (3, "['; echo x', '$(id)']"))

    def test_real_state_and_restart(self):
        self.assertEqual(self.see()["state"], "")
        one = self.click()
        self.assertEqual(self.see()["state"], "running")
        self.assertEqual(json.loads(services.NOTE.read_text()), [["E-1", "app", "on"]])
        two = self.click()
        self.assertNotEqual(one, two)
        self.assertFalse(alive(one))
        services.stop("E-1", "app", "on")
        self.assertEqual((self.see()["state"], json.loads(services.NOTE.read_text())), ("stopped", []))
        self.c["services"] = env(PY, "-c", "print('ok')")
        self.click()
        until(lambda: self.see()["state"] == "ended")
        self.assertNotIn("out", self.see())

    def test_a_service_runs_one_action_at_a_time(self):
        two = [{"id": x, "label": x, "run": SLEEP} for x in ("on", "off")]
        self.c["services"] = [*env(actions=two), {**env(actions=two)[0], "id": "db"}]
        for sid, aid in (("db", "on"), ("app", "on"), ("app", "off")):
            row = next(s for s in services.view(self.c) if s["id"] == sid)
            services.run("E-1", lambda: self.c, sid, aid, next(a for a in row["actions"] if a["id"] == aid)["hash"])
        self.assertEqual([[a["state"] for a in s["actions"]] for s in services.view(self.c)], [["stopped", "running"], ["running", ""]])

    @unittest.skipIf(system.WINDOWS, "there are no process groups there")
    def test_only_own_processes_are_stopped_and_with_their_children(self):
        other = subprocess.Popen([PY, "-m", "http.server", "0", "--bind", "127.0.0.1"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env={**os.environ, "PYTHONUNBUFFERED": "1"}, start_new_session=True)
        try:
            port = int(re.search(r"port (\d+)", other.stdout.readline())[1])
            with self.assertRaisesRegex(ValueError, "did not start"):
                services.stop("E-1", "app", "on")
            self.c["services"] = env(PY, "-c", f"import subprocess, sys, time; p = subprocess.Popen({SLEEP!r}); open('child', 'w').write(str(p.pid)); time.sleep(60)", folder=self.dir, port=port)
            mine = self.click()
            child = int(until(lambda: (self.dir / "child").exists() and (self.dir / "child").read_text()))
            self.assertTrue(services.view(self.c)[0]["answers"])  # by somebody else, and that one stays
            services.stop("E-1", "app", "on")
            until(lambda: not alive(child))
            self.assertFalse(alive(mine))
            self.assertIsNone(other.poll())
            self.c["services"] = env(PY, "-c", f"import subprocess; p = subprocess.Popen({SLEEP!r}); open('left', 'w').write(str(p.pid))", folder=self.dir)
            self.click()  # it ends, and what it left behind ends too
            until(lambda: self.see()["state"] == "ended")
            until(lambda: not alive(int((self.dir / "left").read_text())))
        finally:
            other.kill()
            other.communicate()
        self.assertFalse(services._answers(port))

    def test_it_runs_only_while_the_item_shows_it(self):
        for change in ({"stage": "done"}, {"services": []}, {"services": env(PY, "-c", "print(1)")}):
            self.c.update(stage="test", services=env())
            pid = self.click()
            self.c.update(change)
            until(lambda: services.RUNS["E-1", "app", "on"]["code"] is not None)
            self.assertFalse(alive(pid))

    @unittest.skipIf(system.WINDOWS, "there is no such signal there")
    def test_a_shutdown_of_the_computer_stops_everything(self):
        code = ("import os, sys, time; sys.path.insert(0, sys.argv[1]); import json, services; c = json.loads(sys.argv[2]); services.begin()\n"
                "try:\n services.run('E-1', lambda: c, 'app', 'on', services.view(c)[0]['actions'][0]['hash']); print(services.RUNS['E-1', 'app', 'on']['p'].pid, flush=True); time.sleep(60)\nfinally: services.end()")
        p = subprocess.Popen([PY, "-c", code, str(CORE), json.dumps(self.c)], stdout=subprocess.PIPE, text=True)
        pid = int(p.stdout.readline())
        self.assertTrue(alive(pid))
        p.terminate()
        p.communicate(timeout=10)
        self.assertFalse(alive(pid))

    def test_after_a_crash_it_is_not_known(self):
        system.save(services.NOTE, json.dumps([["E-1", "app", "on"]]))
        with mock.patch.object(services.signal, "signal"):
            services.begin()
        self.assertEqual(self.see()["state"], "unknown")
        with self.assertRaisesRegex(ValueError, "did not start"):
            services.stop("E-1", "app", "on")
        self.click()
        self.assertEqual((self.see()["state"], services.LOST), ("running", set()))


class Click(unittest.TestCase):
    """Through the page itself."""
    tearDownClass = classmethod(test_core.Page.tearDownClass.__func__)
    call, click, item = test_core.Page.call, test_core.Page.click, test_core.Page.item

    @classmethod
    def setUpClass(cls):
        with mock.patch.object(board, "start", lambda port, start=board.start: start(int(os.environ.get("FLNCLI_TEST_PORT", 8830)))):  # the other file may run at the same moment
            test_core.Page.setUpClass.__func__(cls)

    def put(self, **x):
        return test_core.flncli("board", "put", "E-9", given=json.dumps(x))

    def state(self):
        return self.item("E-9")["services"][0]["actions"][0]

    def test_from_the_click_to_the_end(self):
        with self.assertRaisesRegex(AssertionError, "never one text"):
            self.put(title="Try it", stage="test", turn="you", services=env(actions=[{"id": "on", "label": "Start", "run": "npm start"}]))
        note = Path(tempfile.mkdtemp()) / "pid"
        self.put(title="Try it", stage="test", turn="you", services=env(PY, "-c", f"import os, time; open({str(note)!r}, 'a').write(f'{{os.getpid()}} '); time.sleep(60)"))
        go = {"type": "service_run", "key": "E-9", "service": "app", "action": "on", "hash": self.state()["hash"]}

        def refused(code, f, *args, **more):
            with self.assertRaises(urllib.error.HTTPError) as e:
                f(*args, **more)
            self.assertEqual(e.exception.code, code)
        refused(403, self.click, go, origin="http://evil.example")
        for more in ({}, {"token": "wrong"}, {"host": "evil.example"}):  # the token alone is not the page
            refused(403, self.call, "/act", go, **more)
        for more in ({"hash": "0" * 32}, {"action": "x"}, {"service": "x"}, {"key": "../E-9"}, {"hash": "", "run": [PY, "-c", "1"], "dir": "/"}, {"type": "service_stop"}):
            refused(400, self.click, {**go, **more})
        time.sleep(0.5)
        self.assertFalse(note.exists())
        self.assertEqual(self.state()["state"], "")
        pids = lambda n: until(lambda: note.exists() and len(p := note.read_text().split()) == n and [int(x) for x in p])
        self.click({**go, "run": ["x"], "dir": "/"})  # what else the body says is not read
        first = pids(1)[0]
        self.assertEqual(self.state()["state"], "running")
        self.click({"type": "close", "key": "E-9", "how": "done"})
        until(lambda: not alive(first))
        refused(400, self.click, go)
        self.click({"type": "reopen", "key": "E-9"})
        self.click(go)
        second = pids(2)[1]
        test_core.flncli("board", "stop")  # and everything ends with flncli
        until(lambda: not alive(second))
        until(lambda: [x for x in json.loads(services.NOTE.read_text()) if x[0] == "E-9"] == [["E-9", "app", "on", "cut"]])  # so the next start can say what stopped it


if __name__ == "__main__":
    unittest.main()
