"""What goes wrong on a real computer: damaged files, a power cut, a dead or hanging thread, a wrong clock, two servers. One fault never stops the rest, and nothing is lost without a word."""
import contextlib
import datetime
import http.client
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from home import CORE, ROOT  # noqa: E402
import board  # noqa: E402
import chats  # noqa: E402
import config  # noqa: E402
import explain  # noqa: E402
import history  # noqa: E402
import improve  # noqa: E402
import loader  # noqa: E402
import progress  # noqa: E402
import recap  # noqa: E402
import routine  # noqa: E402
import services  # noqa: E402
import stats  # noqa: E402
import system  # noqa: E402
import tidy  # noqa: E402
import watch  # noqa: E402

SD, TODAY = board.SD, datetime.date.today()
ROW = {"kind": "ask", "from": "Tracker", "ref": "r", "title": "t", "url": "", "sig": "1"}
PORT = int(os.environ.get("FLNCLI_TEST_PORT", 8950)) + 5
until = lambda test, seconds=5: any(test() or time.sleep(0.02) for _ in range(int(seconds * 50)))


def setUpModule():
    SD.mkdir(parents=True, exist_ok=True)  # so that each test also runs alone


class Clean(unittest.TestCase):
    """The state folder is empty before and after each test."""
    def setUp(self):
        self.wipe()
        self.addCleanup(self.wipe)
        for p in (mock.patch.dict(getattr(board, "SAID", {}), clear=True), mock.patch.object(recap, "auto", lambda *a: None)):
            p.start()
            self.addCleanup(p.stop)

    def wipe(self):
        for f in SD.rglob("*"):
            if f.is_file() and not f.name.startswith(".") and f.suffix in (".json", ".jsonl", ".zip"):
                f.unlink()
        config.LEARNED.unlink(missing_ok=True)

    def item(self, key, **more):
        board.system.save(SD / f"{key}.json", json.dumps({"key": key, "title": key, "stage": "action", "turn": "you", "updated": board.now(), "since": board.now(), **more}))
        return SD / f"{key}.json"

    def round(self, rows, gh=None):
        """One real round over made-up rows of one source."""
        gh = gh or board.Github()
        with mock.patch.object(watch, "sources", lambda: {"made": lambda: rows}):
            with contextlib.suppress(Exception):  # the old code let one fault end the whole round
                gh.round()
        return gh

    def backup(self, **files):
        path = SD / "backup" / f"{TODAY - datetime.timedelta(days=1)}.zip"
        path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(path, "w") as z:
            for name, content in files.items():
                z.writestr(f"state/{name.replace('__', '/')}.json", json.dumps(content))


