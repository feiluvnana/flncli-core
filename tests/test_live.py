"""What really happens right now, and what a restart does to it: the helpers of the chat, items that nobody handed back, and a yes in flight."""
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

sys.path.insert(0, str(Path(__file__).resolve().parent))
from home import CORE  # noqa: E402
import board  # noqa: E402
import config  # noqa: E402
import helpers  # noqa: E402
import progress  # noqa: E402
import services  # noqa: E402
import stats  # noqa: E402
import test_core  # noqa: E402
from test_page_modules import ALL, run  # noqa: E402

flncli = test_core.flncli
at = lambda minutes: (datetime.datetime.now().astimezone() - datetime.timedelta(minutes=minutes)).isoformat(timespec="seconds")


class Claude:
    """Made-up files as Claude Code writes them."""
    def __init__(self, test):
        self.home = Path(tempfile.mkdtemp())
        for p in (mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}), mock.patch.object(stats, "LOG", self.home / "log.jsonl")):
            p.start()
            test.addCleanup(p.stop)

    def chat(self, id_, agent="claude"):
        stats.log("event", type="note", n=1)
        stats.log("chat", agent=agent, id=id_, flow="work")
        self.dir = self.home / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(config.WORK)) / id_ / "subagents"

    def step(self, text, name="Bash"):
        return {"type": "assistant", "message": {"content": [{"type": "text", "text": "ok"}, {"type": "tool_use", "name": name, "input": {"command": "x", **({"description": text} if text else {})}}]}}

    def helper(self, id_, task, *steps, silent=0.0, finished=False, meta=True):
        self.dir.mkdir(parents=True, exist_ok=True)
        path, about = self.dir / f"agent-{id_}.jsonl", self.dir / f"agent-{id_}.meta.json"
        rows = [{"type": "attachment"}, {"type": "user", "timestamp": "2030-01-01T00:00:00.000Z", "message": {"content": task}}, *steps]
        with path.open("a", encoding="utf-8") as f:
            f.write("".join(json.dumps(x) + "\n" for x in (steps if path.stat().st_size else rows)))
        if meta:
            about.write_text(json.dumps({"agentType": "x", "description": "Job of the helper", **({"finished": True} if finished else {})}), encoding="utf-8")
        then = time.time() - silent * 60
        for p in (path, *([about] if meta else [])):
            os.utime(p, (then, then))
        return path


