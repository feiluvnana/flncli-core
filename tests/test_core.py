"""Runs on Windows, macOS and Linux with the standard library only. No agent and no GitHub login needed."""
import ast
import contextlib
import datetime
import inspect
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from home import CORE, ROOT  # noqa: E402
import agents  # noqa: E402
import board  # noqa: E402
import config  # noqa: E402
import progress  # noqa: E402
import stats  # noqa: E402
import system  # noqa: E402
import history  # noqa: E402
import loader  # noqa: E402
import memory  # noqa: E402
import pre  # noqa: E402
import ready  # noqa: E402
import routine  # noqa: E402
import same  # noqa: E402
import slack  # noqa: E402
import watch  # noqa: E402

NAMES = {"GitHub", "Graphviz", "Slack", "Backlog", "Figma", "Google", "Sentry"}  # the same in every language
KEYS = {"Enter", "Escape", "M", "T"}  # keyboard keys and parts of a time, never shown
ROW = {"kind": "issue", "from": "x", "ref": "r", "title": "t", "url": "", "sig": "1"}


def flncli(*args, given=""):
    p = subprocess.run([*system.PYTHON, str(CORE / "flncli.py"), *args], input=given, capture_output=True, text=True, encoding="utf-8", timeout=60)
    if p.returncode:
        raise AssertionError(p.stdout + p.stderr)
    return p.stdout


def git(*args):
    subprocess.run(["git", "-C", str(ROOT / "repo"), "-c", "user.name=t", "-c", "user.email=t@example.com", *args], check=True, capture_output=True)