class Round(Clean):
    def test_one_damaged_item_and_one_bad_row_stop_nothing_else(self):
        self.round({})
        (SD / "BAD-1.json").write_text("")
        config.LEARNED.write_text("- Short answers\n")
        config.LEARNED.chmod(0)
        for f in (SD / "backup").glob("*.zip"):
            f.unlink()
        gh = self.round({"1": {**ROW, "ref": "BAD-1"}, "2": {**ROW, "ref": "ODD-1", "again": True, "refs": ["https://example.com"]}, "3": {**ROW, "ref": "GOOD-1", "title": "A good one"},
                         "4": {**ROW, "ref": "CI-1", "kind": "ci"}})
        config.LEARNED.chmod(0o600)
        self.assertEqual(board.load(SD / "GOOD-1.json").get("title"), "A good one")
        self.assertTrue(list((SD / "backup").glob("*.zip")))
        self.assertTrue(watch.ROWS.exists())
        self.assertIn("BAD-1.json is damaged", gh.parts["news"]["error"])
        self.assertIn("ODD-1", gh.parts["news"]["error"])
        self.assertEqual([x["ref"] for e in board.load(SD / "news.json")["inbox"] for x in e.get("items", [])], ["GOOD-1", "CI-1"])
        since = gh.parts["news"]["since"]
        (SD / "BAD-1.json").unlink()  # repaired: its news was not lost
        rows = {"1": {**ROW, "ref": "BAD-1", "title": "Again"}, "3": {**ROW, "ref": "GOOD-1", "title": "A good one"}}
        self.round(rows, gh)
        self.assertEqual(board.load(SD / "BAD-1.json")["title"], "Again")
        self.assertEqual([x["ref"] for e in board.load(SD / "news.json")["inbox"] for x in e.get("items", [])], ["GOOD-1", "CI-1", "BAD-1"])  # and the good one is not told twice
        self.assertLessEqual(since, board.now())
        self.assertNotIn("news", gh.parts)

    def test_an_odd_row_of_the_first_look_hides_no_other(self):
        self.round({"1": {**ROW, "ref": "ONE-1"}, "2": {**ROW, "ref": "ODD-1", "refs": None}, "3": {**ROW, "ref": "TWO-1"}})
        self.assertTrue(board.load(SD / "ONE-1.json") and board.load(SD / "TWO-1.json") and watch.known("made"))

    def test_what_was_known_survives_a_start_without_an_answer(self):
        self.round({"1": {**ROW, "ref": "ONE-1"}})
        def fails():
            raise RuntimeError("no network")
        with mock.patch.object(watch, "sources", lambda: {"made": fails}):
            board.Github().round()
        self.assertEqual([x["ref"] for x in json.loads(watch.ROWS.read_text())["rows"]["made"].values()], ["ONE-1"])

    def test_a_damaged_watch_file_is_no_first_look(self):
        rows = {"1": {**ROW, "ref": "OLD-1"}}
        self.round(rows)
        self.backup(hunt__watch=json.loads(watch.FILE.read_text()))
        watch.FILE.write_text(watch.FILE.read_text()[:9])
        self.round({**rows, "2": {**ROW, "ref": "NEW-1"}})
        self.assertTrue(board.load(SD / "NEW-1.json"))
        self.assertEqual([x["ref"] for e in board.load(SD / "news.json")["inbox"] for x in e.get("items", [])], ["NEW-1"])  # the first look showed the old one, and it is not told again
        self.assertEqual(len(list((SD / "archive" / "damaged").glob("watch-*.json"))), 1)

    def test_a_damaged_mailbox_is_brought_back(self):
        self.round({})
        self.backup(news={"key": "news", "kind": "news", "seq": 4, "seen": 4, "inbox": []})
        (SD / "news.json").write_bytes(b"\0" * 50)
        self.round({"1": {**ROW, "ref": "NEW-2"}})
        self.assertEqual([e["seq"] for e in board.unread(board.load(SD / "news.json"))], [5])

    def test_unread_events_are_never_cut(self):
        gh = board.Github()
        for n in range(330):
            gh.tell([{**ROW, "kind": "note", "ref": f"n-{n}", "title": f"Note {n}"}])
        new = board.unread(board.load(SD / "news.json"))
        self.assertEqual([x["ref"] for e in new for x in e["items"]], [f"n-{n}" for n in range(330)])
        self.assertLess(len(new), 80)
        self.assertEqual([e["seq"] for e in new], sorted({e["seq"] for e in new}))
        s = {"seen": 300, "seq": 900, "inbox": [{"seq": n, "type": "note", "at": ""} for n in range(1, 901)]}
        self.assertEqual([e["seq"] for e in board.trimmed(s, 50)], list(range(251, 901)))

    def test_the_same_key_twice_keeps_both_in_the_archive(self):
        for did in ("first", "second"):
            self.item("APP-7", stage="done", turn="done", updated="2020-01-01T00:00:00+00:00", why=did)
            for f in (SD / "backup").glob("*.zip"):
                f.unlink()
            board.housekeeping()
        self.assertEqual(board.load(SD / "archive" / "APP-7.json")["why"], "second")
        self.assertEqual([json.loads(f.read_text())["why"] for f in (SD / "archive" / "items").glob("APP-7-*.json")], ["first"])

    def test_the_backup_keeps_the_good_version_of_a_damaged_item(self):
        self.backup(**{"KEEP-1": {"key": "KEEP-1", "title": "Good"}})
        (SD / "KEEP-1.json").write_text("{")
        board.housekeeping()
        with zipfile.ZipFile(SD / "backup" / f"{TODAY}.zip") as z:
            self.assertEqual(json.loads(z.read("state/KEEP-1.json"))["title"], "Good")

    def test_half_files_of_old_saves_go(self):
        old, new = SD / ".A-1.json.1.1.part", SD / ".A-2.json.1.1.part"
        for f in (old, new):
            f.write_text("{")
        os.utime(old, (1, 1))
        board.housekeeping()
        self.assertEqual((old.exists(), new.exists()), (False, True))
        new.unlink()

    def test_a_full_disk_ends_no_check(self):
        gh = self.round({"0": {**ROW, "ref": "OLD-2"}})
        with mock.patch.object(system, "append", side_effect=OSError(28, "No space left")), mock.patch.object(system, "save", side_effect=OSError(28, "No space left")):
            self.round({"1": {**ROW, "ref": "FULL-1"}}, gh)
            for _ in range(3):
                gh.failed("check", ValueError("x"))
            services._note()
        self.assertIn("No space left", gh.parts["news"]["error"])
        self.assertEqual(list(watch._state()["made"]), ["0"])  # nothing was told, so nothing is remembered

    def test_a_cut_line_of_a_history_stops_no_tidying(self):
        for key, day, more in (("TW-1", "2026-01-01", {}), ("ask-tw", "2026-01-02", {"from": "Slack"})):
            self.item(key, url="https://tracker.example.com/TW-1", since=f"{day}T00:00:00+00:00", **more)
            history.DIR.mkdir(exist_ok=True)
            history.path(key).write_text(json.dumps({"at": f"{day}T00:00:00+00:00", "by": "you", "kind": "note", "text": key}) + "\n" + '{"at": "2026')
        long = history.path("LONG-1")
        long.write_text("".join(json.dumps({"at": str(n), "by": "you", "kind": "note"}) + "\n" for n in range(tidy.HISTORY + 9)))
        self.assertIn("same work", " ".join(tidy.run()))
        self.assertEqual([x["text"] for x in history.read({"key": "TW-1"}) if x["kind"] == "note"], ["TW-1", "ask-tw"])
        self.assertEqual(history.path("TW-1").read_text().count('{"at": "2026\n'), 2)  # what was cut is kept too
        self.assertEqual(len(system.lines(long)), tidy.HISTORY)
        with mock.patch.object(tidy, "_closed", side_effect=RuntimeError("x")), mock.patch.object(tidy, "_files", lambda: ["later rule"]):
            tidy._closed.__name__ = "_closed"
            self.assertEqual(tidy.run()[-2:], ["later rule", "the rule closed failed: RuntimeError: x"])
        tidy.WRONG.clear()

    def test_a_new_line_survives_a_cut_one_and_a_strange_line_end(self):
        c = json.loads(self.item("HI-1").read_text())
        history.DIR.mkdir(exist_ok=True)
        history.path("HI-1").write_text('{"at": "2026')
        history.add(c, [{"at": "2027", "by": "you", "kind": "said", "text": "one\u2028two\x85three"}])
        self.assertEqual([x["text"] for x in history.read(c)], ["one\u2028two\x85three"])