class Files(unittest.TestCase):
    def setUp(self):
        self.claude = Claude(self)
        self.claude.chat("c-1")

    def see(self, key="AB-1"):
        return helpers.of(key, helpers.look())

    def test_what_a_helper_does_now(self):
        path = self.claude.helper("1", "Do `AB-1` now", self.claude.step("Run the tests"))
        got = self.see()
        self.assertEqual((got["doing"], got["ended"], got["name"]), ("Run the tests", False, "Job of the helper"))
        self.assertEqual(datetime.datetime.fromisoformat(got["since"]), datetime.datetime(2030, 1, 1, tzinfo=datetime.timezone.utc))
        self.claude.helper("1", "", self.claude.step("", "Edit"))
        self.assertEqual(self.see()["doing"], "Changing files")
        self.claude.helper("1", "", self.claude.step("", "Unheard"))
        self.assertEqual(self.see()["doing"], "Job of the helper")
        with path.open("a", encoding="utf-8") as f:  # a line that is not written to its end yet
            f.write(json.dumps(self.claude.step("Write\nthe " + "note " * 90))[:-3])
        self.assertEqual(self.see()["doing"], "Job of the helper")
        with path.open("a", encoding="utf-8") as f:
            f.write("]}}\n")
        self.assertRegex(self.see()["doing"], "^Write the note .{100}")
        self.assertLessEqual(len(self.see()["doing"]), 120)

    def test_only_the_end_of_a_big_file_is_read(self):
        path = self.claude.helper("1", "AB-1", self.claude.step("Early"), {"type": "user", "message": {"content": "x" * helpers.TAIL}}, self.claude.step("Late"))
        read = []
        with mock.patch.object(helpers, "_new", lambda p, a, b, new=helpers._new: (read.append(b - a), new(p, a, b))[1]):
            self.assertEqual([self.see()["doing"] for _ in range(3)], ["Late"] * 3)
            self.assertLessEqual(max(n for n in read), helpers.TAIL)
            self.assertLess(sum(read), path.stat().st_size + 2000)  # what did not grow is not read again

    def test_the_key_is_a_whole_word_of_the_first_message(self):
        self.claude.helper("1", [{"type": "text", "text": "Look at AB-10, XAB-1, AB-1-x and AB-1.2"}], self.claude.step("flncli board show AB-1"))
        self.assertIsNone(self.see())
        for text in ("Do AB-1.", "AB-1の返事", "`AB-1`: go", "(AB-1)", "work/AB-1/app"):
            self.assertTrue(helpers.of("AB-1", [{"task": text, "ended": False, "at": ""}]), text)
        self.claude.helper("3", "Write the report")
        self.assertIsNone(self.see("report"))

    def test_ended_killed_and_going_on(self):
        self.claude.helper("1", "AB-1", silent=5, finished=True)
        self.assertEqual((self.see()["ended"], self.see()["finished"]), (True, True))
        self.claude.helper("2", "Check AB-1", self.claude.step("Read it"), silent=9)  # one that runs counts more than one that ended later
        self.assertEqual((self.see()["ended"], self.see()["doing"]), (False, "Read it"))
        self.claude.helper("2", "", self.claude.step("Read it"), silent=helpers.GONE + 1)  # a killed one has no `finished`
        self.assertEqual((self.see()["ended"], self.see()["name"]), (True, "Job of the helper"))
        os.utime(self.claude.dir / "agent-1.jsonl")  # it got another message
        self.assertFalse(self.see()["ended"])

    def test_only_the_newest_chat_is_alive(self):
        self.claude.helper("1", "AB-1", self.claude.step("Old"))
        self.assertTrue(self.see())
        self.claude.chat("c-2")
        self.assertIsNone(self.see())
        self.assertEqual(helpers.of("AB-1", helpers.look(1))["doing"], "Old")
        self.claude.helper("1", "AB-1", self.claude.step("New"))
        self.assertEqual(self.see()["doing"], "New")
        self.claude.chat("c-3", "other")
        self.assertEqual((helpers.look(), helpers.look(9)), ([], []))

    def test_another_format_is_no_information(self):
        for n, text in enumerate(("", "[]\n", "no json\n", '{"type": "user"}\n', '{"type": "user", "message": {"content": 5}, "timestamp": 7}\n')):
            self.claude.helper(f"x{n}", "AB-1").write_text(text, encoding="utf-8")
        self.claude.helper("y", "AB-1", meta=False)
        self.claude.helper("z", "AB-1").with_suffix(".meta.json").write_text("[1]", encoding="utf-8")
        self.assertEqual([(x["task"], x["doing"]) for x in helpers.look()], [("AB-1", "")])
        with stats.LOG.open("a", encoding="utf-8") as f:
            f.write('{"kind": "chat", "id\n')
        self.assertEqual(len(helpers.look()), 1)
        stats.LOG.unlink()
        self.assertEqual(helpers.look(), [])


class States(unittest.TestCase):
    def state(self, helper=None, seen=30, **more):
        c = {"key": "AB-1", "turn": "claude", "action": "Fix it", "updated": at(seen), "seen_at": at(seen), "seq": 1, "seen": 1, **more}
        return progress.of(c, True, False, helper={"since": at(20), "doing": "Run the tests", "ended": False, **helper} if helper else None)

    def test_a_helper_at_work_is_seen_at_work(self):
        got = self.state({"at": at(1)})
        self.assertEqual({k: got[k] for k in ("state", "step", "since", "last")}, {"state": "working", "step": "Run the tests", "since": at(20), "last": at(1)})
        silent = self.state({"at": at(12)})
        self.assertEqual((silent["state"], silent["step"], silent["name"]), ("stopped", "Run the tests", "No sign from your assistant for 12 min"))

    def test_ended_without_handing_back(self):
        self.assertEqual(self.state({"at": at(3), "ended": True})["state"], "idle")
        self.assertEqual(self.state({"at": at(1), "ended": True})["state"], "working")  # the assistant still reads its answer
        self.assertEqual(self.state({"at": at(9), "ended": True}, seen=5)["state"], "working")  # it was for an earlier step
        self.assertEqual(self.state({"at": at(9), "ended": True}, seen=5, told=1)["state"], "idle")  # reminded, and still nothing
        self.assertEqual(self.state({"at": at(3), "ended": True}, seq=2, inbox=[{"seq": 2, "type": "note", "at": at(1)}])["state"], "waiting")

    def test_without_helpers_time_decides(self):
        self.assertEqual([self.state(seen=n)["state"] for n in (14, 16)], ["working", "stopped"])
        self.assertNotIn("last", self.state(seen=1))

    def test_an_interrupted_item_says_so(self):
        c = {"key": "AB-1", "turn": "claude", "updated": at(1)}
        self.assertEqual((progress.of(c, False, False)["state"], progress.of(c, False, False)["name"]), ("off", "Interrupted, continues when your assistant is open"))
        self.assertIn("Saved", progress.of({**c, "inbox": [{"seq": 1, "at": at(1)}]}, False, False)["name"])

    def test_every_text_has_vietnamese(self):
        words = json.loads((CORE / "lang" / "vi.json").read_text(encoding="utf-8"))
        texts = [*progress.NAMES.values(), *helpers.WORDS.values(), *board.LOST.values(), board.DOING, board.AGAIN, "Sent. Waiting for an answer", progress.of({"turn": "claude"}, False, False)["name"],
                 self.state({"at": at(12)})["name"], "5 s ago", "5 min ago", "5 h ago"]
        self.assertEqual([t for t in texts if board.say(t, words) == t], [])