class Page(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        port = board.start(int(os.environ.get("FLNCLI_TEST_PORT", 8790)))
        cls.url = f"http://127.0.0.1:{port}"
        cls.token = board.page_key(int(cls.url.rsplit(":", 1)[1]))  # how a browser gets it: test_enter.py

    @classmethod
    def tearDownClass(cls):
        flncli("board", "stop")
        time.sleep(0.5)
        assert board.running() is None

    def call(self, path, body=None, token=None, host=None):
        r = urllib.request.Request(self.url + path, json.dumps(body).encode() if body is not None else None, {"X-Board-Token": token or self.token})
        if host:
            r.add_header("Host", host)
        return json.loads(urllib.request.urlopen(r, timeout=20).read())

    def test_skipped_is_not_done(self):
        """A skip leaves the list, tells the assistant to stop, is counted apart from done and can be undone."""
        see = lambda key: next(i for i in self.call("/data")["items"] if i["key"] == key)
        count = lambda k: self.call("/stats")["days"].get(datetime.date.today().isoformat(), {}).get(k, 0)
        for key, more in (("SK-1", {"stage": "code", "turn": "claude"}), ("SK-2", {"stage": "action", "turn": "you"}), ("SK-3", {"stage": "candidate", "turn": "you"})):
            with board.locked(key) as s:
                s.update(title=f"Try {key}", url=f"https://example.com/{key}", action="Something", **more)
        done, skips = count("finished") + count("handled"), count("skipped")
        with board.locked("news") as s:
            s["kind"] = "news"
            board.add_event(s, type="news", items=[{**ROW, "key": "SK-1", "ref": "SK-1"}])
        for key in ("SK-1", "SK-2", "SK-3"):
            self.call("/act", {"type": "close", "key": key, "how": "skipped"})
            self.assertEqual((see(key)["stage"], see(key)["skipped"]), ("done", True))
        self.assertEqual((count("skipped") - skips, count("finished") + count("handled")), (3, done))
        self.assertFalse({"SK-1", "SK-2", "SK-3"} & {r["key"] for r in self.call("/stats")["record"]})
        self.assertFalse([e for e in board.unread(board.load(board.SD / "news.json")) if any(i["ref"] == "SK-1" for i in e.get("items", []))])
        board.Github().tell([{**ROW, "ref": "SK-1b", "title": "New comment", "url": "https://example.com/SK-1"}])  # news about it wakes nobody
        self.assertFalse([e for e in board.unread(board.load(board.SD / "news.json")) if any(i["ref"] == "SK-1b" for i in e.get("items", []))])
        self.assertTrue(see("SK-1")["skipped"])
        self.assertEqual([(e["type"], e["how"]) for e in json.loads(flncli("board", "wait", "SK-1", "--seconds", "5"))], [("close", "skipped")])
        self.assertIn("SK-1 | skipped", flncli("board", "list"))
        self.assertEqual([(x["kind"], x["how"]) for x in self.call("/history?SK-1") if x["kind"] == "close"], [("close", "skipped")])
        for key in ("SK-1", "SK-2", "SK-3"):
            self.call("/act", {"type": "reopen", "key": key})
        self.assertEqual([(see(k)["stage"], see(k)["turn"], see(k).get("skipped")) for k in ("SK-1", "SK-2", "SK-3")], [("code", "claude", None), ("action", "you", None), ("candidate", "you", None)])
        self.assertEqual([e["type"] for e in json.loads(flncli("board", "wait", "SK-1", "--seconds", "5"))], ["reopen"])  # it was told to stop, so it is told to go on
        self.assertEqual(count("skipped"), skips)
        self.call("/act", {"type": "close", "key": "SK-2", "how": "done"})
        self.assertEqual((see("SK-2").get("skipped"), count("finished") + count("handled")), (None, done + 1))
        for key in ("SK-1", "SK-2", "SK-3"):
            (board.SD / f"{key}.json").unlink()

    def test_strangers_are_refused(self):
        for more in ({"token": "wrong"}, {"host": "evil.example"}):
            with self.assertRaises(urllib.error.HTTPError) as e:
                self.call("/data", **more)
            self.assertEqual(e.exception.code, 403)
        self.assertNotIn(self.token, urllib.request.urlopen(self.url).read().decode())  # another user of this computer has no key

    def item(self, key):
        return next(i for i in self.call("/data")["items"] if i["key"] == key)

    def test_what_runs_is_shown_until_it_ends(self):
        """Sent, picked up, silent and off are told apart from real state. A check says which source is being read."""
        at = lambda n: (datetime.datetime.now().astimezone() - datetime.timedelta(minutes=n)).isoformat(timespec="seconds")
        sent = {"key": "RUN-0", "turn": "claude", "updated": at(3), "seen": 1, "inbox": [{"seq": 1, "type": "note", "at": at(9)}, {"seq": 2, "type": "note", "at": at(3)}]}
        kind = lambda c, *a: (progress.of(c, *a) or {}).get("state")
        self.assertEqual([kind(sent, True, False), kind(sent, False, True), kind(sent, False, False)], ["waiting", "waiting", "off"])
        self.assertEqual(progress.of(sent, True, False)["since"], sent["inbox"][1]["at"])
        read = {**sent, "seen": 2, "seen_at": at(2), "action": "Fix the total"}
        self.assertEqual({k: progress.of(read, False, True)[k] for k in ("state", "since", "step")}, {"state": "working", "since": read["seen_at"], "step": "Fix the total"})
        self.assertEqual([kind({**read, "seen_at": at(60), "updated": at(50)}, True, False), kind(read, False, False)], ["stopped", "off"])
        self.assertEqual([kind({**read, "turn": "you"}, True, False), kind({**read, "stage": "done"}, True, False)], [None, None])
        self.assertIn("answering", progress.of({**read, "key": "chat"}, True, False)["name"])
        ask = {"inbox": [{"seq": 1, "type": "scan", "at": at(1), "mode": "all"}]}
        states = [(progress.scan(n, t, l, b) or {}).get("state") for n, t, l, b in ((ask, [], True, False), (ask, [], False, False), ({}, [{"type": "scan"}], False, True), ({}, [{"type": "scan"}], True, False))]
        self.assertEqual(states, ["waiting", "off", "working", None])
        # the same on the page, from the click to the answer
        board.wait([], 0.1)
        flncli("board", "put", "RUN-1", given=json.dumps({"title": "Round the total", "stage": "review", "turn": "you", "action": "Read it"}))
        self.assertIsNone(self.item("RUN-1")["running"])
        board.LISTEN.unlink(missing_ok=True)
        board.BUSY.unlink(missing_ok=True)
        self.call("/act", {"type": "note", "key": "RUN-1", "text": "Round down"})
        self.assertEqual(self.item("RUN-1")["running"]["state"], "off")
        flncli("board", "wait", "RUN-1", "--seconds", "5")
        self.assertEqual(self.item("RUN-1")["running"]["state"], "working")
        flncli("board", "put", "RUN-1", given=json.dumps({"turn": "you", "action": "Look at it"}))
        self.assertIsNone(self.item("RUN-1")["running"])
        gh, steps = board.Github(), []
        gh.look = lambda: steps.append(dict(gh.running))
        gh.round()
        self.assertEqual([(s["name"], bool(s["since"])) for s in steps] + [gh.running], [("Checking for new work", True), None])

    def test_nothing_is_lost_when_a_chat_dies(self):
        flncli("board", "put", "D-1", given=json.dumps({"title": "x", "stage": "candidate", "turn": "you", "now": "Half done"}))
        self.call("/act", {"type": "pick", "key": "D-1"})
        got = board.wait(["D-1"], 5)  # printed nowhere, as when the chat dies
        self.assertEqual(json.loads(flncli("board", "wait", "D-1", "--seconds", "5"))[0]["seq"], got[0]["seq"])
        out = flncli("board", "resume")
        self.assertIn("Half done", out)
        self.assertIn('"pick"', out)
        for text in ("First wish", "Second wish"):  # two chats read these, and both died
            self.call("/act", {"type": "note", "key": "D-1", "text": text})
            flncli("board", "wait", "D-1", "--seconds", "5")
        out = flncli("board", "resume")
        self.assertTrue("First wish" in out and "Second wish" in out)
        flncli("board", "put", "D-1", given='{"turn": "you"}')
        flncli("board", "put", "D-1", given='{"turn": "claude"}')
        self.assertNotIn("First wish", flncli("board", "resume"))  # finished work is not repeated

    def test_long_text_is_refused_not_cut(self):
        flncli("board", "put", "L-1", given='{"title": "x", "stage": "code"}')
        for n, ok in ((9000, True), (30_000, False)):
            try:
                self.call("/act", {"type": "note", "key": "L-1", "text": "a" * n})
                self.assertTrue(ok)
            except urllib.error.HTTPError as e:
                self.assertFalse(ok)
                self.assertIn("too long", e.read().decode())
        self.assertEqual(len(json.loads(flncli("board", "wait", "L-1", "--seconds", "5"))[0]["text"]), 9000)

    def test_bad_items_are_refused_and_never_break_the_page(self):
        for bad in ("[]", "{", '{"title": "x", "how": "Do this"}', '{"title": 5}', '{"stage": "code"}', '{"title": "x", "stage": "nope"}',
                    '{"title": "x", "pr": 5}', '{"title": "x", "due": "next week"}', '{"title": "x", "after": 5}', '{"title": "x", "after": "me/a#7"}', '{"title": "x", "env": {"urls": "http"}}', '{"title": "x", "challenge": {"items": ["q"]}}'):
            with self.assertRaises(AssertionError):
                flncli("board", "put", "BAD-1", given=bad)
        path = ROOT / "state" / "BAD-2.json"
        path.write_text('{"key": "BAD-2", "how": 5')
        os.utime(path, (1, 1))
        self.assertTrue(self.item("BAD-2")["broken"])
        self.assertIn("BAD-2 | cannot be read", flncli("list"))
        path.unlink()

    def test_the_own_notes_of_flncli_are_no_broken_items(self):
        for name in ("improve", "tidy"):
            path = ROOT / "state" / f"{name}.json"
            was = path.read_bytes() if path.exists() else None
            path.write_text('{"asked": "2030-01-01"}')
            os.utime(path, (1, 1))
            try:
                self.assertNotIn(name, [i["key"] for i in self.call("/data")["items"]])
                self.assertNotIn(f"{name} | cannot be read", flncli("list"))
            finally:
                path.write_bytes(was) if was is not None else path.unlink()

    def test_everyday_buttons(self):
        key = self.call("/act", {"type": "add", "title": "Call the bank"})
        flncli("add", "Water the plants", "--due", "2020-01-02")
        key = next(i["key"] for i in self.call("/data")["items"] if i["title"] == "Call the bank")
        self.assertTrue(next(i for i in self.call("/data")["items"] if i["title"] == "Water the plants")["urgent"])
        self.call("/act", {"type": "later", "key": key, "until": "tomorrow"})
        self.assertTrue(self.item(key)["later"])
        self.call("/act", {"type": "later", "key": key, "until": ""})
        self.assertFalse(self.item(key)["later"])
        self.call("/act", {"type": "close", "key": key, "how": "done"})
        self.call("/act", {"type": "reopen", "key": key})
        self.assertEqual((self.item(key)["stage"], self.item(key)["turn"]), ("action", "you"))
        self.call("/act", {"type": "note", "key": key, "text": "Find the number first"})
        self.assertEqual([e["text"] for e in json.loads(flncli("board", "wait", key, "--seconds", "5")) if e["type"] == "note"], ["Find the number first"])
        self.call("/act", {"type": "learned", "text": "Shorter replies"})
        flncli("board", "learn", "Never on Fridays")
        self.assertEqual(self.call("/data")["learned"].split("\n"), ["Shorter replies", "- Never on Fridays", ""])
        flncli("board", "sent", key, "A letter")
        self.assertEqual(self.call("/stats")["sent"][-1]["what"], "A letter")
        with self.assertRaises(urllib.error.HTTPError):  # only files that an item names
            self.call("/act", {"type": "reveal", "key": key, "path": str(ROOT)})

    def test_waiting_too_long_comes_back(self):
        flncli("board", "put", "W-1", given=json.dumps({"title": "x", "stage": "ready", "turn": "others", "action": "Waiting", "waits_for": "Mai"}))
        path = ROOT / "state" / "W-1.json"
        c = json.loads(path.read_text())
        path.write_text(json.dumps({**c, "since": "2020-01-01T09:00:00+00:00"}))
        self.assertEqual(self.item("W-1")["turn"], "you")
        self.call("/act", {"type": "nudge", "key": "W-1", "how": "reminded"})  # waits again, the work is not closed
        self.assertEqual((self.item("W-1")["turn"], self.item("W-1")["stage"]), ("others", "ready"))
        self.assertNotIn("nudge", self.item("W-1"))
        path.write_text(json.dumps({**c, "since": "2020-01-01T09:00:00+00:00"}))
        self.assertIn("nudge", self.item("W-1"))
        self.call("/act", {"type": "nudge", "key": "W-1", "how": "skipped"})  # only the reminder goes, and nothing says that one was sent
        c = self.item("W-1")
        self.assertEqual((c["turn"], c["stage"], c.get("nudge"), c.get("sent"), c.get("skipped")), ("others", "ready", None, None, None))
        self.call("/act", {"type": "nudge", "key": "W-1", "how": "answered"})
        self.assertEqual(self.item("W-1")["turn"], "claude")

    def test_a_skipped_step_is_over_but_not_done(self):
        put = lambda *ids: flncli("board", "put", "W-3", given=json.dumps({"title": "x", "stage": "ready", "turn": "claude", "action": "Working", "todo": [{"id": i, "text": f"Step {i}", "day": "2030-01-08"} for i in ids]}))
        put("a", "b")
        self.assertEqual(self.item("W-3")["group"], "you")
        self.call("/act", {"type": "todo", "key": "W-3", "id": "a", "how": "skipped"})
        self.call("/act", {"type": "todo", "key": "W-3", "id": "b"})
        put("a", "b")  # the same steps again bring neither back
        c = self.item("W-3")
        self.assertEqual([(bool(t.get("done")), bool(t.get("skipped"))) for t in c["todo"]], [(False, True), (True, False)])
        self.assertEqual((c["group"], c["stage"], c.get("skipped")), ("claude", "ready", None))
        self.assertEqual([(x["kind"], x["what"]) for x in self.call("/history?W-3") if x["kind"].startswith("todo_")], [("todo_skipped", "Step a"), ("todo_done", "Step b")])
        with self.assertRaises(urllib.error.HTTPError):
            self.call("/act", {"type": "todo", "key": "W-3", "id": "a"})

    def test_a_given_task_is_no_permission(self):
        put = lambda **c: flncli("board", "put", "W-4", given=json.dumps(c))
        put(title="Answer Mai", stage="action", turn="you", action="Answer her")
        self.assertEqual(self.call("/act", {"type": "give", "key": "W-4"}), {"key": "W-4"})
        self.assertEqual((self.item("W-4")["stage"], self.item("W-4")["turn"]), ("code", "claude"))
        told = json.loads(flncli("board", "wait", "W-4", "--seconds", "5"))
        self.assertEqual([(e["type"], e["text"]) for e in told], [("note", board.GIVE)])
        put(turn="you", send={"do": "Post a comment", "to": "Mai", "text": "Hello", "why": "She asked"})
        self.call("/act", {"type": "give", "key": "W-4"})  # also when a text already waits for the yes
        self.assertFalse(self.item("W-4")["send"]["allowed"])
        self.assertIsNone(board.allowed("W-4"))

    def test_put_off_is_not_waiting_and_comes_back(self):
        put = lambda **c: flncli("board", "put", "W-2", given=json.dumps(c))
        with self.assertRaisesRegex(AssertionError, "waits_for"):  # nobody named, so nobody can tell what it waits for
            put(title="x", stage="ready", turn="others", action="On hold", hold=True)
        with self.assertRaisesRegex(AssertionError, "later must be the day"):
            put(title="x", stage="ready", turn="others", action="On hold", later="soon")
        day = (datetime.date.today() + datetime.timedelta(days=9)).isoformat()
        put(title="x", stage="ready", turn="others", action="On hold until Mai is back", hold=True, later=day)
        self.assertEqual((self.item("W-2")["group"], self.item("W-2")["later"][:10]), ("later", day))
        path = ROOT / "state" / "W-2.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), "later": "2020-01-01T08:00:00+00:00"}))
        self.assertEqual((self.item("W-2")["group"], self.item("W-2")["action"]), ("you", "The day it was put off to has come. Go on, or put it off again"))
        path.write_text(json.dumps({**json.loads(path.read_text()), "later": "", "since": "2020-01-01T09:00:00+00:00"}))  # held without a date, from 1.0.0
        self.assertEqual(self.item("W-2")["group"], "you")

    def test_an_answered_note_gives_the_item_back(self):
        put = lambda **c: flncli("board", "put", "W-3", given=json.dumps(c))
        state = lambda: [self.item("W-3")[k] for k in ("stage", "turn", "action")]
        put(title="x", stage="test", turn="you", action="Try the new form")
        for text in ("Turn the mock off", "And restart the app"):
            self.call("/act", {"type": "note", "key": "W-3", "text": text})
        self.assertEqual(state(), ["test", "claude", "Doing what you asked"])
        put(now="Turning it off")  # says nothing about whose turn it is
        flncli("board", "reply", "W-3", given="Both done")
        self.assertEqual(state(), ["test", "you", "Try the new form"])
        self.call("/act", {"type": "note", "key": "W-3", "text": "One more"})
        put(turn="others", waits_for="Mai", stage="ready", action="Mai answers first")
        flncli("board", "reply", "W-3", given="Asked her")
        self.assertEqual(state(), ["ready", "others", "Mai answers first"])
        flncli("board", "put", "W-3", given='{"stage": "done"}')
        self.call("/act", {"type": "note", "key": "W-3", "text": "What was this about?"})
        flncli("board", "reply", "W-3", given="A form")
        self.assertEqual(state()[:2], ["done", "done"])

    def test_a_skip_by_the_assistant_stays_until_the_user_asks(self):
        put = lambda **c: flncli("board", "put", "SK-1", given=json.dumps(c))
        put(title="Old idea", stage="test", turn="you", action="Try it")
        self.call("/act", {"type": "note", "key": "SK-1", "text": "Skip this one"})
        put(skipped=True)
        self.assertEqual(self.item("SK-1")["group"], "skipped")
        for bad in ({"stage": "code"}, {"stage": "action", "turn": "you"}):
            with self.assertRaisesRegex(AssertionError, "The user skipped this"):
                put(**bad)
        put(now="Nothing to do")
        self.assertEqual(self.item("SK-1")["group"], "skipped")
        put(skipped=None)
        self.assertEqual([self.item("SK-1").get(k) for k in ("stage", "turn", "action", "skipped", "was")], ["test", "you", "Try it", None, None])
        put(skipped=True)
        put(skipped=None, stage="action", action="Decide")
        self.assertEqual([self.item("SK-1").get(k) for k in ("stage", "turn", "action")], ["action", "you", "Decide"])
        put(skipped=True)
        self.call("/act", {"type": "reopen", "key": "SK-1"})  # the button on the page does the same
        self.assertEqual([self.item("SK-1").get(k) for k in ("stage", "turn", "action")], ["action", "you", "Decide"])

    def test_skipped_work_does_not_come_back_under_another_name(self):
        put = lambda key, **c: flncli("board", "put", key, given=json.dumps({"title": "Look at it", "url": "https://github.com/example/shop/pull/71", "stage": "candidate", "turn": "you", "action": "Take it", **c}))
        put("SN-1")
        self.call("/act", {"type": "close", "key": "SN-1", "how": "skipped"})
        with self.assertRaisesRegex(AssertionError, "skipped this as SN-1"):
            put("SN-2")
        self.assertFalse((ROOT / "state" / "SN-2.json").exists())
        put("SN-2", skipped=None)  # the user asked for it
        self.assertEqual(self.item("SN-2")["group"], "lead")

    def test_skipped_work_in_the_archive_does_not_come_back_unless_the_user_asks(self):
        put = lambda key, **c: flncli("board", "put", key, given=json.dumps({"title": "Look at it", "url": "https://github.com/example/shop/pull/73", "stage": "candidate", "turn": "you", "action": "Take it", **c}))
        put("SV-1")
        self.call("/act", {"type": "close", "key": "SV-1", "how": "skipped"})
        (board.SD / "archive").mkdir(exist_ok=True)
        away = board.SD / "archive" / "SV-1.json"
        (board.SD / "SV-1.json").replace(away)
        for key in ("SV-1", "SV-2"):
            with self.assertRaisesRegex(AssertionError, "skipped this as SV-1"):
                put(key)
        self.assertTrue(board.unwanted({"ref": "x", "url": "https://github.com/example/shop/pull/73"}, board.skipped()))
        put("SV-1", skipped=None)
        self.assertEqual((self.item("SV-1")["group"], away.exists()), ("lead", False))
        self.assertFalse(board.unwanted({"ref": "x", "url": "https://github.com/example/shop/pull/73"}, board.skipped()))

    def test_a_skipped_request_about_the_users_own_pr_does_not_block_the_pr(self):
        put = lambda key, **c: flncli("board", "put", key, given=json.dumps({"title": "Fix the build", "stage": "action", "turn": "you", "action": "Look", **c}))
        put("SO-1", **{"from": "Slack", "url": "https://github.com/example/shop/pull/72"})
        self.call("/act", {"type": "close", "key": "SO-1", "how": "skipped"})
        with self.assertRaisesRegex(AssertionError, "skipped this as SO-1"):
            put("SO-2", url="https://github.com/example/shop/pull/72")
        put("SO-2", pr=["example/shop#72"])
        self.assertEqual(self.item("SO-2")["group"], "you")

    def test_what_is_the_users_starts_however_much_waits(self):
        for n in range(4):
            flncli("board", "put", f"WAIT-{n}", given=json.dumps({"title": "x", "stage": "test", "turn": "you", "action": "Try it"}))
        at = lambda ref: (board.Github().tell([{**ROW, "ref": ref, "title": ref, "url": f"https://example.com/{ref}"}]), (c := board.load(board.SD / f"{ref}.json"))["stage"], c["turn"])[1:]
        self.assertEqual(at("MINE-1"), ("code", "claude"))
        with mock.patch.dict(config.CFG, {"modules": {"work": {"review_limit": 4}}}):  # only when the user set a limit
            self.assertEqual(at("MINE-2"), ("candidate", "you"))

    def test_a_merge_that_only_others_can_do_is_not_the_users_turn(self):
        """GitHub says only that the merge is blocked. The item says that somebody else has the right."""
        gh = board.Github()
        pr = {"ref": "me/shop#91", "title": "Mine", "url": "https://github.com/me/shop/pull/91", "turn": "you", "action": "Approved, but GitHub blocks the merge. See why on GitHub", "why": "", "ci": "SUCCESS", "since": board.now(), "at": board.now(),
              "reviews": 1, "requested": 0, "threads": 0, "draft": False, "decision": "APPROVED", "conflict": False, "blocked": True}
        gh.data["open"] = [pr]
        shown = lambda: next((i["group"], i["action"]) for i in board.snapshot(gh)["items"] if i["key"] == "MERGE-1")
        flncli("board", "put", "MERGE-1", given=json.dumps({"title": "Mine", "stage": "ready", "turn": "others", "waits_for": "Mai, who may merge", "action": "Mai merges it", "pr": ["me/shop#91"]}))
        self.assertEqual(shown(), ("others", "Mai merges it"))
        gh.data["open"] = [{**pr, "blocked": False, "action": "Fix the merge conflict"}]  # everything else GitHub says is news
        self.assertEqual(shown(), ("you", "Fix the merge conflict"))
        flncli("board", "put", "MERGE-1", given=json.dumps({"turn": "you", "action": "Look"}))
        gh.data["open"] = [pr]
        self.assertEqual(shown()[0], "you")

    def test_each_language_of_the_page_has_its_own_name(self):
        self.assertEqual(config.interfaces(), {"en": "English", "vi": "Tiếng Việt"})

    def test_an_action_never_ends_inside_a_word(self):
        self.assertEqual(board.start_of("Short one"), "Short one")
        long = board.start_of("word " * 40)
        self.assertTrue(len(long) <= 90 and long.endswith("word…"), long)
        self.assertEqual(len(board.start_of("あ" * 200)), 90)

    def test_working_on_a_note_does_not_keep_the_item(self):
        put = lambda **c: flncli("board", "put", "BK-1", given=json.dumps(c))
        put(title="Texts", stage="action", turn="you", action="Read them")
        self.call("/act", {"type": "note", "key": "BK-1", "text": "Is the second one right?"})
        put(turn="claude", action="Working on it")
        flncli("board", "reply", "BK-1", given="Yes")
        self.assertEqual([self.item("BK-1").get(k) for k in ("turn", "action", "back")], ["you", "Read them", None])

    def test_a_note_that_was_read_and_forgotten_is_named(self):
        flncli("board", "put", "FG-1", given=json.dumps({"title": "Good to know", "stage": "action", "turn": "you", "action": "Read it", "fyi": True}))
        self.call("/act", {"type": "note", "key": "FG-1", "text": "Is it still true?"})
        path = ROOT / "state" / "FG-1.json"
        flncli("board", "wait", "FG-1", "--seconds", "5")
        self.assertIn("flncli board reply FG-1", flncli("board", "resume"))
        c = json.loads(path.read_text())
        self.assertFalse(board.unanswered(c))  # a chat works on it
        path.write_text(json.dumps({**c, "updated": "2020-01-01T09:00:00+00:00", "seen_at": "2020-01-01T09:00:00+00:00"}))
        told = lambda: [e["key"] for e in json.loads(flncli("board", "wait", "--seconds", "2")) if e["type"] == "unanswered"]
        self.assertEqual(told(), ["FG-1"])
        self.assertEqual(told(), [])  # said once, not in a circle
        flncli("board", "reply", "FG-1", given="Yes")
        self.assertEqual([self.item("FG-1")[k] for k in ("stage", "turn", "action")], ["action", "you", "Read it"])

    def test_sent_is_remembered(self):
        flncli("board", "put", "W-4", given=json.dumps({"title": "x", "stage": "ready", "turn": "others", "action": "Waiting", "waits_for": "Mai", "url": "https://github.com/example/shop/pull/7"}))
        self.assertFalse(self.item("W-4").get("sent"))
        flncli("board", "sent", "W-4", "A review")
        self.assertTrue(self.item("W-4")["sent"])

    def test_the_newest_chat_listens(self):
        while json.loads(flncli("board", "wait", "--seconds", "1")):  # what other tests left unread
            pass
        old = subprocess.Popen([*system.PYTHON, str(CORE / "board.py"), "wait", "--seconds", "30"], stdout=subprocess.PIPE, text=True)
        time.sleep(0.7)
        flncli("board", "wait", "--seconds", "1")
        self.assertIn("replaced", old.communicate(timeout=20)[0])

    def test_a_copy_of_the_folder_leaves_this_page_alone(self):
        """It has the port and the key of this page in its state."""
        copy = Path(tempfile.mkdtemp()).resolve() / "home"
        shutil.copytree(ROOT, copy)
        run = lambda *a: subprocess.run([sys.executable, str(CORE / "flncli.py"), *a], env={**os.environ, "FLNCLI_HOME": str(copy)}, capture_output=True, text=True, encoding="utf-8")
        run("stop")
        port = board.running()[0]  # `stop` in the copy did not end it
        other = run("board", "start", "--port", str(port))
        self.addCleanup(run, "stop")
        self.assertIsNotNone(board.running(), other)
        self.assertNotIn(f":{port}/", other.stdout, other)

    def test_a_renamed_folder_is_still_the_same(self):
        with tempfile.TemporaryDirectory() as d:
            one, two = Path(d) / "one", Path(d) / "two"
            one.mkdir()
            with mock.patch.object(board, "SD", one):
                mark = board.folder_mark()
            one.rename(two)
            one.mkdir()
            with mock.patch.object(board, "SD", two):
                self.assertEqual(board.folder_mark(), mark)
            with mock.patch.object(board, "SD", one):
                self.assertNotEqual(board.folder_mark(), mark)

    def test_two_starts_give_one_page(self):
        ps = [subprocess.Popen([*system.PYTHON, str(CORE / "board.py"), "start"], stdout=subprocess.PIPE, text=True) for _ in range(3)]
        self.assertEqual(len({p.communicate(timeout=60)[0].partition("?")[0] for p in ps}), 1)  # each link has its own code

    def click(self, body, origin=None):
        """As the page itself does it: with its key and its own address."""
        r = urllib.request.Request(self.url + "/act", json.dumps(body).encode(), {"X-Board-Token": self.token, "Origin": origin or self.url})
        return json.loads(urllib.request.urlopen(r, timeout=20).read())

    def test_open_questions_never_block_a_task(self):
        q = {"choices": ["Yes", "No"], "right": "Yes", "why": "It is so", "remember": "So it is"}
        flncli("board", "put", "T-77", given=json.dumps({"title": "Fix the cart", "stage": "quiz", "turn": "you", "challenge": {
            "items": [{"id": "q1", "question": "One?", **q}, {"id": "q2", "question": "Two?", **q}]}}))
        self.call("/act", {"type": "answer", "key": "T-77", "id": "q1", "pick": "Yes"})
        self.call("/act", {"type": "skip_quiz", "key": "T-77"})
        s = self.item("T-77")
        self.assertEqual((s["turn"], s["tally"]["open"], s["challenge"]["items"][1].get("verdict")), ("claude", 1, None))
        self.assertEqual([e["type"] for e in board.load(board.SD / "T-77.json")["inbox"]], ["skip_quiz"])
        flncli("board", "wait", "--seconds", "1")
        flncli("board", "put", "T-77", given='{"stage": "done", "turn": "others"}')
        self.assertEqual(self.item("T-77")["stage"], "done")
        flncli("board", "put", "T-77", given='{"challenge": null}')
        self.assertEqual([x["id"] for x in self.item("T-77")["challenge"]["items"]], ["q1"])

    def test_the_item_of_the_old_practice_is_in_no_list(self):
        old = board.SD / "practice.json"
        old.write_text(json.dumps({"key": "practice", "title": "Old practice", "kind": "practice", "stage": "quiz", "turn": "you", "action": "Answer", "inbox": []}))
        try:
            self.assertNotIn("Old practice", json.dumps(self.call("/data")) + flncli("board", "list") + flncli("board", "resume"))
            with self.assertRaises(Exception):
                flncli("board", "put", "practice", given='{"title": "Practice", "stage": "quiz"}')
        finally:
            old.unlink()

    def test_question_goes_round(self):
        q = {"question": "Why?", "choices": ["Because é", "No reason"], "right": "Because é", "why": "SECRET why", "remember": "SECRET rule"}
        flncli("board", "put", "T-9", given=json.dumps({"title": "Tâche 日本語", "stage": "quiz", "turn": "you", "challenge": {
            "current": "q1", "items": [{"id": "q1", **q}, {"id": "q2", **q, "question": "And this?"}]}}))
        self.assertNotIn("SECRET", json.dumps(self.call("/data")))
        self.call("/act", {"type": "answer", "key": "T-9", "id": "q1", "pick": "No reason"})
        shown = self.item("T-9")["challenge"]["items"]
        self.assertEqual((shown[0]["verdict"], shown[0]["right"], shown[0]["remember"]), ("wrong", "Because é", "SECRET rule"))
        self.assertNotIn("why", shown[1])
        self.assertEqual(board.load(board.SD / "T-9.json").get("inbox", []), [])  # marked here, so no agent is asked
        self.assertGreaterEqual(self.call("/stats")["days"][datetime.date.today().isoformat()]["answered"], 1)

    def test_only_a_click_on_the_page_allows(self):
        put = lambda **x: flncli("board", "put", "Y-1", given=json.dumps(x))
        may = lambda: board.allowed("Y-1")
        put(title="Reply", stage="action", turn="you", send={"do": "Post a comment", "to": "Ann", "text": "Hello", "why": "She asked"})
        self.assertIsNone(may())
        first = self.item("Y-1")["send"]["mark"]
        for body, more in (({"type": "allow", "mark": "0" * 64}, {}), ({"type": "allow", "mark": first}, {"origin": "http://evil.example"})):
            with self.assertRaises(urllib.error.HTTPError):
                self.click({"key": "Y-1", **body}, **more)
        with self.assertRaises(urllib.error.HTTPError):  # the token alone is not the page
            self.call("/act", {"type": "allow", "key": "Y-1", "mark": first})
        self.assertIsNone(may())
        self.click({"type": "allow", "key": "Y-1", "mark": first})
        self.assertEqual((may() or {}).get("text"), "Hello")
        self.assertIn("exactly this", flncli("board", "allowed", "Y-1"))
        put(send={"text": "Hello, and more"})  # another text needs another yes
        self.assertIsNone(may())
        put(send={"text": "Hello"})
        self.assertIsNone(may())
        self.click({"type": "deny", "key": "Y-1", "mark": self.item("Y-1")["send"]["mark"], "text": "Shorter"})
        self.assertNotIn("send", self.item("Y-1"))
        told = [e["type"] for e in json.loads(flncli("board", "wait", "Y-1", "--seconds", "5"))]
        self.assertEqual(told, ["allow", "deny"])
        kinds = [x["kind"] for x in self.call("/history?Y-1")]
        for k in ("allow", "deny"):
            self.assertIn(k, kinds)

    def test_a_question_and_the_talk_about_an_item(self):
        flncli("board", "put", "Y-2", given=json.dumps({"title": "Plan", "stage": "action", "turn": "you", "question": {"text": "Which day?", "options": ["Monday", "Friday"]}}))
        self.call("/act", {"type": "reply", "key": "Y-2", "text": "Friday"})
        self.assertNotIn("question", self.item("Y-2"))
        self.assertEqual(json.loads(flncli("board", "wait", "Y-2", "--seconds", "5"))[0]["type"], "reply")
        flncli("board", "said", "Y-2", "Make it short", "Done, one page")
        talk = json.dumps(self.call("/history?Y-2"))
        for part in ("Which day?", "Friday", "Make it short", "Done, one page"):
            self.assertIn(part, talk)
        self.assertEqual(self.call("/history?NOTHING-1"), [])

    def test_a_note_about_nothing_goes_to_the_chat(self):
        self.assertEqual(self.call("/act", {"type": "note", "key": "chat", "text": "Plan my week"})["key"], "chat")
        self.assertEqual(json.loads(flncli("board", "wait", "chat", "--seconds", "5"))[0]["text"], "Plan my week")
        self.assertNotIn("chat", [i["key"] for i in self.call("/data")["items"]])

    def test_missing_explanations_are_shown(self):
        flncli("board", "put", "W-1", given=json.dumps({"title": "Fix", "stage": "review", "turn": "claude", "draft": "A text"}))
        self.assertTrue(self.item("W-1")["unexplained"])
        flncli("board", "put", "W-1", given=json.dumps({"did": [{"id": "1", "what": "Changed the sum", "why": "It was wrong for zero"}]}))
        self.assertFalse(self.item("W-1")["unexplained"])
        for bad in ("text", ["text"], [{"id": "2", "what": "No reason given"}]):
            with self.assertRaises(AssertionError, msg=str(bad)):
                flncli("board", "put", "W-1", given=json.dumps({"did": bad}))
        self.assertEqual(self.item("W-1")["title"], "Fix")

    def test_the_page_speaks_the_chosen_language(self):
        self.assertIn("<title>flncli</title>", urllib.request.urlopen(self.url).read().decode())
        self.assertEqual(self.call("/data")["lang"].get("Settings"), "Cài đặt")

    def test_your_own_words_win_and_a_broken_file_is_ignored(self):
        own = config.ROOT / "lang" / "vi.json"
        own.parent.mkdir(exist_ok=True)
        own.write_text(json.dumps({"Settings": "Tùy chỉnh", "My own step": "Bước riêng", "odd": 1}))
        words = self.call("/data")["lang"]
        self.assertEqual((words["Settings"], words["My own step"], words["Skip"], "odd" in words), ("Tùy chỉnh", "Bước riêng", "Bỏ qua", False))
        own.write_text("{")
        self.assertEqual(self.call("/data")["lang"]["Settings"], "Cài đặt")
        own.unlink()

    def test_the_chat_page_lists_past_chats(self):
        self.call("/act", {"type": "note", "key": "chat", "text": "Which day is free?"})
        flncli("board", "said", "chat", "And tomorrow?", "Friday is free")
        first = self.call("/chats")[0]
        self.assertTrue(first["open"])
        self.assertIn("Friday is free", json.dumps(self.call(f"/chat?{first['id']}")))
        self.assertEqual(self.call("/chat?../../flncli"), [])

    def test_two_chats_at_once_each_get_their_own_answer(self):
        self.call("/act", {"type": "note", "key": "chat", "text": "Hi"})
        with board.locked("chat") as s:  # what other tests left there
            s.update(pending={}, answers=[], turn="others")
        ask = lambda text, chat: self.call("/act", {"type": "note", "key": "chat", "chat": chat, "text": text})["chat"]
        texts = lambda i: [x["text"] for x in self.call(f"/chat?{i}")]
        a, b = ask("Plan my week", "new"), ask("What is a mutex?", "new")
        self.assertNotEqual(a, b)
        got = {e["chat"]: e for e in json.loads(flncli("board", "wait", "chat", "--seconds", "5")) if e.get("chat") in (a, b)}
        self.assertIn("new", got[a])
        self.assertEqual(got[a]["reply_with"], f"flncli board reply chat:{a}")
        flncli("board", "reply", f"chat:{a}", given="Monday first")
        chat = self.call("/data")["chat"]
        self.assertEqual((chat["turn"], list(chat["pending"]), a in chat["answers"]), ("claude", [b], True))  # the other one still waits
        flncli("board", "reply", "chat", given="A lock")  # an assistant that names no chat answers the one that waits
        self.assertEqual((texts(a), texts(b)), (["Plan my week", "Monday first"], ["What is a mutex?", "A lock"]))
        self.assertEqual(self.call("/data")["chat"]["turn"], "you")
        self.call("/act", {"type": "seen", "key": "chat", "chat": b})
        chat = self.call("/data")["chat"]
        self.assertEqual((a in chat["answers"], b in chat["answers"]), (True, False))
        self.call("/act", {"type": "seen", "key": "chat", "chat": a})
        self.assertEqual(ask("And Tuesday?", a), a)
        last = json.loads(flncli("board", "wait", "chat", "--seconds", "5"))[-1]
        self.assertEqual((last["earlier"], "new" in last), (["you: Plan my week", "agent: Monday first"], False))  # it was in another chat in between
        self.assertNotIn("earlier", json.dumps(self.call(f"/chat?{a}")))
        flncli("board", "put", f"chat:{a}", given=json.dumps({"turn": "you", "question": {"text": "Which day?"}}))
        ask("Thanks", b)
        self.assertEqual(self.call("/data")["chat"]["talk"], a)  # the question stays where it was asked
        self.call("/act", {"type": "reply", "key": "chat", "text": "Friday"})
        self.assertEqual(texts(a)[-1], "Friday")
        with self.assertRaises(urllib.error.HTTPError):
            ask("Hello", "20000101-000000")
        with self.assertRaises(AssertionError):
            flncli("board", "reply", "chat:20000101-000000", given="x")

    def test_the_memory_page_reads_asks_and_undoes(self):
        page = self.call("/memory")
        entry = next(e for g in page["groups"] for e in g["entries"] if g["id"] == "lessons" and e["editable"])
        self.assertIn("text", self.call(f"/memory/entry?id={urllib.parse.quote(entry['id'])}"))
        self.call("/act", {"type": "memory_ask", "text": "Remember this: be brief"})
        told = next(e for e in json.loads(flncli("board", "wait", "chat", "--seconds", "5")) if e.get("text") == "Remember this: be brief")
        self.assertIn("memory.py", told["guide"])
        self.assertNotIn("memory.py", str([m["text"] for m in self.call(f"/chat?{self.call('/chats')[0]['id']}")]))  # the user sees their own words only
        memory.apply(entry["id"], "- Be brief\n", "Added a lesson", "The user asked for it")
        change = self.call("/memory")["history"][0]
        self.assertTrue(change["can_undo"])
        self.call("/act", {"type": "memory_undo", "change": change["change"]})
        self.assertTrue(next(c for c in self.call("/memory")["history"] if c["change"] == change["change"])["undone"])
        for body in ({"type": "memory_undo", "change": "nothing"}, {"type": "memory_ask", "text": ""}):
            with self.assertRaises(urllib.error.HTTPError):
                self.call("/act", body)
        for path in ("/chats", "/chat?x", "/memory", "/memory/entry?id=x"):
            with self.assertRaises(urllib.error.HTTPError) as e:
                self.call(path, token="wrong")
            self.assertEqual(e.exception.code, 403)

    def test_diff_has_committed_changed_and_new_files(self):
        (ROOT / "repo").mkdir()
        git("init", "-b", "main")
        (ROOT / "repo" / "a.txt").write_text("one\n")
        git("add", ".")
        git("commit", "-m", "a")
        git("checkout", "-b", "work")
        (ROOT / "repo" / "a.txt").write_text("two\n")
        git("commit", "-am", "b")
        (ROOT / "repo" / "new.txt").write_text("new\n")
        (ROOT / "repo" / "báo cáo.txt").write_text("x\n")
        flncli("board", "put", "T-8", given=json.dumps({"title": "x", "stage": "code", "turn": "claude", "repos": [{"name": "r", "dir": str(ROOT / "repo"), "base": "main"}]}))
        text = self.call("/diff?key=T-8&repo=0")["text"]
        for part in ("-one", "+two", "+new", "b/báo cáo.txt"):
            self.assertIn(part, text)
        out = flncli("board", "pre", "T-8")
        self.assertIn("LOOK  r: everything is committed", out)
        self.assertIn("Lesson: Names (because of báo cáo.txt)", out)
        self.assertNotIn("Money", out)
        self.assertEqual([x["title"] for x in self.call("/diff?key=T-8&repo=0")["lessons"]], ["Names"])

    def test_code_is_shown_with_what_each_change_is_for(self):
        repo = ROOT / "sums"
        repo.mkdir()
        run = lambda *a: subprocess.run(["git", "-C", str(repo), "-c", "user.name=a", "-c", "user.email=a@example.com", *a], check=True, capture_output=True)
        run("init", "-b", "main")
        (repo / "sum.py").write_text("total = 1\nprint(total)\n")
        run("add", ".")
        run("commit", "-m", "a")
        run("checkout", "-b", "work")
        (repo / "sum.py").write_text("total = 2\nprint(total)\nprint('end')\n")
        put = lambda **x: flncli("board", "put", "X-1", given=json.dumps(x))
        put(title="Sum", stage="code", turn="claude", repos=[{"name": "r", "dir": str(repo), "base": "main"}])
        with self.assertRaisesRegex(AssertionError, "Not explained yet: sums: sum.py: 1, 3"):
            put(turn="you")
        tell = lambda **x: flncli("board", "explain", "X-1", given=json.dumps([{"file": "sum.py", **x}]))
        for bad in ({"text": "Adds one"}, {"what": "Adds one"}, {"what": "Adds one", "why": "Adds one"}):
            with self.assertRaisesRegex(AssertionError, "what it is for"):
                tell(lines="1", **bad)
        tell(lines="1", what="Counts the **last** row too", why="The total was one too low", **{"for": "Finding r1"})
        self.assertIn("ok", tell(lines="3", what="Prints an end line", why="So a cut output is seen"))
        with self.assertRaisesRegex(AssertionError, "the finding 'r1' needs why"):
            put(turn="you", review=[{"id": "r1", "severity": "HIGH", "text": "Last row missing", "status": "Fixed"}])
        put(turn="you", review=[{"id": "r1", "severity": "HIGH", "text": "Last row missing", "why": "Bills were too low", "fix": "Counted it", "status": "Fixed"}])
        note = self.call("/diff?key=X-1&repo=0")["explained"]["sum.py"]["notes"][0]
        self.assertEqual((note["text"], note["why"], note["for"], note["rows"]), ("Counts the **last** row too", "The total was one too low", "Finding r1", ["o1", "n1"]))
        self.assertNotIn("explain-r", flncli("board", "pre", "X-1"))
        (repo / "sum.py").write_text("total = 3\nprint(total)\nprint('end')\n")  # the note was for other code
        put(now="Still open")  # a small update of an item that is already shown is never refused
        with self.assertRaises(AssertionError):
            put(turn="you")

    def test_a_long_new_file_and_a_big_removal_can_be_explained(self):
        repo = ROOT / "long"
        repo.mkdir()
        run = lambda *a: subprocess.run(["git", "-C", str(repo), "-c", "user.name=a", "-c", "user.email=a@example.com", *a], check=True, capture_output=True)
        run("init", "-b", "main")
        (repo / "old.py").write_text("".join(f"old_{n}\n" for n in range(25)))
        run("add", ".")
        run("commit", "-m", "a")
        (repo / "old.py").write_text("short\n")
        (repo / "new.py").write_text("".join(f"line_{n % 50}\n" for n in range(1000)))  # the same code comes again and again
        flncli("board", "put", "X-2", given=json.dumps({"title": "Long", "stage": "code", "turn": "claude", "repos": [{"name": "r", "dir": str(repo), "base": "main"}]}))
        tell = lambda rows: flncli("board", "explain", "X-2", given=json.dumps([{"what": f"Part {i}", "why": "Needed", **x} for i, x in enumerate(rows)]))
        with self.assertRaisesRegex(AssertionError, "at most 10 lines"):
            tell([{"file": "new.py", "lines": "1-11"}])
        self.assertIn("removed 1-25", tell([{"file": "old.py", "lines": "1"}]))  # the new line does not have to carry all that it replaces
        out = tell([*({"file": "new.py", "lines": f"{n}-{n + 9}"} for n in range(1, 1000, 10)), *({"file": "old.py", "side": "old", "lines": f"{n}-{n + 9}"} for n in (1, 11, 21))])
        self.assertIn("ok", out)
        flncli("board", "put", "X-2", given='{"turn": "you"}')

    def test_draft_without_code(self):
        flncli("board", "put", "T-5", given=json.dumps({"title": "Essay", "stage": "code", "turn": "you", "draft": "Dear all"}))
        self.call("/act", {"type": "code_review", "key": "T-5", "ok": True, "note": "Shorter"})
        news = json.loads(flncli("board", "wait", "T-5", "--seconds", "20"))
        self.assertEqual((news[0]["ok"], news[0]["note"]), (False, "Shorter"))
        self.assertEqual(self.item("T-5")["asked"], {"text": "Shorter", "draft": "Dear all"})
        self.assertNotIn("Essay", self.call("/daily")["text"].split("Waiting")[0].split("Today")[0])

    def test_about_tells_what_is_there(self):
        a = self.call("/about")
        self.assertEqual({f["id"]: f["about"] for f in a["flows"]}["study"], "Learn one thing a day.")
        self.assertTrue(all(f["about"] for f in a["flows"]))
        self.assertEqual(a["sources"], [{"name": "tickets", "about": "My tickets."}])
        self.assertIn("flncli setup", a["help"])

    def test_a_switch_keeps_the_page_and_what_the_user_allowed(self):
        body = {"type": "module", "name": "hours", "values": {"from": 7}}
        for ask in (lambda: self.call("/act", body), lambda: self.click(body, origin="http://evil.example")):
            with self.assertRaises(urllib.error.HTTPError) as e:
                ask()
            self.assertEqual(e.exception.code, 403)
        flncli("board", "put", "Y-2", given=json.dumps({"title": "Reply", "stage": "action", "turn": "you", "send": {"do": "Post", "to": "Ann", "text": "Hello"}}))
        self.click({"type": "allow", "key": "Y-2", "mark": self.item("Y-2")["send"]["mark"]})
        page = board.PIDFILE.read_text()
        self.click(body)
        self.assertEqual(json.loads((ROOT / "flncli.json").read_text())["modules"]["hours"]["from"], 7)
        flncli("board", "start")  # as the next `flncli` does
        self.assertEqual(board.PIDFILE.read_text(), page)
        self.assertEqual(board.allowed("Y-2")["text"], "Hello")

    def test_only_the_page_asks_for_an_install(self):
        self.assertRaisesRegex(urllib.error.HTTPError, "403", self.call, "/act", {"type": "install", "program": "gh"})
        self.assertRaisesRegex(urllib.error.HTTPError, "403", self.click, {"type": "install", "program": "gh"}, origin="http://evil.example")
        self.assertRaisesRegex(urllib.error.HTTPError, "400", self.click, {"type": "install", "program": "made-up", "text": "rm -rf ~", "command": "rm -rf ~"})
        self.assertFalse((board.SD / "install-made-up.json").exists())

    def test_questions_of_an_archived_task_can_still_be_answered(self):
        q = {"choices": ["Yes", "No"], "right": "Yes", "why": "It is so", "remember": "So it is"}
        flncli("board", "put", "OLD-7", given=json.dumps({"title": "Fix the cart", "stage": "done", "did": [{"id": "1", "what": "Fixed it", "why": "It broke"}], "challenge": {"items": [{"id": "q1", "question": "One?", **q}, {"id": "q2", "question": "Two?", **q}]}}))
        (board.SD / "archive").mkdir(exist_ok=True)
        os.replace(board.SD / "OLD-7.json", board.SD / "archive" / "OLD-7.json")
        row = lambda: next(i for i in self.call("/data")["quizzes"] if i["key"] == "OLD-7")
        self.assertEqual((row()["tally"]["open"], "challenge" in row()), (2, False))
        self.assertNotIn("right", self.call("/quiz?OLD-7")["challenge"]["items"][0])  # no answer before the click
        self.call("/act", {"type": "answer", "key": "OLD-7", "id": "q1", "pick": "Yes"})
        self.assertEqual((self.call("/quiz?OLD-7")["challenge"]["items"][0]["why"], row()["tally"]["open"]), ("It is so", 1))
        self.call("/act", {"type": "next", "key": "OLD-7"})
        self.assertEqual(self.call("/quiz?OLD-7")["challenge"]["current"], "q2")
        self.call("/act", {"type": "answer", "key": "OLD-7", "id": "q2", "pick": "No"})
        self.call("/act", {"type": "redo", "key": "OLD-7", "how": "missed"})
        self.assertEqual((row()["tally"]["open"], self.call("/quiz?OLD-7")["challenge"]["current"]), (1, "q2"))
        self.assertFalse((board.SD / "OLD-7.json").exists())  # it does not come back to the list
        with self.assertRaises(urllib.error.HTTPError):
            self.call("/act", {"type": "note", "key": "OLD-7", "text": "Hello"})

    def test_a_part_that_is_off_is_gone_but_an_approval_stays(self):
        base = ROOT / "modules"  # made-up modules of the user with the names of the parts. They are off until the user turns them on
        put = lambda key, **x: flncli("board", "put", key, given=json.dumps(x))
        q = {"id": "q1", "aspect": "What", "question": "Is it so?", "choices": ["Yes", "No"], "right": "Yes", "why": "It is so", "remember": "So it is"}
        put("O-1", title="Quiz", stage="quiz", turn="you", action="Answer", challenge={"items": [q]})
        put("O-2", title="Bare", stage="quiz", turn="you", action="Answer")
        put("chat", title="Chat", kind="chat", stage="action", turn="you", action="Read")
        parts = {"daily", "chat", "memory", "challenge"}
        gone = ("/daily", "/chats", "/chat?x", "/memory", "/memory/entry?id=x")
        posts = ({"type": "memory_ask", "text": "x"}, {"type": "memory_undo", "change": "x"}, {"type": "note", "key": "chat", "text": "x"}, {"type": "answer", "key": "O-1", "id": "q1", "pick": "Yes"}, {"type": "next", "key": "O-1"})

        def until(own):
            self.call("/act", {"type": "check"})  # the next round looks at the folders
            for _ in range(150):
                if {m["name"] for m in self.call("/data")["modules"] if m["own"]} == own:
                    return
                time.sleep(0.1)
            self.fail("the round did not see the folders")
        self.assertEqual(self.item("O-1")["challenge"]["items"][0]["id"], "q1")
        self.assertIn("text", self.call("/daily"))
        try:
            for n in parts:
                (base / n).mkdir(parents=True)
                (base / n / "module.json").write_text(json.dumps({"title": n, "about": "For a test."}))
            until(parts)
            for path in gone:
                for token, code in ((None, 404), ("wrong", 403)):
                    with self.subTest(path), self.assertRaises(urllib.error.HTTPError) as e:
                        self.call(path, token=token)
                    self.assertEqual(e.exception.code, code)
            for body in posts:
                with self.subTest(body["type"]), self.assertRaises(urllib.error.HTTPError) as e:
                    self.call("/act", body)
                self.assertIn("is off", e.exception.read().decode())
            d = self.call("/data")
            self.assertEqual((set(d["chat"].values()), "turn" in d["chat"], [i for i in d["items"] if i["key"] == "chat"]), ({None}, True, []))
            put("chat", send={"do": "Post", "to": "Ann", "text": "Hello"})
            self.click({"type": "allow", "key": "chat", "mark": self.item("chat")["send"]["mark"]})
            self.assertEqual(board.allowed("chat")["text"], "Hello")
            self.assertEqual(("challenge" in self.item("O-1"), self.item("O-1")["action"]), (False, "Skip the challenge"))
            self.assertIn("LOOK  Challenge is off", put("O-3", title="New", stage="code", turn="claude", challenge={"items": [q]}))
            self.assertNotIn("challenge", board.load(board.SD / "O-3.json"))
            for key in ("O-1", "O-2"):
                self.call("/act", {"type": "skip_quiz", "key": key})
                self.assertEqual(self.item(key)["action"], "Moving on without the challenge")
            self.assertEqual(len(board.load(board.SD / "O-1.json")["challenge"]["items"]), 1)  # nothing is lost
            for n in parts:
                self.click({"type": "module", "name": n, "values": {"on": True}})
            self.assertIn("text", self.call("/daily"))
            self.assertIn("challenge", self.item("O-1"))
            self.assertNotIn("chat", [i["key"] for i in self.call("/data")["items"]])
        finally:
            shutil.rmtree(base, True)
            cfg = json.loads((ROOT / "flncli.json").read_text())
            for n in parts:
                cfg.get("modules", {}).pop(n, None)
            (ROOT / "flncli.json").write_text(json.dumps(cfg))
            for k in ("O-1", "O-2", "O-3", "chat"):
                (board.SD / f"{k}.json").unlink(missing_ok=True)
            until(set())

    def test_settings_are_checked(self):
        for bad in ({"check_seconds": 1}, {"agents": {}}, {"sources": "evil.py"}, {"agent": "--x"}):
            with self.assertRaises(urllib.error.HTTPError):
                self.call("/act", {"type": "settings", "values": bad})
        self.call("/act", {"type": "settings", "values": {"check_seconds": 120}})
        self.assertEqual(json.loads((ROOT / "flncli.json").read_text())["settings"]["check_seconds"], 120)

    def test_recap_uses_the_projects_reader(self):
        flncli("board", "put", "T-7", given=json.dumps({"title": "x", "stage": "action", "turn": "you", "url": "https://example.com/7"}))
        self.call("/act", {"type": "recap", "key": "T-7", "kind": "recap", "lang": "English"})
        for _ in range(60):
            got = next(i for i in self.call("/data")["items"] if i["key"] == "T-7")["recap"]
            if "recap:English" in got:
                break
            time.sleep(0.25)
        self.assertIn("TEXT OF HTTPS://EXAMPLE.COM/7", got["recap:English"])

    def test_menu_file_is_short(self):
        flncli("board", "put", "T-6", given=json.dumps({"title": "A very long title", "short": "Reply", "from": "Chat", "stage": "action", "turn": "you"}))
        for _ in range(60):
            path = ROOT / "state" / ".menu-state"
            you = json.loads(path.read_text())["you"] if path.exists() else []
            if any(i["key"] == "T-6" for i in you):
                break
            time.sleep(0.25)
        self.assertIn(("Reply", "Chat"), [(i["title"], i["sub"]) for i in you])
        self.assertIn("T-6 | A very long title", flncli("board", "today"))


class Setup(unittest.TestCase):
    def run_it(self, home, *args, code=0):
        env = {**{k: v for k, v in os.environ.items() if k != "FLNCLI_HOME"}, "HOME": str(home), "USERPROFILE": str(home)}
        p = subprocess.run([*system.PYTHON, str(CORE / "flncli.py"), *args], cwd=home, env=env, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(p.returncode, code, p.stdout + p.stderr)
        return p.stdout + p.stderr

    def test_new_folder_is_made_and_found(self):
        home = Path(tempfile.mkdtemp()).resolve()
        self.assertIn("flncli setup", self.run_it(home, "list", code=1))
        code = f"import sys; sys.path.insert(0, {str(CORE)!r}); import os; os.environ['FLNCLI_HOME'] = {str(CORE / 'flows' / 'new')!r}; import config; config.create({str(home / 'mine')!r})"
        env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home)}
        subprocess.run([*system.PYTHON, "-B", "-c", code], env=env, check=True, capture_output=True)
        self.assertIn("state/", (home / "mine" / ".gitignore").read_text())
        self.assertEqual(self.run_it(home, "list"), "")
        self.assertFalse((CORE / "flows" / "new" / "state").exists())

    def test_check_finds_what_is_wrong(self):
        self.assertNotIn("FIX", flncli("check"))
        bad = Path(tempfile.mkdtemp()).resolve()
        (bad / "flncli.json").write_text(json.dumps({"work_dir": "nowhere", "settings": {"github_on": False}, "flows": {"x": {"file": "gone.md"}}}))
        self.assertIn("flncli setup", self.run_it(bad, "list", code=1))  # a folder is never used just because you are in it
        self.run_it(bad, "use", ".")
        out = self.run_it(bad, "check", code=1)
        self.assertIn("FIX  work_dir", out)
        self.assertIn("FIX  Flow x", out)