class Check(Clean):
    def loop(self, gh, **patches):
        for k, v in patches.items():
            p = mock.patch.object(*v)
            p.start()
            self.addCleanup(p.stop)
        t = threading.Thread(target=gh.loop, daemon=True)
        gh.thread = t
        t.start()
        self.addCleanup(lambda: (setattr(gh, "thread", threading.Thread()), gh.wake.set()))
        return t

    def test_a_wrong_check_seconds_does_not_end_the_check(self):
        for bad in ("60", None, -5, []):
            gh, n = board.Github(), []
            gh.round = lambda: n.append(1)
            with mock.patch.dict(config.CFG["settings"], {"check_seconds": bad}), mock.patch.object(config, "reread", lambda: None):
                t = self.loop(gh)
                self.assertTrue(until(lambda: gh.ready and gh.idle), bad)
                time.sleep(0.05)
                self.assertTrue(t.is_alive(), bad)
                self.assertEqual(config.setting("check_seconds"), 60)
                self.assertIn("settings.check_seconds", " ".join(config.odd()))

    def test_sys_exit_in_a_script_of_the_user_ends_only_that_script(self):
        gh = board.Github()
        with mock.patch.object(watch, "sources", side_effect=SystemExit("top level")), mock.patch.object(config, "reread", lambda: None):
            t = self.loop(gh)
            self.assertTrue(until(lambda: gh.ready))
            self.assertTrue(t.is_alive())
            self.assertIn("top level", gh.seen["your sources"]["error"])
        with self.assertRaisesRegex(RuntimeError, "token expired"):
            board.Github().limited("mine", lambda: sys.exit("token expired"))
        with mock.patch.object(config, "_project", side_effect=SystemExit("x")):
            self.assertIsNone(config.reader())

    def guard(self, gh, patience=0.3):
        sleep, stop = time.sleep, threading.Event()

        def nap(n):
            if threading.current_thread().name == "guard" and stop.is_set():
                raise SystemExit
            sleep(n)
        p = mock.patch.object(board.time, "sleep", nap)
        p.start()
        t = threading.Thread(target=gh.guard, kwargs={"every": 0.05, "patience": patience}, daemon=True, name="guard")
        t.start()
        self.addCleanup(lambda: (stop.set(), t.join(2), p.stop(), setattr(gh, "thread", threading.Thread()), gh.wake.set()))

    def test_a_check_that_died_or_hangs_is_started_again(self):
        class Dead(BaseException):
            pass
        for first, why in ((lambda: (_ for _ in ()).throw(Dead()), "Ended"), (lambda: hang.wait(20), "Hung")):
            hang, gh, seen = threading.Event(), board.Github(), []

            def look():
                seen.append(1)
                if len(seen) == 1:
                    first()
                    gh.step()  # a thread that comes back from its hang stops here
                    seen.append("the old one went on")
            gh.look = look
            with mock.patch.object(config, "reread", lambda: None), mock.patch.object(threading, "excepthook", lambda *a: None):
                self.guard(gh)
                self.assertTrue(until(lambda: gh.rescue and gh.ready and gh.idle), why)
                hang.set()
                time.sleep(0.2)
            self.assertEqual(seen, [1, 1])
            self.assertEqual(gh.rescued, 0)
            self.assertEqual([x["error"] for x in stats._lines(stats.LOG) if x.get("kind") == "fail"][-1], why)

    def test_waiting_for_the_next_minute_is_no_hang(self):
        gh = board.Github()
        gh.look = lambda: None
        with mock.patch.object(config, "reread", lambda: None):
            self.guard(gh, patience=0.1)
            self.assertTrue(until(lambda: gh.idle))
            time.sleep(0.5)
        self.assertIsNone(gh.rescue)