class Reminder(unittest.TestCase):
    def setUp(self):
        self.claude = Claude(self)
        self.claude.chat("c-1")
        self.mine = set()

    def put(self, key, **more):
        c = {"key": key, "title": key, "stage": "code", "turn": "claude", "action": "Working", "updated": at(30), "seen_at": at(30), "seq": 1, "seen": 1, "inbox": [{"seq": 1, "at": at(30), "type": "allow"}], **more}
        path = board.SD / f"{key}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(c), encoding="utf-8")
        self.mine.add(key)
        self.addCleanup(path.unlink, missing_ok=True)

    def old(self, minutes):
        """The item as it is, but nothing happened to it since."""
        return {**{k: v for k, v in board.load(board.SD / "LB-1.json").items() if k != "key"}, "updated": at(minutes), "seen_at": at(minutes)}

    def wait(self):
        new = [e for e in board.wait([], 0.3) if e.get("key") in self.mine]  # other tests of this process leave items
        board.taken(new)
        return [(e["type"], e["key"]) for e in new]

    def test_an_item_left_behind_is_named_once(self):
        self.put("LB-1")
        self.claude.helper("1", "LB-1", silent=5, finished=True)
        self.assertEqual(self.wait(), [("unfinished", "LB-1")])
        self.assertNotIn("told", board.brief(board.load(board.SD / "LB-1.json")))
        self.put("LB-1", **self.old(60))  # long after
        self.assertEqual(self.wait(), [])
        with board.locked("LB-1", "you") as s:  # something new from the user
            board.add_event(s, type="note", text="And?")
        self.assertEqual(self.wait(), [("note", "LB-1")])
        self.put("LB-1", **self.old(9))
        self.claude.helper("1", "", silent=5, finished=True)
        self.assertEqual(self.wait(), [("unfinished", "LB-1")])

    def test_never_while_a_helper_runs(self):
        self.put("LB-2")
        self.put("LB-3", back={"stage": "action", "turn": "you"})  # its note was read long ago
        for silent in (0, 20):  # also a long silent command is work
            self.claude.helper("1", "Do LB-2 and LB-3", self.claude.step("Build"), silent=silent)
            self.assertEqual(self.wait(), [])
        self.claude.helper("1", "", silent=helpers.GONE + 1)
        self.put("LB-2", updated=at(50), seen_at=at(50))
        self.put("LB-3", updated=at(50), seen_at=at(50), back={"stage": "action", "turn": "you"})
        self.assertEqual(sorted(self.wait()), [("unfinished", "LB-2"), ("unfinished", "LB-3")])

    def test_a_new_chat_learns_what_the_last_helper_did(self):
        self.put("LB-4", now="Half of it is done", open_from=1, send={"do": "Reply", "to": "Ann", "text": "Hi"})
        self.claude.helper("1", "LB-4", self.claude.step("Post the reply"), silent=8)

        def told():
            with contextlib.redirect_stdout(io.StringIO()) as out:
                board.resume()
            return out.getvalue()
        self.assertIn("works on it, so leave it", told())  # the same chat asks again
        self.claude.chat("c-2")
        text = told()
        for part in ("Half of it is done", "was stopped", "Post the reply", "may already have gone out"):
            self.assertIn(part, text)
        self.assertNotIn("just now", text)
        os.utime(self.claude.home / ".claude" / "projects" / self.claude.dir.parent.parent.name / "c-1" / "subagents" / "agent-1.jsonl")
        self.assertIn("just now", told())