class Parts(unittest.TestCase):
    def forgotten(self, key, **more):
        """An item whose note a chat read long ago without an answer."""
        old, path = "2020-01-01T09:00:00+00:00", board.SD / f"{key}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        c = {"key": key, "title": key, "stage": "code", "turn": "claude", "action": "Working", "updated": old, "seen_at": old, "seq": 1, "seen": 1,
             "inbox": [{"seq": 1, "at": old, "type": "note", "text": "hi"}], "back": {"stage": "action", "turn": "you"}, **more}
        path.write_text(json.dumps({k: v for k, v in c.items() if v is not None}))
        self.addCleanup(path.unlink)
        return board.load(path)

    def test_a_forgotten_note_of_an_item_put_off_waits(self):
        self.assertTrue(board.unanswered(self.forgotten("FN-1")))
        self.assertFalse(board.unanswered(self.forgotten("FN-2", later="2999-01-01T09:00:00+00:00")))
        self.assertTrue(board.unanswered(self.forgotten("FN-3", later="2020-01-01T09:00:00+00:00")))  # that day has come

    def test_only_the_general_wait_names_a_forgotten_note(self):
        self.forgotten("FN-4")
        self.assertEqual(board.wait(["FN-4"], 0.5), [])
        self.assertEqual([e["type"] for e in board.wait([], 0.5) if e.get("key") == "FN-4"], ["unanswered"])

    def test_resume_leaves_out_what_is_only_good_to_know(self):
        self.forgotten("FN-5", fyi=True)
        self.forgotten("FN-6", fyi=True, back=None)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            board.resume()
        self.assertIn("## FN-5 ", out.getvalue())  # the user wrote a note there
        self.assertNotIn("FN-6", out.getvalue())

    def test_only_changes_are_news(self):
        row = {"kind": "ask", "from": "x", "ref": "r", "title": "t", "url": "u"}
        def look(rows):
            new = watch.changes("demo", rows)
            watch.remember("demo", rows)
            return new
        self.assertEqual(look({"a": {**row, "sig": "1"}}), [])
        self.assertEqual(look({"a": {**row, "sig": "1"}}), [])
        two = {"a": {**row, "sig": "2"}, "b": {**row, "sig": "1"}}
        self.assertEqual([x["size"] for x in watch.changes("demo", two)], ["small", "small"])
        self.assertEqual(len(look(two)), 2)  # not remembered yet, so nothing was lost
        self.assertEqual(look({}), [])
        self.assertEqual(look({"b": {**row, "sig": "1"}}), [])
        many = {str(n): {**row, "sig": "1"} for n in range(1500)}
        self.assertEqual((len(look(many)), look(many)), (1500, []))

    def test_everything_runs_without_github(self):
        config.CFG["settings"]["github_on"], keep = True, board.Github.read
        board.Github.read = lambda self: 1 / 0  # offline, or not logged in
        found = mock.patch("shutil.which", side_effect=lambda p, *a, **k: p if p == "gh" else None)
        found.start()
        self.addCleanup(found.stop)
        try:
            gh = board.Github()
            gh.round()
            self.assertIn("division", gh.error)
        finally:
            board.Github.read, config.CFG["settings"]["github_on"] = keep, False

    def test_a_broken_script_is_reported_every_time(self):
        name, mod = config.CFG["sources"], config._mod
        (ROOT / "broken.py").write_text("1 / 0")
        config.CFG["sources"], config._mod = "broken.py", None
        try:
            for _ in range(2):
                with self.assertRaises(ZeroDivisionError):
                    config.sources()
                self.assertIsNone(config.reader())
        finally:
            config.CFG["sources"], config._mod = name, mod

    def test_merged_put_back_and_news_of_an_item(self):
        gh = board.Github()
        for key, more in (("M-1", {"hold": True}), ("M-2", {"kept": True}), ("M-3", {"hold": True, "turn": "claude"})):
            with board.locked(key) as s:
                s.update({"title": key, "stage": "ready", "turn": "you", "pr": ["me/m#1"], **more})
        gh.tell([{**ROW, "kind": "review", "ref": "me/m#1"}])
        self.assertIn(board.unread(board.load(board.SD / "news.json"))[-1]["items"][0]["key"], ("M-1", "M-2", "M-3"))  # not a second item
        gh.data["merged"] = ["me/m#1"]
        gh.settle()
        self.assertEqual([board.load(board.SD / f"{k}.json")["stage"] for k in ("M-1", "M-2", "M-3")], ["done", "ready", "ready"])

    def test_a_reminded_pr_still_shows_its_approval(self):
        gh = board.Github()
        pr = {"ref": "me/p#1", "title": "P", "url": "u", "turn": "others", "action": "Waiting for review", "ci": "SUCCESS", "since": "2020-01-01T00:00:00Z", "at": "2020-01-01T00:00:00Z",
              "requested": 1, "reviews": 0, "threads": 0, "draft": False, "decision": None, "conflict": False}
        gh.data["open"] = [pr]
        see = lambda: next(i for i in board.snapshot(gh)["items"] if i["key"] == "me/p#1")
        self.assertIn("nudge", see())
        system.save(board.REMINDED, json.dumps({"me/p#1": board.now()}))
        self.assertEqual((see()["turn"], see().get("nudge")), ("others", None))
        system.save(board.REMINDED, "{}")
        page = board.Server(("127.0.0.1", 0), board.handler(0, board.Links(), gh, "v"))
        port = page.server_address[1]
        page.RequestHandlerClass = board.handler(port, board.Links(), gh, "v")
        threading.Thread(target=page.serve_forever, daemon=True).start()
        urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/act", b'{"type": "nudge", "key": "me/p#1", "how": "skipped"}', {"X-Board-Token": board.page_key(port)}), timeout=20).close()
        page.shutdown(), page.server_close()
        self.assertEqual((see()["turn"], see()["stage"], see().get("nudge")), ("others", "ready", None))  # a skipped reminder leaves the PR open
        pr.update(turn="you", action="Approved. Merge it", decision="APPROVED")
        self.assertEqual((see()["action"], see()["later"]), ("Approved. Merge it", ""))

    def test_a_skipped_review_stays_hidden(self):
        gh = board.Github()
        gh.data["asked"] = [{"ref": "you/lib#7", "title": "Review me", "url": "https://github.com/you/lib/pull/7", "since": "2026-01-01", "size": 3, "author": "ann"}]
        shown = lambda: [p["ref"] for p in board.snapshot(gh)["asked"]]
        self.assertEqual(shown(), ["you/lib#7"])
        key = board.skip(gh, "ask:you/lib#7")
        self.assertEqual(shown(), [])
        self.assertFalse(board.load(board.SD / f"{key}.json").get("inbox"))  # it costs no tokens
        path = board.SD / f"{key}.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), "updated": "2020-01-01T00:00:00+00:00"}))
        for f in (board.SD / "backup").glob("*.zip"):
            f.unlink()
        board.housekeeping()
        away = board.SD / "archive" / f"{key}.json"
        self.assertTrue(away.exists())  # it is on no list any more
        self.assertNotIn(key, [i["key"] for i in board.snapshot(gh)["items"]])
        self.assertEqual(shown(), [])  # and still hides its review
        away.replace(path)
        with board.locked(key) as c:
            del c["skipped"]  # as 1.0.0 wrote it
        self.assertEqual(shown(), [])
        with board.locked(key) as c:  # a review that was done comes back when GitHub asks again
            c.update(action="Reviewed")
        self.assertTrue(board.load(board.SD / f"{key}.json"))
        self.assertEqual(shown(), [] if board.load(board.SD / f"{key}.json").get("skipped") else ["you/lib#7"])
        flncli("board", "put", key, given='{"skipped": true}')
        self.assertEqual(shown(), [])
        (board.SD / f"{key}.json").unlink()

    def test_give_a_review_to_the_agent(self):
        gh = board.Github()
        gh.data["asked"] = [{"ref": "you/lib#8", "title": "Look", "url": "https://github.com/you/lib/pull/8", "since": "2026-01-01", "size": 3, "author": "ann"}]
        key = board.ask_agent(gh, "ask:you/lib#8", board.REVIEW)
        news = json.loads(flncli("board", "wait", key, "--seconds", "5"))
        self.assertEqual(news[0]["text"], board.REVIEW)
        (board.SD / f"{key}.json").unlink()

    def test_daily_note_with_written_lines_only(self):
        row = lambda key, **x: {"key": key, "title": "Long title", "stage": "code", "turn": "you", "later": False, **x}
        rows = [row("A-1", daily="Fix the sum", daily_group="Shop"), row("A-2"), row("A-3", daily="Call Ann"),
                row("A-4", stage="done", skipped=True, daily="Skipped work"), row("routine-1", stage="done", daily="Water the plants")]
        ends = [{"key": k, "title": "x", "day": datetime.date.today().isoformat()} for k in ("A-4", "routine-1")]
        conf = {"today": "Plan", "line": "• {title}", "group": "• {title}", "sub": "    ◦ {title}", "done": "", "waiting": "", "only_written": True}
        with mock.patch.object(stats, "summary", lambda: {"record": ends}):
            with mock.patch.dict(config.CFG, {"daily": conf}):
                self.assertEqual(board.daily(rows, board.Github()), "Plan\n• Shop\n    ◦ Fix the sum\n• Call Ann")
            with mock.patch.dict(config.CFG, {"daily": {**conf, "only_written": False}}):
                self.assertNotIn("Skipped work", board.daily(rows, board.Github()))
                self.assertNotIn("plants", board.daily(rows, board.Github()))

    def test_older_items_stay_readable(self):
        path = board.SD / "OLD-1.json"
        path.write_text(json.dumps({"key": "OLD-1", "title": "x", "due": "2030-01-01T17:00", "after": ["api#7"], "repos": [{"dir": "/x"}], "seq": 1, "inbox": [{"seq": 1, "at": "2030", "type": "note", "text": "hi"}]}))
        self.assertEqual(board.load(path)["title"], "x")
        self.assertEqual([e["text"] for e in board.wait(["OLD-1"], 3)], ["hi"])

    def test_a_skip_by_put_drops_its_news_and_hides_the_users_own_pr(self):
        gh, url = board.Github(), "https://github.com/me/shop/pull/5"
        gh.data["open"] = [{"ref": "me/shop#5", "title": "Mine", "url": url, "turn": "you", "action": "Finish this draft", "ci": None, "since": board.now(), "at": board.now(), "reviews": 0, "requested": 0, "threads": 0, "draft": True, "decision": None, "conflict": False}]
        shown = lambda: "me/shop#5" in [i["key"] for i in board.snapshot(gh)["items"]]
        self.assertTrue(shown())
        flncli("board", "put", "SK-5", given=json.dumps({"title": "Mine", "stage": "action", "turn": "you", "url": url}))
        with board.locked("news") as s:
            s["kind"] = "news"
            board.add_event(s, type="news", items=[{**ROW, "kind": "ci", "ref": "me/shop#5", "url": url, "title": "It fails"}])
        queued = lambda: [x["title"] for e in board.unread(board.load(board.SD / "news.json")) for x in e.get("items", [])]
        self.assertIn("It fails", queued())
        flncli("board", "put", "SK-5", given='{"skipped": true}')
        self.assertNotIn("It fails", queued())
        self.assertFalse(shown())
        flncli("board", "put", "SK-5", given='{"skipped": null}')
        self.assertEqual(board.load(board.SD / "SK-5.json")["stage"], "action")
        (board.SD / "SK-5.json").unlink()

    def test_an_open_chat_is_asked_to_improve_but_never_woken(self):
        gh, asked = board.Github(), []
        of = lambda: [e for e in board.unread(board.load(board.SD / "news.json")) if e["type"] == "improve"]
        board.wait([], 0.1)
        with board.locked("news") as s:
            s.update(kind="news", seen=s.get("seq", 0))
        with mock.patch.object(board.improve, "start", lambda: asked.append(1) or True):
            board.LISTEN.unlink(missing_ok=True)
            gh.improve()
            self.assertEqual((asked, of()), ([], []))  # no chat is open, so the next `flncli` asks
            board.LISTEN.write_text("x")
            gh.improve(), gh.improve()
            self.assertEqual((len(asked), len(of())), (1, 1))
            board.LISTEN.write_text("x")
            gh.improved = 0
            gh.improve()  # nobody read the first one yet
            self.assertEqual((len(asked), len(of())), (1, 1))
        news = lambda: board.wait(["news"], 0.5)
        self.assertEqual(news(), [])
        with board.locked("news") as s:
            board.add_event(s, type="scan", mode="all")
        got = news()
        self.assertEqual([e["type"] for e in got], ["improve", "scan"])
        self.assertIn("improve.md", got[0]["text"])
        board.taken(got)
        self.assertEqual(of(), [])

    def test_a_skipped_routine_comes_back_clean(self):
        row = {"title": "Write the note", "day": "2030-01-08", "at": "daily 08:00"}
        key = routine.key(row)
        with board.locked(key) as s:
            s.update(title="Write the note", stage="done", turn="done", action="Skipped", skipped=True, was={"stage": "action"})
        with mock.patch.object(routine, "due", lambda: ([row], [])), mock.patch.object(routine, "given"):
            board.Github().calendar()
        c = board.load(board.SD / f"{key}.json")
        self.assertEqual((c["stage"], c.get("skipped"), c.get("was")), ("action", None, None))
        (board.SD / f"{key}.json").unlink()

    def test_a_routine_about_an_open_item_is_a_step_of_it(self):
        row = {"title": "Send the numbers", "day": "2030-01-08", "at": "daily 08:00", "url": "https://tracker.example.com/T-77"}
        key, file = routine.key(row), board.SD / "T-77.json"
        with board.locked("T-77") as s:
            s.update(title="Monthly numbers", stage="action", turn="others", action="They check", url=row["url"])
        with mock.patch.object(routine, "due", lambda: ([row], [])), mock.patch.object(routine, "given"):
            board.Github().calendar(), board.Github().calendar()
            c = board.load(file)
            self.assertEqual([(t["id"], t["text"]) for t in c["todo"]], [(key, "Send the numbers")])
            self.assertEqual((c["turn"], c["action"]), ("others", "They check"))
            board.finish("T-77", "Done")
            board.Github().calendar()
        self.assertEqual((board.load(file)["stage"], len(board.load(file)["todo"])), ("done", 1))
        self.assertEqual(board.load(board.SD / f"{key}.json")["title"], "Send the numbers")  # over work takes in no later reminder
        file.unlink(), (board.SD / f"{key}.json").unlink()

    def test_put_names_the_item_that_is_already_there_and_done_ends_the_turn(self):
        put = lambda key, **c: flncli("board", "put", key, given=json.dumps(c))
        self.assertNotIn("already", put("T-78", title="Fix", stage="action", turn="you", url="https://tracker.example.com/T-78"))
        self.assertIn("LOOK  T-78 is already about this (open)", put("other-78", title="The same", stage="action", turn="you", url="https://tracker.example.com/T-78"))
        put("T-78", stage="done")
        self.assertEqual(board.load(board.SD / "T-78.json")["turn"], "done")
        for k in ("T-78", "other-78"):
            (board.SD / f"{k}.json").unlink()

    def test_a_routine_keeps_its_history_and_put_back_does_not(self):
        def end(key):
            with board.locked(key) as s:
                s.update(title=key, stage="action", turn="you")
            board.finish(key, "Done")
        end("weekly"), end("weekly"), end("oops")
        stats.log("reopen", key="oops")
        self.assertEqual([r["key"] for r in stats.summary()["record"] if r["key"] in ("weekly", "oops")], ["weekly", "weekly"])

    def test_a_workflow_that_was_only_tried_is_not_counted(self):
        done = lambda: sum(d.get("finished", 0) + d.get("handled", 0) for d in stats.summary()["days"].values())
        before = done()
        for key, more in (("tried-1", {"trial": True}), ("real-1", {})):
            with board.locked(key) as s:
                s.update(title=key, stage="action", turn="claude", run={"flow": "x", **more})
            with board.locked(key) as s:
                s.update(stage="done", turn="done", action="Finished")
            (board.SD / f"{key}.json").unlink()
        self.assertEqual(done(), before + 1)
        self.assertEqual([r["key"] for r in stats.summary()["record"] if r["key"] in ("tried-1", "real-1")], ["real-1"])

    def test_an_agent_that_is_only_installed_gets_nothing(self):
        with mock.patch.object(agents, "installed", return_value={"fake": True, "claude": True, "codex": False}), mock.patch.object(stats, "_lines", return_value=[]):
            told = {t[0]: t[1] for t in board.talks()}
            self.assertEqual((told["claude"], "codex" in told), ("installed, not used", False))
            self.assertIn("gets what the chat", told["fake"])
        with mock.patch.object(agents, "installed", return_value={"fake": True, "claude": True}), mock.patch.object(stats, "_lines", return_value=[{"kind": "tokens", "agent": "claude", "at": board.now()}]):
            self.assertIn("gets what the chat", {t[0]: t[1] for t in board.talks()}["claude"])

    def test_news_read_by_a_dead_chat_is_kept(self):
        gh = board.Github()
        gh.tell([{**ROW, "kind": "note", "ref": "n-1", "title": "Read, then the chat died"}])
        board.taken([{"key": "news", **e} for e in board.unread(board.load(board.SD / "news.json"))])
        gh.tell([{**ROW, "kind": "note", "ref": "n-2"}])
        self.assertIn("the chat died", flncli("board", "resume"))

    def test_pre_never_passes_what_it_did_not_read(self):
        with self.assertRaises(ValueError):
            pre.checks({"repos": [{"dir": str(ROOT / "nowhere"), "base": "main"}]}, [])

    def test_one_bad_source_does_not_stop_the_others(self):
        gh, read = board.Github(), {}
        gh.changed("good", lambda: {"a": ROW}, read)
        gh.changed("mixed", lambda: {"a": ROW, "b": {"kind": "issue"}}, read)
        gh.changed("broken", lambda: 1 / 0, read)
        gh.limited("slow", lambda: 1)
        with self.assertRaises(TimeoutError):
            gh.limited("hangs", lambda: time.sleep(3), 0.1)
        self.assertEqual((len(read["good"]), len(read["mixed"])), (1, 1))
        self.assertIn("rows left out", gh.seen["mixed"]["error"])
        self.assertIn("ZeroDivisionError", gh.seen["broken"]["error"])

    def test_first_look_then_news_then_closed(self):
        gh, read = board.Github(), {}
        a, b = {**ROW, "ref": "見積-3", "url": "https://e.com/a"}, {**ROW, "ref": "me/a#1", "url": "https://e.com/b", "title": "New one"}
        gh.changed("s1", lambda: {"a": a}, read)
        watch.remember("s1", read["s1"])
        self.assertEqual(board.load(board.SD / f"{board.key_for(a)}.json")["stage"], "candidate")
        news = gh.changed("s1", lambda: {"a": a, "b": b}, read)
        gh.tell(news)
        gh.tell([dict(x) for x in news])  # the same news again after a crash
        got = [i["ref"] for e in board.unread(board.load(board.SD / "news.json")) for i in e.get("items", [])]
        self.assertEqual(got.count("me/a#1"), 1)
        gh.tell([{**ROW, "kind": "choice", "ref": "scan.pdf", "title": "New file: scan.pdf"}])  # offered, and nobody is woken
        self.assertEqual(board.load(board.SD / "scan.pdf.json")["stage"], "candidate")
        self.assertNotIn("scan.pdf", json.dumps(board.load(board.SD / "news.json")))
        other = {**b, "ref": "me/b#1", "url": "https://e.com/c"}
        self.assertNotEqual(board.key_for(b), board.key_for(other))
        gh.changed("s1", lambda: {"a": {**a, "settled": "Answered"}}, read)
        self.assertEqual(board.load(board.SD / f"{board.key_for(a)}.json")["action"], "Answered")

    def test_three_failed_fixes_stop(self):
        pr = {"ref": "me/a#1", "ci": "FAILURE", "conflict": False}
        row = {**ROW, "kind": "ci", "ref": "me/a#1"}
        self.assertEqual([len(watch.tries([dict(row)], [pr])[0]) for _ in range(4)], [1, 1, 1, 0])
        self.assertEqual(watch.tries([], [{**pr, "ci": None}])[1], {"me/a#1"})  # just pushed, nothing known yet
        self.assertEqual(watch.tries([], [{**pr, "ci": "SUCCESS"}])[1], set())

    def test_your_own_pr(self):
        def pr(**more):
            return board.Github.pr({"title": "t", "url": "u", "isDraft": False, "mergeable": "MERGEABLE", "mergeStateStatus": "CLEAN", "reviewDecision": None, "createdAt": "2030-01-01T00:00:00Z",
                                    "updatedAt": "2030-01-05T00:00:00Z", "comments": {"nodes": []}, "reviews": {"nodes": []}, "reviewThreads": {"nodes": []}, "commits": {"nodes": []}, **more}, "me/a#1", "me")["action"]
        self.assertEqual(pr(), "Waiting for review")
        self.assertEqual(pr(reviewDecision="APPROVED"), "Approved. Merge it")
        self.assertIn("blocks", pr(reviewDecision="APPROVED", mergeStateStatus="BLOCKED"))
        self.assertIn("conflict", pr(mergeable="CONFLICTING"))

    def test_folders_and_feeds(self):
        box = Path(tempfile.mkdtemp())
        (box / "a b.txt").write_text("x")
        (box / ".hidden").write_text("x")
        self.assertEqual([r["title"] for r in ready._folder("Inbox", box, "issue")().values()], ["New file: a b.txt"])
        feed = box / "feed.xml"
        feed.write_text('<rss><channel><item><title>One</title><link>https://e.com/1</link></item><item><title>Bad</title><link>javascript:x</link></item></channel></rss><entry><title><![CDATA[Two & more]]></title><link href="https://e.com/2"/></entry>')
        self.assertEqual([r["title"] for r in ready._rss("News", feed.as_uri(), "note")().values()], ["One", "Two & more"])
        self.assertIsNone(ready._rss("News", feed.as_uri(), "note")())  # made anew each round, and still read only every 15 minutes

    def test_an_install_waits_for_the_user(self):
        gh, item = board.Github(), lambda: board.load(board.SD / "install-sentry.json")
        self.addCleanup(lambda: (board.SD / "install-sentry.json").unlink(missing_ok=True))
        with mock.patch.object(board.shutil, "which", return_value=None):
            self.assertEqual(board.propose("sentry"), "install-sentry")
            first = item()
            self.assertEqual({k: first["send"][k] for k in ("do", "to", "text")}, {"do": "Install sentry", "to": "this computer", "text": loader.install("sentry")["command"]})
            self.assertEqual((first["stage"], first["turn"], gh.allows(first)), ("action", "you", False))
            board.propose("sentry")
            self.assertEqual(item()["send"], first["send"])  # the same item, and a yes for it stays right
            gh.allowed["install-sentry"] = (board.mark(first), time.time())
            for change in ({"send": {**first["send"], "text": "rm -rf ~"}}, {"stage": "done", "turn": "done", "skipped": True}, {"send": None}):
                with board.locked("install-sentry") as s:
                    s.update(change)
                board.propose("sentry")
                now = item()
                self.assertEqual((now["send"]["text"], now["stage"], now["turn"], "skipped" in now), (first["send"]["text"], "action", "you", False))
                self.assertFalse(gh.allows(now))  # the yes was for the text before
            with mock.patch.object(loader, "install", return_value={"about": "x", "command": ""}):
                self.assertRaisesRegex(ValueError, "no command", board.propose, "sentry")
        with mock.patch.object(board.shutil, "which", return_value="/bin/sentry"):
            self.assertRaisesRegex(ValueError, "already installed", board.propose, "sentry")
        self.assertRaisesRegex(ValueError, "no command", board.propose, "../x")

    def test_days_without_the_hours_module(self):
        with mock.patch.object(routine.loader, "setting", side_effect=LookupError("no such setting")):
            self.assertEqual(routine.off(), set())
            self.assertEqual([routine.workday(datetime.date(2030, 1, d), set()) for d in (4, 5)], [True, False])

    def test_routines(self):
        day = datetime.date
        config.CFG["days_off"] = ["2030-01-31..2030-02-01"]
        for at, yes, no in (("weekdays 10:00", day(2030, 1, 7), day(2030, 1, 5)), ("last workday", day(2030, 1, 30), day(2030, 1, 31)), ("first workday", day(2030, 2, 4), day(2030, 2, 1)),
                            ("mon, thu 09:30", day(2030, 1, 10), day(2030, 1, 11)), ("day 25", day(2030, 1, 25), day(2030, 1, 24)), ("thu every 2 weeks from 2030-01-10 21:00", day(2030, 1, 24), day(2030, 1, 17))):
            test, _ = routine.parse(at)
            self.assertEqual((test(yes), test(no)), (True, False), at)
        for good in ("thurs", "Thursdays", "thur", "wednesday, sat"):
            routine.parse(good + " 09:00")
        for bad in ("sometimes", "", "day x", "mon-fri", "monthly"):
            with self.assertRaises(ValueError):
                routine.parse(bad)
        config.CFG["routines"] = [{"at": "daily 08:00", "title": "Write the note"}]
        at = datetime.datetime(2030, 1, 7, 9)
        come = lambda **k: [routine.given(r) or r["day"][-2:] for r in routine.due(at.replace(**k))[0]]
        self.assertEqual([come(hour=h) for h in (7, 9, 10)], [[], ["07"], []])
        config.CFG["routines"][0]["within"] = 2
        self.assertEqual([come(day=8, hour=h) for h in (11, 10)], [[], ["08"]])
        config.CFG["routines"] = [{"at": "last workday 14:00", "title": "Timesheet", "within": 72}, {"at": "mon-fri", "title": "Bad"}]
        self.assertEqual(come(month=2, day=2), ["30"])  # missed on the last workday, and one bad routine stops nothing
        self.assertIn("Bad", routine.due()[1][0])
        config.CFG.pop("routines"), config.CFG.pop("days_off")

    def test_text_rules_and_languages(self):
        self.assertEqual(pre.words("note", "Hi\nyes"), [])
        self.assertEqual(len(pre.words("note", "Maybe\na\nb")), 3)
        self.assertEqual(config._languages(["हिन्दी", "zh-CN", "Português (Brasil)", "Tiếng Việt", "日本語"])[0], "हिन्दी")
        with self.assertRaises(ValueError):
            config._languages(["English", "x; rm"])

    def test_every_text_has_vietnamese(self):
        self.maxDiff = None
        words = json.loads((CORE / "lang" / "vi.json").read_text(encoding="utf-8"))
        for en, vi in words.items():
            self.assertLessEqual(set(re.findall(r"\{\d\}", vi)), set(re.findall(r"\{\d\}", en)), en)
        page = re.sub(r"<(style|svg)[^>]*>.*?</\1>", "", (CORE / "board.html").read_text(encoding="utf-8"), flags=re.S)
        texts = {t.strip() for t in re.findall(r">(?!String\()([A-Z][^<>${}`\\=]{2,}?)<", page)} | set(re.findall(r'(?:placeholder|aria-label|title)="([A-Z][^"${}]+)"', page)) | set(board.MENU)
        self.assertEqual([t for t in sorted(texts) if t not in words and t not in NAMES], [])
        known = [re.compile(re.sub(r"\\\{\d\\\}", ".+", re.escape(w)), re.S) for w in words]
        for source in (page, (CORE / "stages.py").read_text(encoding="utf-8"), (CORE / "groups.py").read_text(encoding="utf-8")):
            # texts built in the script: "Open", `Back ${day}`, f"{n} work"
            source = source if source is page else re.sub(r'""".*?"""|return \(.turn others needs.*?\)\n', "", source, flags=re.S)
            said = set(re.findall(r'"([A-Z][a-z]*(?:[ ,\'.][^"${}<>=\\]*)?)"', source))
            built = r"`([A-Z][a-z]+ [^`<>=]*)`" if source is page else r'f"([^"]*[a-z]{3}[^"]*)"'
            if source is page:
                built += r"|>([A-Z](?:\$\{[^{}`]*\}|[^<>`$])*\$\{[^{}`]*\}(?:\$\{[^{}`]*\}|[^<>`$])*)<"
            plural = lambda t, end: re.sub(r'\$\{[^{}]*\?"s":""\}', end, t)
            said |= {re.sub(r"\$?\{[^{}]*\}", "7", plural(t, end)) for end in ("", "s") for m in re.finditer(built, source) for t in m.groups() if t}
            said = {t + "7" * t.endswith(" ") for t in said if not re.match(r"M[\d.]", t)}  # "Back " + day; not the path of an icon
            self.assertEqual([t for t in sorted(said) if t not in NAMES | KEYS and not any(k.fullmatch(t.strip()) for k in known)], [], source[:60])
        places = ast.parse(inspect.getsource(board.talks)).body[0].body[1:]  # without its docstring
        self.assertEqual([n.value for p in places for n in ast.walk(p) if isinstance(n, ast.Constant) and " " in str(n.value) and n.value not in words], [])
        node = {"title": "A", "url": "u", "createdAt": "2026-01-01T00:00:00Z", "updatedAt": "2026-01-01T00:00:00Z", "comments": {"nodes": []}, "reviews": {"nodes": []}, "commits": {"nodes": []}}
        for threads in (0, 1, 2):
            for decision in ("APPROVED", "CHANGES_REQUESTED", None):
                for merge in ("CONFLICTING", "MERGEABLE"):
                    for state in ("BLOCKED", "BEHIND", "CLEAN"):
                        for draft in (True, False):
                            p = board.Github.pr({**node, "reviewThreads": {"nodes": [{"isResolved": False}] * threads}, "mergeable": merge, "isDraft": draft, "reviewDecision": decision, "mergeStateStatus": state}, "a/b#1", "me")
                            for text in (p["action"], p["why"]):
                                self.assertNotEqual(board.say(text, words), text)
        self.assertEqual(board.say("Written by the user", words), "Written by the user")

    def test_slack_searches_everything(self):
        self.assertEqual(len(slack.searches(9e5)) + 2, len(slack.searches(9e5, ["S1"])))
        first = slack.searches(9e5, [], ["U9"])
        self.assertIn("-from:<@U9>", first[0]["filters"])
        self.assertFalse(any("U9" in json.dumps(x) for x in first[1:]))  # what a listed bot writes to the user is still read

    def slack_check(self, texts, picked):
        """One check with made-up results. `texts`: [(channel, thread, ts, from id, text)], `picked`: the numbers the model answers."""
        def found(c, thread, ts, who, text):
            url = f"https://team.slack.com/archives/{c}/p{ts.replace('.', '')}" + (f"?thread_ts={thread}&cid={c}" if thread != ts else "")
            return f"### Result 1 of 9\nChannel: #{c.lower()} (ID: {c})\nFrom: {who}{' [BOT]' if who == 'UB' else ''} (ID: {who})\nMessage_ts: {ts}\nPermalink: [link]({url})\nText:\n" + "\n".join("> " + x for x in text.splitlines())
        asked = []

        def model(tool, prompt, *a):
            asked.append(prompt)
            return "\n".join(json.dumps({"n": n, "who": "x", **(ask if isinstance(ask, dict) else {"ask": ask})}) for n, ask in picked.items())
        with mock.patch.object(slack, "turn", lambda *a: []), mock.patch.object(slack, "pages", lambda *a: ([(["\n".join(found(*x) for x in texts)], True)], "UME")), mock.patch.object(slack.agents, "text", model):
            return slack.check(), asked

    def test_slack_requests_carry_their_pr_and_do_not_flood(self):
        slack.FILE.unlink(missing_ok=True)
        t = int(time.time()) - 5000
        at = lambda n: f"{t + n}.000100"
        rows, asked = self.slack_check([
            ("C1", at(0), at(0), "UB", "New PR <https://git.example/team/shop/pull/12|Add a cart>"),
            ("C1", at(0), at(1), "U2", "<@UME> please review"), ("C1", at(0), at(2), "U2", "<@UME> a review today?"),
            ("C1", at(3), at(3), "U3", "<!here> review https://git.example/team/shop/-/merge_requests/7 please"),
            ("C1", at(4), at(4), "U3", "PR <https://git.example/team/shop/pull/8>"), ("C1", at(4), at(5), "U3", "who can review?")],
            {1: "asks for a review", 2: "asks for a review today", 3: "asks for a review", 5: "asks who can review"})
        self.assertEqual(len(asked), 1)  # no further call for the parents
        self.assertIn('(about: shop#12, "New PR Add a cart")', asked[0])
        ask, quiet = rows[f"slack:C1:{at(0).replace('.', '')}"], rows["slack:C1:all"]
        self.assertEqual(len(rows), 2)
        self.assertEqual((ask["kind"], ask["title"], ask["refs"][0]["url"]), ("ask", "shop#12 Add a cart · asks for a review today", "https://git.example/team/shop/pull/12"))
        self.assertEqual((quiet["kind"], [x["name"] for x in quiet["refs"]]), ("choice", ["shop#7 · asks for a review · U3", "shop#8 · asks who can review · U3"]))

        b = object.__new__(board.Github)
        give = lambda rows: b.tell([{**{k: v for k, v in x.items() if k != "sig"}, "size": "small"} for x in rows.values()])
        read = lambda k: json.loads((board.SD / f"{k}.json").read_text())
        inbox = lambda: [i["ref"] for e in board.load(board.SD / "news.json").get("inbox", []) for i in e.get("items", []) if i["ref"].startswith("slack-C1")]
        give(rows)
        self.assertEqual(inbox(), [ask["ref"]])  # the quiet line wakes nobody
        self.assertEqual((read("slack-C1-all")["stage"], len(read("slack-C1-all")["refs"])), ("candidate", 2))
        board.finish("slack-C1-all", "Done")
        board.finish(ask["ref"], "Done")
        rows, asked = self.slack_check([("C1", at(0), at(9), "U2", "<@UME> now?"), ("C1", at(4), at(10), "U3", "anyone?"), ("C1", at(11), at(11), "U4", "<!here> help")],
                                       {0: "asks again", 1: "asks again", 2: "needs help"})
        self.assertIn("shop#12", asked[0])  # the parent is remembered from the check before
        give({k: rows[k] for k in ("slack:C1:all", f"slack:C1:{at(0).replace('.', '')}")})
        self.assertEqual((read(ask["ref"])["stage"], read(ask["ref"])["title"]), ("action", "shop#12 Add a cart · asks again"))
        self.assertEqual([x["name"] for x in read("slack-C1-all")["refs"]], ["shop#8 · asks again · U3", "needs help · U4"])  # only what is new
        with board.locked(ask["ref"]) as s:
            s.update(stage="done", turn="done", skipped=True)
        give({k: {**x, "named": False, "sig": "later"} for k, x in rows.items()})
        self.assertEqual(read(ask["ref"])["stage"], "done")  # a skipped thread stays skipped until somebody names the user again

    def test_slack_only_gives_the_user_what_is_aimed_at_them(self):
        slack.FILE.unlink(missing_ok=True)
        t = int(time.time()) - 5000
        at = lambda n: f"{t + n}.000100"
        texts = [("C8", at(1), at(1), "U2", "<@UME> please look"), ("C8", at(2), at(2), "U2", "<@U7> please look"), ("C8", at(3), at(3), "U2", "<!subteam^S9> please look"),
                 ("C8", at(4), at(4), "U2", "<!subteam^S1> please look"), ("C8", at(5), at(5), "U2", "<!subteam^S1> <@U7> please look"),
                 ("C9", at(6), at(6), "U2", "<!subteam^S1> please look"), ("C9", at(7), at(7), "U2", "<@UME> please look"),
                 ("C8", at(8), at(8), "U2", "can somebody fix the cart?"), ("C9", at(9), at(9), "U2", "can somebody fix the shop?")]
        picked = {n: {"ask": f"ask {n}", **({"take": "You built the cart"} if n > 5 else {})} for n in range(9)}
        with mock.patch.dict(config.CFG, {"slack_groups": ["S1"], "slack_named_only": ["C9"]}):
            rows, _ = self.slack_check(texts, picked)
            self.assertEqual({x["title"]: x.get("team", False) for x in rows.values() if x["kind"] == "ask"}, {"ask 0": False, "ask 3": True, "ask 4": True, "ask 5": False})
            self.assertEqual([x["name"] for x in rows["slack:C8:all"]["refs"]], ["ask 1 · U2", "ask 2 · U2"])
            self.assertNotIn("slack:C9:all", rows)  # that channel is silent, and the model never sees its other messages
            free = [x for x in rows.values() if x.get("pick")]
            self.assertEqual([(x["kind"], x["title"], x["why"]) for x in free], [("choice", "ask 6", "You built the cart")])
            b = object.__new__(board.Github)
            give = lambda rows: b.tell([{**{k: v for k, v in x.items() if k != "sig"}, "size": "small"} for x in rows.values()])
            read = lambda x: json.loads((board.SD / f"{x['ref']}.json").read_text())
            give(rows)
            self.assertEqual((read(free[0])["stage"], read(free[0])["why"]), ("candidate", "You built the cart"))
            self.assertEqual(read(next(x for x in rows.values() if x.get("team")))["stage"], "candidate")  # a whole group was asked, so the user chooses
            self.assertEqual(read(rows["slack:C8:all"])["stage"], "candidate")  # so it is not in "your turn"
            rows, _ = self.slack_check([("C8", at(8), at(10), "U5", "I take it")], {0: {"taken": True}})
            gone = [x for x in rows.values() if x.get("settled")]
            self.assertEqual([x["settled"] for x in gone if x.get("pick")], ["Somebody else took it"])

    def test_a_group_of_others_never_counts_in_a_mention_only_channel(self):
        """Neither a new call, one in a thread the user wrote in, nor a row that was kept from before the channel was listed."""
        slack.FILE.unlink(missing_ok=True)
        t = int(time.time()) - 5000
        at = lambda n: f"{t + n}.000100"
        texts = [("C9", at(1), at(1), "U2", "<!subteam^S9> please review"), ("C9", at(2), at(2), "UME", "I wrote here"), ("C9", at(2), at(3), "U2", "<!subteam^S9> please review")]
        picked = {n: "asks a group for a review" for n in range(3)}
        ask = {"kind": "ask", "from": "Slack", "title": "asks a group", "url": "https://team.slack.com/archives/C9/p1", "sig": "new", "since": time.time()}
        with mock.patch.dict(config.CFG, {"slack_groups": ["S1"], "slack_named_only": []}):
            self.assertTrue(self.slack_check(texts, picked)[0])  # the same messages do count in another channel
        for extra in ({}, {"named": False, "thread": f"C9:{at(1)}"}):  # rows of an earlier version have no `named`
            system.save(slack.FILE, json.dumps({"at": t, "rows": {"slack:C9:1": {**ask, "ref": "slack-C9-1", **extra}, "slack:C9:2": {**ask, "ref": "slack-C9-2", "named": True}, "slack:C8:1": {**ask, "ref": "slack-C8-1"}}}))
            with mock.patch.dict(config.CFG, {"slack_groups": ["S1"], "slack_named_only": ["C9"]}):
                self.assertEqual(sorted(self.slack_check(texts, picked)[0]), ["slack:C8:1", "slack:C9:2"])

    def test_a_skipped_channel_line_stays_away(self):
        b = object.__new__(board.Github)
        row = {"kind": "choice", "ref": "slack-C5-all", "from": "Slack", "url": "https://team.slack.com/archives/C5/p1", "title": "Requests in #c5 not aimed at you", "again": True, "size": "small",
               "refs": [{"name": "help", "url": "https://team.slack.com/archives/C5/p1", "thread": "C5:1", "ts": "1.0"}]}
        b.tell([row])
        with board.locked("slack-C5-all") as s:
            s.update(stage="done", turn="done", skipped=True)
        b.tell([{**row, "refs": [{"name": "more help", "url": "https://team.slack.com/archives/C5/p2", "thread": "C5:2", "ts": "2.0"}]}])
        self.assertEqual(board.load(board.SD / "slack-C5-all.json")["stage"], "done")

    def test_the_pr_comes_from_the_first_message_of_the_thread(self):
        event = lambda text: [{"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "a", "name": slack.THREAD, "input": {"channel_id": "C1", "message_ts": "1.000100"}}]}},
                              {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "a", "content": text}]}}]
        text = "=== THREAD PARENT MESSAGE ===\nFrom: hub [BOT] (ID: UB)\nMessage TS: 1.000100\n> Pull request opened by ann\n> <https://github.com/team/shop/pull/12|#12 Add a cart>\n\n=== THREAD REPLIES ===\nFrom: U2\nplease"
        got = slack.parents(event(json.dumps({"messages": text})), {"C1:1.000100"})
        self.assertIn("https://github.com/team/shop/pull/12", json.dumps(got))
        self.assertIn("Add a cart", json.dumps(got))

    def test_an_approved_or_merged_request_is_over(self):
        pr = [{"name": "shop#1", "url": "https://github.com/team/shop/pull/1"}]
        known = lambda **d: {pr[0]["url"]: d}
        self.assertEqual(slack.settled(pr, "1800000000.0", True, known(over="Already merged")), "Already merged")
        self.assertEqual(slack.settled(pr, "1800000000.0", False, known(approved="2020-01-01T00:00:00Z")), "Already approved")
        self.assertEqual(slack.settled(pr, "1800000000.0", True, known(approved="2020-01-01T00:00:00Z")), "")  # named after that approval, so somebody still wants the user

    def test_one_piece_of_work_is_one_item(self):
        b = object.__new__(board.Github)
        (board.SD / "SHOP-77.json").write_text(json.dumps({"key": "SHOP-77", "title": "Cart", "stage": "code", "turn": "claude", "since": board.now(), "pr": "team/shop#77", "url": "https://tickets.example/SHOP-77"}))
        ask = {"kind": "ask", "ref": "slack-C7-77", "from": "Slack", "by": "Ann · #c1", "url": "https://team.slack.com/archives/C7/p77", "title": "asks for news", "refs": [{"name": "shop#77", "url": "https://github.com/team/shop/pull/77"}], "size": "small"}
        b.tell([ask])
        self.assertFalse((board.SD / "slack-C7-77.json").exists())
        item = board.load(board.SD / "SHOP-77.json")
        self.assertEqual([x["title"] for x in item["signals"]], ["asks for news"])
        self.assertIn("signal", [x["kind"] for x in history.read(item)])
        both = [{"key": k, "title": k, "stage": "action", "since": "1", "refs": [{"url": "https://github.com/team/shop/pull/5"}]} for k in ("A-1", "B-2")]
        self.assertEqual(same.pairs(both), [])  # a PR that both only mention does not make them one
        a, c = {"key": "A-1", "stage": "code", "repos": [{}], "pr": "team/shop#5", "since": "2", "did": ["x"]}, {"key": "slack-C1-5", "title": "asks", "from": "Slack", "stage": "action", "since": "1", "note": "kept", "refs": [{"url": "https://github.com/team/shop/pull/5"}]}
        self.assertEqual(same.pairs([c, a]), [(a, c)])
        same.fold(a, c, "now")
        self.assertEqual((a["note"], a["did"], a["signals"][0]["title"]), ("kept", ["x"], "asks"))

    def test_folding_loses_nothing(self):
        a = {"key": "A-1", "url": "https://tracker.example.com/A-1", "explain": [{"id": "e1", "text": "one"}], "review": [{"id": "r1", "title": "x"}, {"id": "r2", "title": "y"}], "todo": [{"id": "t", "text": "a"}]}
        d = {"key": "b", "url": a["url"], "explain": [{"id": "e1", "text": "two"}], "review": [{"id": "r1", "title": "x"}, {"id": "r2", "title": "z"}], "todo": [{"id": "t", "text": "b"}]}
        same.fold(a, d, "now")
        self.assertEqual([(x["id"], x["text"]) for x in a["explain"]], [("e1", "one"), ("e2", "two")])
        self.assertEqual([(x["id"], x["title"]) for x in a["review"]], [("r1", "x"), ("r2", "y"), ("r3", "z")])
        self.assertEqual([x["text"] for x in a["todo"]], ["a", "b"])
        both = [{"key": k, "stage": "action", "turn": "you", "since": "1", "url": a["url"], "question": k} for k in ("A-1", "b")]
        self.assertEqual(same.pairs(both), [])  # there is room for one question only
        self.assertEqual(len(same.pairs([both[0], {**both[1], "question": ""}])), 1)

    def test_a_link_to_a_page_for_many_tasks_does_not_join_them(self):
        two = lambda url, *titles: same.pairs([{"key": k, "stage": "action", "turn": "you", "since": "1", "url": url, "title": t} for k, t in zip("ab", titles)])
        self.assertEqual(two("https://docs.example.com/plan", "Week 1", "Week 2"), [])
        self.assertEqual(len(two("https://docs.example.com/plan", "Week 1", "week  1")), 1)
        self.assertEqual(len(two("https://github.com/team/shop/pull/5", "Review it", "Fix it")), 1)
        self.assertEqual(len(two("https://team.slack.com/archives/C1/p1700000000000100", "Asks", "Asks again")), 1)

    def test_a_later_call_to_the_group_never_hides_a_named_request(self):
        slack.FILE.unlink(missing_ok=True)
        t = int(time.time()) - 5000
        at = lambda n: f"{t + n}.000100"
        with mock.patch.dict(config.CFG, {"slack_groups": ["S1"]}):
            rows, _ = self.slack_check([("C21", at(0), at(0), "U2", "<@UME> please decide the colour"), ("C21", at(0), at(1), "U2", "<!subteam^S1> anyone free?")], {0: "wants a decision", 1: "asks the group"})
            row = rows[f"slack:C21:{at(0).replace('.', '')}"]
            self.assertEqual((row["title"], row["named"], row["team"]), ("wants a decision", True, False))
            b, read = object.__new__(board.Github), lambda: board.load(board.SD / f"{row['ref']}.json")
            give = lambda x: b.tell([{**{k: v for k, v in x.items() if k != "sig"}, "size": "small"}])
            give(row)
            before = read()
            rows, _ = self.slack_check([("C21", at(0), at(9), "U3", "<!subteam^S1> still open?")], {0: "asks the group again"})
            give(rows[f"slack:C21:{at(0).replace('.', '')}"])
        self.assertEqual([read().get(k) for k in ("title", "url", "action", "turn", "low")], [before.get(k) for k in ("title", "url", "action", "turn", "low")])
        self.assertIn("asks the group again", json.dumps(read()["signals"]))

    def test_nothing_talks_to_an_unlisted_place(self):
        """A new network call in the core must also be written in board.talks()."""
        found = {f.name for f in CORE.glob("*.py") if any(w in f.read_text(encoding="utf-8") for w in ("urlopen", "http.client", "import requests", "socket.", "smtplib"))}
        self.assertEqual(found, {"board.py", "ready.py", "services.py", "guard.py"})  # guard.py asks only the page
        self.assertNotIn("http", (CORE / "menubar.swift").read_text(encoding="utf-8").replace("http://127.0.0.1", ""))

    def test_links_from_messages_are_checked(self):
        ok = "https://team.slack.com/archives/C1/p123"
        self.assertEqual(list(watch.slack_rows([(ok, "a"), ("https://evil.example/archives/C1/p1", "b"), (ok + '"><b', "c")])), ["slack:C1:123"])

    def test_commands_fit_each_agent(self):
        line = agents.command("claude", "chat", "GO", "ROLE", "small", ["--resume", "7"])
        self.assertEqual((line[2], line[line.index("--append-system-prompt") + 1], line[-1]), ("haiku", "ROLE", "GO"))
        if not system.WINDOWS:
            self.assertEqual(agents.command("agy", "job", "GO", "ROLE")[-1], "ROLE\n\n---\n\nGO")
            self.assertNotIn("--model", agents.command("codex", "job", "GO"))
        self.assertIn("study.md", agents.ask("fake", "study", "words"))
        self.assertEqual(flncli("run", "small", "x").strip(), "did it")

    def test_tokens_are_counted(self):
        stats.usage("cursor", "m", {"usage": {"inputTokens": 5, "outputTokens": 2}}, "test")
        self.assertIn(("m", 5, 2), [(t["model"], t["input"], t["output"]) for t in stats.summary()["tokens"]])


if __name__ == "__main__":
    unittest.main()