class Account(unittest.TestCase):
    """Which GitHub login is used. `gh` is made up."""
    def use(self, answers, probe=""):
        def run(cmd, **k):
            env = (k.get("env") or os.environ).get("GH_TOKEN")
            if cmd[1:3] == ["auth", "status"]:
                return types.SimpleNamespace(returncode=0, stdout="Logged in as account work\nLogged in as account private", stderr="")
            if cmd[1:3] == ["auth", "token"]:
                return types.SimpleNamespace(returncode=0, stdout=f"token-{cmd[4]}", stderr="")
            code, err = answers.pop(0) if answers else (0, "")
            return types.SimpleNamespace(returncode=code, stdout="" if code else "5", stderr=err, env=env)
        with mock.patch.object(board.subprocess, "run", run), mock.patch.object(config, "given", lambda k, d: probe):
            return board.Github().token_env().get("GH_TOKEN")

    def test_a_blip_of_the_network_changes_no_account(self):
        off = (1, "error connecting to api.github.com\ncheck your internet connection")
        for probe in ("", "repos/me/app"):
            with self.assertRaisesRegex(RuntimeError, "GitHub is not reachable"):
                self.use([off, off], probe)

    def test_another_account_only_with_a_place_that_proves_it(self):
        no = (1, "gh: Not Found (HTTP 404)")
        with self.assertRaisesRegex(RuntimeError, "gh auth login"):
            self.use([no])
        self.assertEqual(self.use([no, no], "repos/me/app"), "token-private")