class Restart(unittest.TestCase):
    """Through the page itself."""
    call, click, item = test_core.Page.call, test_core.Page.click, test_core.Page.item
    tearDownClass = classmethod(test_core.Page.tearDownClass.__func__)

    @classmethod
    def setUpClass(cls):
        with mock.patch.object(board, "start", lambda port, start=board.start: start(int(os.environ.get("FLNCLI_TEST_PORT", 8860)))):
            test_core.Page.setUpClass.__func__(cls)
        cls.port = cls.url.rsplit(":", 1)[1]

    def allow(self, key):
        flncli("board", "put", key, given=json.dumps({"title": "Reply", "stage": "action", "turn": "you", "why": "She asked", "send": {"do": "Reply", "to": "Ann", "text": "Hi", "why": "She asked"}}))
        self.click({"type": "allow", "key": key, "mark": self.item(key)["send"]["mark"]})

    def board(self, *args):
        """In this process, so the time to wait can be short."""
        with mock.patch.object(sys, "argv", ["board.py", *args, "--port", self.port]), mock.patch.object(board, "HOLD", 0.2), contextlib.redirect_stdout(io.StringIO()):
            board.main()

    def test_sent_hands_the_item_over(self):
        self.allow("RS-1")
        self.assertIn("still says", flncli("board", "sent", "RS-1", "one"))  # the event was not read, so nobody knows what it is
        self.allow("RS-1")
        flncli("board", "wait", "RS-1", "--seconds", "5")
        self.assertIn("waits for others", flncli("board", "sent", "RS-1", "the reply, to Ann"))
        got = self.item("RS-1")
        self.assertEqual((got["group"], got["waits"]["kind"], got["running"], got.get("send")), ("others", "reply", None, None))
        self.allow("RS-1")
        flncli("board", "wait", "RS-1", "--seconds", "5")
        flncli("board", "put", "RS-1", given=json.dumps({"turn": "claude", "action": "Two more to do"}))
        flncli("board", "sent", "RS-1", "the first")
        self.assertEqual((self.item("RS-1")["turn"], self.item("RS-1")["action"]), ("claude", "Two more to do"))

    def test_a_restart_never_loses_a_yes_in_silence(self):
        self.allow("RS-2")
        flncli("board", "wait", "RS-2", "--seconds", "5")
        self.allow("RS-3")  # nobody read this one
        with self.assertRaisesRegex(SystemExit, "Not restarted.*RS-2"):
            self.board("restart")
        self.assertIsNotNone(board.allowed("RS-2"))
        self.assertTrue(set(board.held()) >= {"RS-2", "RS-3"})
        self.board("restart", "--now")
        self.assertEqual((board.held(), board.allowed("RS-2"), board.allowed("RS-3")), ([], None, None))
        for key, read in (("RS-2", True), ("RS-3", False)):
            got = self.item(key)
            self.assertEqual((got["turn"], got["action"], got["why"], got["send"]["allowed"], got["running"]), ("you", board.AGAIN, board.LOST[read], False, None))
        self.assertEqual(flncli("board", "wait", "RS-3", "--seconds", "1").strip(), "[]")
        flncli("board", "sent", "RS-2", "it had gone out")  # the helper was just done
        self.assertEqual((self.item("RS-2")["turn"], self.item("RS-2").get("why")), ("others", None))
        self.click({"type": "allow", "key": "RS-3", "mark": self.item("RS-3")["send"]["mark"]})
        self.assertEqual((self.item("RS-3")["action"], self.item("RS-3").get("why")), (board.DOING, None))
        flncli("board", "wait", "RS-3", "--seconds", "5")
        flncli("board", "sent", "RS-3", "the reply")
        self.board("restart")  # nothing is open any more

    def test_the_button_waits_until_it_is_sent(self):
        self.allow("RS-4")
        flncli("board", "wait", "RS-4", "--seconds", "5")
        begun = self.call("/data")["start"]
        self.assertEqual(self.click({"type": "restart"}), {"held": True})
        time.sleep(2)
        self.assertEqual(self.call("/data")["start"], begun)
        flncli("board", "sent", "RS-4", "the reply")

        def again():
            with contextlib.suppress(OSError):
                return self.call("/data")["start"] != begun
        end = time.time() + 60  # a computer of GitHub can be slow
        while not again():
            self.assertLess(time.time(), end)
            time.sleep(0.2)
        self.assertEqual(self.item("RS-4")["turn"], "others")

    def test_a_restart_says_what_it_stopped_and_starts_nothing(self):
        flncli("board", "put", "RS-5", given=json.dumps({"title": "Try it", "stage": "test", "turn": "you", "services": [
            {"id": "app", "label": "App", "dir": str(CORE), "actions": [{"id": "on", "label": "Start", "run": [sys.executable, "-c", "import time; time.sleep(60)"]}]}]}))
        see = lambda: self.item("RS-5")["services"][0]["actions"][0]
        go = lambda: self.click({"type": "service_run", "key": "RS-5", "service": "app", "action": "on", "hash": see()["hash"]})
        go()
        self.assertEqual(see()["state"], "running")
        for _ in range(2):  # the second one does not forget it
            self.board("restart", "--now")
            self.assertEqual(see()["state"], "cut")
        go()
        self.assertEqual(see()["state"], "running")
        self.assertEqual([x for x in json.loads(services.NOTE.read_text()) if x[0] == "RS-5"], [["RS-5", "app", "on"]])