class Files(Clean):
    def test_files_of_flncli_itself_never_stop_it(self):
        paths = (improve.STATE, SD / "tidy.json", routine.FILE, board.LATER, board.REMINDED, recap.DIR / "auto.json")
        for text in (b"", b"[]", b"null", b"\0\0\0", b'{"a": ', b"\xff\xfe"):
            for p in paths:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(text)
            config.LEARNED.write_bytes(b"- caf\xe9\n")
            (stats.LOG.parent).mkdir(exist_ok=True)
            stats.LOG.write_bytes(b'{"kind": "x\xff", "at": "2026"}\n5\n')
            improve.start(), tidy.start(), routine.due(), board.snoozed(), board.reminded(), board.learned(), improve.collect()
            self.assertIn("items", board.snapshot(board.Github()))

    def test_a_save_reaches_the_disk_before_it_gets_its_name(self):
        said, sync, replace = [], os.fsync, Path.replace
        with mock.patch.object(system, "MAC", False), mock.patch.object(os, "fsync", lambda fd: said.append("sync") or sync(fd)), mock.patch.object(Path, "replace", lambda a, b: said.append("name") or replace(a, b)):
            system.save(SD / "disk.json", "{}")
        self.assertEqual(said, ["sync", "name"] + ["sync"] * (not system.WINDOWS))
        with mock.patch.object(system, "_sync", side_effect=OSError(28, "No space left")), self.assertRaises(OSError):
            system.save(SD / "disk.json", "new")
        self.assertEqual((SD / "disk.json").read_text(), "{}")
        self.assertEqual(list(SD.glob(".disk.json*")), [])

    def test_a_lock_that_nobody_gives_back_is_named(self):
        with system.lock(SD / ".try.lock"):
            box = []

            def other():
                try:
                    with system.lock(SD / ".try.lock", 0.1):
                        box.append("got it")
                except TimeoutError as e:
                    box.append(str(e))
            t = threading.Thread(target=other)
            t.start()
            t.join(5)
            self.assertIn("another flncli command holds", box[0])

    def test_the_log_keeps_its_end(self):
        was = board.LOG.read_bytes() if board.LOG.exists() else b""
        self.addCleanup(lambda: board.LOG.write_bytes(was))
        board.LOG.write_text("line\n" * 300_000 + "the end\n")
        with open(board.LOG, "a") as server:  # it has the file open all the time
            board.shorten_log()
            server.write("and more\n")
        text = board.LOG.read_text()
        self.assertLess(len(text), 110_000)
        self.assertTrue(text.startswith("line\n") and text.endswith("the end\nand more\n"))

    def test_the_clock_was_wrong(self):
        f = SD / ".late"
        f.write_text("")
        os.utime(f, (time.time() + 7200, time.time() + 7200))
        self.assertGreater(board.age(f), 7000)
        f.unlink()
        with mock.patch.dict(config.CFG, {"routines": [{"at": "daily 00:00", "title": "Note"}]}):
            routine.given({"at": "daily 00:00", "title": "Note", "day": "2039-01-01"})
            self.assertEqual(len(routine.due()[0]), 1)
            routine.given(routine.due()[0][0])
            self.assertEqual(routine.due()[0], [])

    def test_a_source_is_read_again_after_the_clock_was_wrong(self):
        with mock.patch.dict(loader._next, {"a": time.time() + 9_000_000}), mock.patch.object(loader, "modules", lambda: {"a": {"hooks": ["read"], "about": ""}}), \
             mock.patch.object(loader, "on", lambda n: True), mock.patch.object(loader, "setting", lambda k: 600), mock.patch.object(loader, "call", lambda *a: ["read"]):
            self.assertEqual(loader.sources()["a"](), ["read"])
            self.assertIsNone(loader.sources()["a"]())

    def test_a_restart_keeps_the_address(self):
        ports = []
        with mock.patch.object(board, "running", lambda stop=False: (8777, "v")), mock.patch.object(board, "free", lambda p: True), mock.patch.object(board, "held", list), \
             mock.patch.object(board, "address", str), mock.patch.object(board, "start", lambda p: ports.append(p)):
            self.cli("restart")
        self.assertEqual(ports, [8777])

    def test_an_item_is_repaired_from_the_backup(self):
        good = {"key": "FIX-1", "title": "Good", "stage": "action", "turn": "you", "send": {"do": "Reply", "to": "x", "text": "hi", "id": "old"}}
        self.backup(**{"FIX-1": good})
        path = SD / "FIX-1.json"
        path.write_text('{"key": "FIX')
        with self.assertRaisesRegex(ValueError, "FIX-1.json is damaged. Repair it with: flncli board repair FIX-1"), board.locked("FIX-1"):
            pass
        row = next(i for i in board.snapshot(board.Github())["items"] if i["key"] == "FIX-1")
        self.assertEqual(row["action"], "Ask your assistant to run: flncli board repair FIX-1")
        self.cli("repair", "FIX-1")
        self.assertEqual(json.loads(path.read_text())["title"], "Good")
        self.assertNotEqual(json.loads(path.read_text())["send"]["id"], "old")  # an earlier yes counts no more
        kept, = (SD / "archive" / "damaged").glob("FIX-1-*.json")
        self.assertEqual(kept.read_text(), '{"key": "FIX')
        with self.assertRaisesRegex(SystemExit, "nothing to repair"):
            self.cli("repair", "FIX-1")
        stats.log("stage", key="NEW-9", title="Made today")
        (SD / "NEW-9.json").write_text("")
        self.assertIn("no backup has NEW-9", self.cli("repair", "NEW-9"))
        self.assertEqual(board.load(SD / "NEW-9.json")["title"], "Made today")

    def cli(self, *args, given=None):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["board", *args]), mock.patch.object(board, "given", lambda: given), contextlib.redirect_stdout(out):
            board.main()
        return out.getvalue()

    def test_a_slow_git_holds_no_lock(self):
        self.item("SLOW-1")
        self.item("CLICK-1")
        held = []

        def patch(entry):
            with contextlib.suppress(TimeoutError), system.lock(SD / ".lock", 0.3):
                held.append("free")
            return ""
        with mock.patch.object(explain, "patch", patch):
            self.cli("put", "SLOW-1", given=json.dumps({"stage": "code", "repos": [{"dir": "/x", "base": "main"}]}))
        self.assertEqual(held, ["free"])

    def test_the_first_line_of_the_mailbox_is_no_damage(self):
        with board.locked("news") as s:  # whoever writes it first
            s["inbox"] = []
        self.assertEqual(board.load(SD / "news.json")["kind"], "news")
        (SD / "news.json").write_text('{"key": "news", "inbox": []}')  # as 1.0.1 could leave it
        self.round({})
        self.assertFalse((SD / "archive" / "damaged").exists() and list((SD / "archive" / "damaged").glob("news-*")))

    def test_the_page_knows_when_the_terminal_was_closed(self):
        board.LISTEN.unlink(missing_ok=True)
        dead = subprocess.Popen([sys.executable, "-c", ""])
        dead.wait()
        for pid, on in ((os.getpid(), True), (dead.pid, False), (None, True)):
            board.BUSY.write_text(json.dumps([{"key": "x", "type": "note"}] + ([{"chat": pid}] if pid else [])))
            self.assertIs(board.snapshot(board.Github())["listening"], on, pid)
        board.BUSY.unlink()
        self.item("EV-1", inbox=[{"seq": 1, "at": "2026", "type": "note", "text": "x"}], seq=1)
        with mock.patch.dict(os.environ, {"FLNCLI_CHAT": "77"}):
            self.cli("wait", "EV-1", "--seconds", "3")
        self.assertIn({"chat": 77}, json.loads(board.BUSY.read_text()))
        board.BUSY.unlink()

    def test_one_odd_item_leaves_the_others_on_the_page(self):
        self.item("OK-1")
        self.item("ODD-2", since=5, updated=7)
        self.assertEqual({i["key"] for i in board.snapshot(board.Github())["items"]}, {"OK-1", "ODD-2"})
        with self.assertRaisesRegex(SystemExit, "since must be a time"):
            self.cli("put", "OK-1", given='{"since": 5}')
        whole = board.stages.steps
        with mock.patch.object(board.stages, "steps", lambda c, n: 1 / 0 if c["key"] == "ODD-2" and not c.get("broken") else whole(c, n)):  # any field nobody thought of
            rows = {i["key"]: i for i in board.snapshot(board.Github())["items"]}
        self.assertTrue(rows["ODD-2"]["broken"])
        self.assertIn("ZeroDivisionError", rows["ODD-2"]["why"])
        self.assertFalse(rows["OK-1"].get("broken"))
        with mock.patch.dict(config.CFG, config.fit({**config.CFG, "flows": {"x": "y", "study": {"file": "study.md"}}})):
            self.assertNotIn("x", config.flows())
            self.assertIn("flow x", " ".join(config.odd()))
        config.fit(config.CFG)


class Start(unittest.TestCase):
    """Starting with a damaged setup, in a folder of its own."""
    def setUp(self):
        self.home = Path(tempfile.mkdtemp()).resolve()
        (self.home / "flncli.json").write_text('{"settings": {"github_on": false}}')

    def run_(self, *args, **env):
        return subprocess.run([*system.PYTHON, str(CORE / "flncli.py"), *args], capture_output=True, text=True, encoding="utf-8", timeout=60,
                              env={**os.environ, "FLNCLI_HOME": str(self.home), "HOME": str(self.home), "USERPROFILE": str(self.home), **env})

    def test_a_damaged_setup_is_named_with_its_line(self):
        for text, said in (('{\n "settings": {\n  "github_on": false\n', "line 4"), ("", "it is empty"), ("[]", "it must be one object"), ("\0\0", "line 1")):
            (self.home / "flncli.json").write_text(text)
            p = self.run_("list")
            self.assertNotIn("Traceback", p.stderr)
            self.assertIn(said, p.stderr)
            self.assertEqual(p.returncode, 1)
        (self.home / "flncli.json").unlink()
        self.assertIn("is not there", self.run_("list").stderr)

    def test_a_part_of_the_wrong_kind_is_left_out_and_named(self):
        (self.home / "flncli.json").write_text('\ufeff{"settings": [], "agents": 5, "flows": {"x": "y"}, "models": "small", "limits": [], "work_dir": null, "routines": {}}', encoding="utf-8")
        self.assertEqual(self.run_("list").returncode, 0)
        out = self.run_("check").stdout
        for k in ("settings must be an object", "flow x must be", "routines must be a list"):
            self.assertIn(k, out)

    def test_a_damaged_pointer_to_the_folder_makes_no_new_one(self):
        user = self.home / ".config" / "flncli" / "config.json"
        user.parent.mkdir(parents=True)
        for text in ("", "[]", '{"home"'):
            user.write_text(text)
            env = {k: v for k, v in os.environ.items() if k != "FLNCLI_HOME"}
            p = subprocess.run([*system.PYTHON, str(CORE / "flncli.py")], capture_output=True, text=True, timeout=60, env={**env, "HOME": str(self.home), "USERPROFILE": str(self.home)})
            self.assertIn("flncli use", p.stderr)
            self.assertNotIn("no setup yet", p.stdout)

    def server(self, port=None):
        p = subprocess.run([*system.PYTHON, str(CORE / "board.py"), "start", "--port", str(port or PORT)], capture_output=True, text=True, timeout=60, env={**os.environ, "FLNCLI_HOME": str(self.home)})
        self.addCleanup(self.stop)
        return p

    def stop(self):
        subprocess.run([*system.PYTHON, str(CORE / "board.py"), "stop"], capture_output=True, env={**os.environ, "FLNCLI_HOME": str(self.home)})

    def test_one_page_for_one_folder(self):
        pid = self.home / "state" / ".board.pid"
        first = self.server()
        self.assertIn(f":{PORT}/", first.stdout, first.stderr)
        was, process = pid.read_text(), (self.home / "state" / ".board.process").read_text()
        for damaged in ("", f"{PORT + 1} wrong"):
            pid.write_text(damaged)
            self.assertTrue(until(lambda: pid.read_text() == was, 12))
        pid.write_text("")
        again = self.server()  # it finds no page, and yet there is one
        self.assertIn(f":{PORT}/", again.stdout, again.stderr)
        self.assertEqual((self.home / "state" / ".board.process").read_text(), process)
        self.stop()  # the second server, which waited, does not take its place
        time.sleep(0.5)
        self.assertTrue(until(lambda: board.free(PORT), 10))
        self.assertEqual((self.home / "state" / ".board.process").read_text(), process)

    def test_a_taken_port_is_left_alone(self):
        import socket
        with socket.socket() as s:  # held, and nobody answers there
            s.bind(("127.0.0.1", PORT + 3))
            self.assertFalse(board.free(PORT + 3))
            p = self.server(PORT + 3)
            self.assertIn(f":{PORT + 4}/", p.stdout, p.stderr)