@unittest.skipUnless(shutil.which("node"), "needs node")
class Line(unittest.TestCase):
    def draw(self, **running):
        item = {"key": "W-1", "title": "Fix", "stage": "code", "turn": "claude", "group": "claude", "action": "Fix the total", "label": None, "tally": {"total": 0, "open": 0}, "running": {"since": at(9), "step": "", "name": "N", **running}}
        return run("sel='W-1';return detail()+list()", ALL, items=[item])

    def test_one_line_that_moves(self):
        page = self.draw(state="working", step="Run <b>the</b> tests", last=at(3))
        self.assertIn('class="spin"', page)
        self.assertIn("3 min ago", page)
        self.assertIn("Run &lt;b&gt;the&lt;/b&gt; tests", page)
        self.assertEqual(page.count('class="run"'), 1)

    def test_a_step_changes_its_words_only(self):
        """The page is not drawn again, so nothing is lost under the hand of the user."""
        item = {"key": "W-1", "title": "Fix", "stage": "code", "turn": "claude", "group": "claude", "action": "Fix it", "label": None, "tally": {"total": 0, "open": 0},
                "running": {"state": "working", "name": "N", "since": at(9), "step": "One", "last": at(3), "key": "W-1"}}
        code = """sel="W-1";draw(true);const main=$("main").innerHTML,step={innerHTML:""},e={dataset:{live:"W-1",ago:D.items[0].running.last},firstChild:{data:""},previousElementSibling:step};document.querySelectorAll=q=>q==="[data-live]"?[e]:[];
$("main").innerHTML="kept";D.items[0].running={...D.items[0].running,step:"Two <b>",last:NEW};draw();tick();const kept=$("main").innerHTML;D.items[0].action="Other";draw();return[main,kept,step.innerHTML,e.firstChild.data,$("main").innerHTML]"""
        first, kept, step, ago, later = run(code.replace("NEW", json.dumps(at(1))), ALL, items=[item])
        self.assertRegex(first, 'One</span><span aria-live="off" data-live="W-1"')
        self.assertEqual((kept, step, ago), ("kept", "Two &lt;b&gt;", "1 min ago"))
        self.assertIn("Other", later)

    def test_no_spinner_when_nothing_moves(self):
        for state, word in (("idle", "Ended unfinished"), ("stopped", "No news"), ("off", "Assistant is off")):
            page = self.draw(state=state, step="Run the tests")
            self.assertNotIn('class="spin"', page, state)
            self.assertIn(word, page)
            self.assertEqual("Last step:" in page, state == "stopped")

    def test_a_stopped_command_says_why(self):
        item = {"key": "W-1", "title": "Fix", "stage": "test", "turn": "you", "group": "you", "label": None, "tally": {"total": 0, "open": 0}, "tests": [{"id": "t", "do": "Open it"}],
                "services": [{"id": "app", "label": "App", "dir": "/x", "actions": [{"id": "on", "label": "Start", "cmd": "x", "hash": "h", "state": "cut"}]}]}
        self.assertIn("flncli was restarted, and that stopped this", run("sel='W-1';return detail()", ALL, items=[item]))


if __name__ == "__main__":
    unittest.main()