class Page(Clean):
    """The real handler in this process, so that a fault can be made."""
    def setUp(self):
        super().setUp()
        self.gh = board.Github()
        self.server = board.Server(("127.0.0.1", 0), http.server.BaseHTTPRequestHandler)
        self.port = self.server.server_address[1]
        self.server.RequestHandlerClass = board.handler(self.port, board.Links(), self.gh, "owner")
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def get(self, path):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("GET", path, headers={"X-Board-Token": board.page_key(self.port)})
        r = c.getresponse()
        return r.status, json.loads(r.read())

    def test_a_fault_is_an_answer(self):
        for fault in (KeyError("odd"), SystemExit("in a script")):
            with mock.patch.object(board, "snapshot", side_effect=fault):
                code, said = self.get("/data")
            self.assertEqual(code, 500)
            self.assertIn(type(fault).__name__, said["error"])
        self.assertEqual(self.get("/data")[0], 200)

    def test_a_closed_tab_is_no_crash(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            for e in (BrokenPipeError(), ConnectionResetError(), TimeoutError()):
                try:
                    raise e
                except OSError:
                    self.server.handle_error(None, ("127.0.0.1", 1))
            self.assertEqual(err.getvalue(), "")
            try:
                raise KeyError("real")
            except KeyError:
                self.server.handle_error(None, ("127.0.0.1", 1))
            self.assertIn("KeyError", err.getvalue())


if __name__ == "__main__":
    unittest.main()
