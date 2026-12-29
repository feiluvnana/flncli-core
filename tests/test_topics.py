"""Questions about the projects of the user: which place is chosen, when one is asked for, and that an answer is proven by the repository."""
import datetime
import json
import os
import random
import shutil
import subprocess
import tempfile
import time
import types
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import home  # noqa: F401  a made-up setup, before the program is imported
import board
import challenge
import config
import loader
import stages
import stats
import system
import topics

TEXT = "def total(items):\n    return sum(items)  # nothing gives 0\n" + "# more\n" * 300


def git(folder, *args):
    subprocess.run(["git", "-C", str(folder), "-c", "user.name=me", "-c", "user.email=me@example.com", "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)


def repo(folder, files, remote=""):
    folder.mkdir(parents=True)
    git(folder, "init", "-q", "-b", "main")
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text)
    git(folder, "add", "-A")
    git(folder, "commit", "-q", "-m", "first")
    if remote:
        git(folder, "remote", "add", "origin", remote)
    return folder


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.work, self.hours = Path(tmp.name).resolve() / "work", True
        self.shop = repo(self.work / "shop", {"cart.py": TEXT, "docs/rules.md": TEXT, "tests/test_cart.py": TEXT, "small.py": "x = 1\n", "package-lock.json": TEXT, "CHANGELOG.md": TEXT, ".hidden/a.py": TEXT}, "git@example.com:me/shop.git")
        self.api = repo(self.work / "server", {"api.py": TEXT}, "https://example.com/me/api")
        for p in (mock.patch.object(config, "WORK", self.work), mock.patch.object(loader, "working", lambda *a: self.hours)):
            p.start()
            self.addCleanup(p.stop)
        board.SD.mkdir(parents=True, exist_ok=True)
        self.wipe()
        self.addCleanup(self.wipe)

    def wipe(self):
        for f in [*board.SD.glob("*.json"), *(board.SD / "archive").glob("*.json"), *(board.SD / "backup").glob("*.zip"), board.LISTEN, board.WAITED]:
            f.unlink(missing_ok=True)


class Place(Base):
    def test_a_repository_counts_once_for_each_piece_of_work(self):
        git(self.shop, "worktree", "add", "-q", str(self.work / "trees" / "T-1" / "shop"))
        items = [{"repos": [{"dir": str(self.work / "trees" / "T-1" / "shop")}], "pr": "me/shop#1"}, {"repos": [{"dir": "/gone/T-2/shop"}]}, {"pr": ["me/api#4"]}, {"pr": ["other/thing#1"]}, {}]
        self.assertEqual(topics.repos(items, ["me/api#5", "me/api#6"]), {self.shop: ("me/shop", 2), self.api: ("me/api", 3)})

    def test_without_any_work_every_repository_of_the_work_folder_counts(self):
        self.assertEqual(topics.repos([]), {self.shop: ("me/shop", 1), self.api: ("me/api", 1)})
        with mock.patch.object(config, "WORK", self.work / "nothing"):
            self.assertIsNone(topics.pick([], [], lambda k: False))

    def test_only_a_file_with_something_in_it(self):
        self.assertEqual(set(topics.places(self.shop)), {"cart.py", "docs/rules.md"})

    def test_a_link_to_another_place_is_not_followed(self):
        (self.work / "secret.py").write_text(TEXT)
        (self.shop / "link.py").symlink_to(self.work / "secret.py")
        git(self.shop, "add", "-A")
        git(self.shop, "commit", "-q", "-m", "link")
        self.assertNotIn("link.py", set(topics.places(self.shop)))

    def test_what_changes_often_comes_more_often(self):
        for n in range(9):
            (self.shop / "busy.py").write_text(TEXT + f"# {n}\n")
            git(self.shop, "add", "-A")
            git(self.shop, "commit", "-q", "-m", "again")
        first = [next(topics.places(self.shop, random.Random(n))) for n in range(60)]
        self.assertGreater(first.count("busy.py"), 4 * first.count("cart.py"))
        self.assertGreater(first.count("docs/rules.md"), 5)

    def test_the_same_place_never_comes_twice(self):
        used = set()
        while at := topics.pick([], [], used.__contains__):
            self.assertRegex(at["key"], r"^project-[0-9a-f]{10}$")
            used.add(at["key"])
        self.assertEqual(len(used), 3)

    def test_a_chance_as_large_as_the_work_there(self):
        items = [{"pr": "me/api#1"}] * 9 + [{"pr": "me/shop#1"}]
        got = [topics.pick(items, [], lambda k: False, random.Random(n))["name"] for n in range(60)]
        self.assertGreater(got.count("me/api"), 40)
        self.assertIn("me/shop", got)


GH = types.SimpleNamespace(data={})
Q = {"id": "q1", "question": "A cart is empty. What does it cost?", "choices": ["`0`", "`None`"], "right": "`0`", "why": "It is the sum", "remember": "Nothing costs 0", "proof": [{"path": "cart.py", "line": 2, "text": "return sum(items)"}]}


class Limits(Base):
    def sets(self):
        return board.project_sets()

    def put(self, c, **more):
        path = board.SD / f"{c['key']}.json"
        path.write_text(json.dumps({**board.load(path), **more}))

    def test_one_a_workday(self):
        self.assertTrue(board.new_topic(GH))
        c = self.sets()[0]
        self.assertEqual((c["kind"], c["stage"], c["turn"], set(c["project"])), ("quiz", "done", "done", {"name", "dir", "place", "before"}))
        self.put(c, challenge={"items": [{**Q, "verdict": "pass"}]})
        board.new_topic(GH)
        self.assertEqual(len(self.sets()), 1)  # one today is enough, also when it is answered
        self.put(c, since="2030-01-01T10:00:00+09:00")
        board.new_topic(GH)
        self.assertEqual(len(self.sets()), 2)

    def test_none_while_one_is_not_written_or_two_are_open(self):
        board.new_topic(GH)
        self.put(self.sets()[0], since="2030-01-01T10:00:00+09:00")
        board.new_topic(GH)
        self.assertEqual(len(self.sets()), 1)
        self.put(self.sets()[0], challenge={"items": [Q]})
        board.new_topic(GH)
        self.assertEqual(len(self.sets()), 2)
        for c in self.sets():
            self.put(c, since="2030-01-01T10:00:00+09:00", challenge={"items": [Q]})
        (board.SD / "archive").mkdir(exist_ok=True)
        c = self.sets()[0]
        (board.SD / f"{c['key']}.json").rename(board.SD / "archive" / f"{c['key']}.json")  # still open there
        board.new_topic(GH)
        self.assertEqual(len(self.sets()), 2)
        board.new_topic(GH, asked=True)  # the button asks all the same
        self.assertEqual(len(self.sets()), 3)
        self.assertEqual(len({c["project"]["place"] for c in self.sets()}), 3)
        new = next(c for c in self.sets() if c.get("asked"))
        self.put(new, challenge={"items": [Q]})
        self.assertFalse(board.new_topic(GH, asked=True))  # every place was asked about

    def test_only_with_a_chat_in_work_hours_and_when_it_is_on(self):
        gh = types.SimpleNamespace(data={}, no_topic=None)
        look = lambda: (board.Github.quiz(gh), len(self.sets()))[1]
        self.assertEqual(look(), 0)  # no chat
        board.LISTEN.write_text("x")
        self.hours = False
        self.assertEqual(look(), 0)
        self.hours = True
        with mock.patch.dict(config.CFG, {"modules": {"challenge": {"projects": False}}}):
            self.assertEqual(look(), 0)
        with mock.patch.dict(config.CFG, {"modules": {"challenge": {"on": False}}}):
            self.assertEqual(look(), 0)
        with mock.patch.object(config, "WORK", self.work / "nothing"):
            self.assertEqual(look(), 0)
        self.assertEqual(look(), 0)  # there was nothing today, so it does not look every minute
        gh.no_topic = None
        self.assertEqual(look(), 1)

    def test_it_is_no_work_and_on_no_list(self):
        with mock.patch.object(stats, "log") as log:
            board.new_topic(GH)
        log.assert_not_called()  # else it would be work done in the daily note
        gh = board.Github()
        snap = board.snapshot(gh)
        self.assertEqual((snap["items"], snap["quizzes"], snap["more_questions"]), ([], [], "writing"))
        c = self.sets()[0]
        self.put(c, challenge={"items": [Q]})
        snap = board.snapshot(gh)
        self.assertEqual((snap["items"], [x["key"] for x in snap["quizzes"]], snap["quizzes"][0]["tally"]["open"], snap["more_questions"]), ([], [c["key"]], 1, "on"))
        self.assertNotIn("challenge", snap["quizzes"][0])
        with mock.patch.dict(config.CFG, {"modules": {"challenge": {"projects": False}}}):
            snap = board.snapshot(gh)
            self.assertEqual((len(snap["quizzes"]), snap["more_questions"]), (1, ""))  # what is there stays

    def test_a_request_that_nobody_answered_can_be_repeated(self):
        board.new_topic(GH)
        c = self.sets()[0]
        self.put(c, quiz_told=board.now())
        board.new_topic(GH, asked=True)
        c = self.sets()[0]
        self.assertEqual((len(self.sets()), c["asked"], "quiz_told" in c), (1, True, False))


class Told(Base):
    def heard(self):
        got = [e for e in board.wait([], 1) if e["type"] == "quiz_wanted"]
        board.taken(got)
        return got

    def test_the_event_says_where_to_read(self):
        board.new_topic(GH)
        self.hours = False
        self.assertEqual(self.heard(), [])  # nobody is woken in the evening
        self.hours = True
        e = self.heard()[0]
        p = board.project_sets()[0]["project"]
        self.assertIn(f"Repository: {p['dir']}. Start at: {p['place']}", e["text"])
        self.assertNotIn("asked", e)
        self.assertEqual(self.heard(), [])

    def test_the_button_wakes_the_chat_at_once_and_at_any_hour(self):
        self.hours = False
        board.new_topic(GH, asked=True)
        at = time.time()
        got = board.wait([], 30)
        self.assertLess(time.time() - at, 15)
        self.assertEqual([(e["type"], e["asked"]) for e in got], [("quiz_wanted", True)])

    def test_earlier_topics_of_that_repository_are_named(self):
        for n, title in enumerate(("Prices", "Refunds")):
            (board.SD / f"project-{n}.json").write_text(json.dumps({"key": f"project-{n}", "title": title, "kind": "quiz", "stage": "done", "turn": "done", "since": "2030-01-01", "updated": board.now(),
                                                                    "project": {"name": ("me/shop", "me/api")[n], "dir": "/x", "place": "y"}, "challenge": {"items": [{**Q, "verdict": "pass"}]}}))
        with mock.patch.object(topics, "repos", lambda *a: {self.shop: ("me/shop", 1)}):
            board.new_topic(GH)
        text = self.heard()[0]["text"]
        self.assertIn("choose something else: Prices", text)
        self.assertNotIn("Refunds", text)


class Written(Base):
    def setUp(self):
        super().setUp()
        with mock.patch.object(topics, "repos", lambda *a: {self.shop: ("me/shop", 1)}):
            board.new_topic(GH)
        self.key = board.project_sets()[0]["key"]

    def put(self, patch):
        with mock.patch("sys.argv", ["board.py", "put", self.key]), mock.patch.object(board, "given", lambda: json.dumps(patch)), mock.patch("builtins.print"):
            board.main()
        return board.load(board.SD / f"{self.key}.json")

    def test_a_proven_set_is_taken(self):
        c = self.put({"title": "What an empty cart costs", "stage": "quiz", "challenge": {"items": [{**Q, "code": {"path": "cart.py", "line": 1, "text": "def total(items):\n    ...\n    return sum(items)  # nothing gives 0"}}]}})
        self.assertEqual((c["title"], c["stage"], c["turn"]), ("What an empty cart costs", "done", "done"))  # it never becomes the user's turn
        challenge.view(c)
        self.assertFalse({"right", "why", "proof"} & set(c["challenge"]["items"][0]))  # the place would give it away
        with mock.patch.object(stats, "log") as log, board.locked(self.key, "you", "answer") as s:
            self.assertTrue(challenge.answer(s, "q1", "`0`", board.now()))
        log.assert_any_call("mark", mark="pass", key=self.key)
        self.assertEqual(stages.tally(board.load(board.SD / f"{self.key}.json"))["right"], 1)

    def test_an_answer_that_the_repository_does_not_prove_is_refused(self):
        there = {"path": "cart.py", "line": 2, "text": "return sum(items)"}
        for bad in ({"proof": None}, {"proof": []}, {"proof": ["cart.py:2"]}, {"proof": [{**there, "text": "return 0"}]}, {"proof": [{**there, "line": 200}]}, {"proof": [{**there, "path": "none.py"}]},
                    {"proof": [there, {**there, "path": "../server/api.py"}]}, {"code": {"path": "cart.py", "line": 1, "text": "def total(items, tax):"}}, {"code": {"path": "none.py", "line": 1, "text": "x"}}):
            with self.assertRaises(SystemExit, msg=bad) as e:
                self.put({"challenge": {"items": [{**Q, **bad}]}})
            self.assertIn("q1", str(e.exception))
        self.assertNotIn("challenge", board.load(board.SD / f"{self.key}.json"))

    def test_nothing_to_learn_ends_it(self):
        self.put({"no_questions": True})
        self.assertFalse(challenge.unwritten(board.project_sets()[0]))

    def test_a_week_later_it_is_in_the_archive_and_can_still_be_taken(self):
        self.put({"challenge": {"items": [Q]}})
        path = board.SD / f"{self.key}.json"
        old = (datetime.datetime.now().astimezone() - datetime.timedelta(days=9)).isoformat()
        path.write_text(json.dumps({**json.loads(path.read_text()), "updated": old}))
        board.housekeeping()
        self.assertFalse(path.exists())
        snap = board.snapshot(board.Github())
        self.assertEqual(snap["quizzes"][0]["project"]["name"], "me/shop")


class OverHttp(unittest.TestCase):
    """The button and the click on a choice, through the real server."""
    @classmethod
    def setUpClass(cls):
        cls.shop = repo(config.WORK / "shop", {"cart.py": TEXT})
        port = board.start(int(os.environ.get("FLNCLI_TEST_PORT", 8890)) + 10)
        cls.url, cls.key = f"http://127.0.0.1:{port}", board.page_key(port)

    @classmethod
    def tearDownClass(cls):
        subprocess.run([*system.PYTHON, str(home.CORE / "flncli.py"), "board", "stop"], capture_output=True, timeout=60)
        shutil.rmtree(cls.shop, ignore_errors=True)
        for f in board.SD.glob("project-*.json"):
            f.unlink()

    def ask(self, path, **b):
        r = urllib.request.Request(self.url + path, json.dumps(b).encode() if b else None, {"X-Board-Token": self.key, "Origin": self.url})
        try:
            with urllib.request.urlopen(r, timeout=20) as a:
                return a.status, json.loads(a.read())
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read())

    def test_from_the_button_to_the_answer(self):
        self.assertEqual(self.ask("/act", type="more_questions")[0], 200)
        self.assertEqual(self.ask("/act", type="more_questions")[0], 200)  # a second click makes no second set
        c, = board.project_sets()
        self.assertEqual((c["asked"], c["project"]["place"]), (True, "cart.py"))
        with board.locked(c["key"], "agent") as s:
            s["challenge"] = {"items": [Q]}
        q = self.ask(f"/quiz?{c['key']}")[1]["challenge"]["items"][0]
        self.assertFalse({"right", "proof"} & set(q))
        self.assertEqual(self.ask("/act", type="answer", key=c["key"], id="q1", pick="`0`")[0], 200)
        q = self.ask(f"/quiz?{c['key']}")[1]["challenge"]["items"][0]
        self.assertEqual((q["verdict"], q["proof"][0]["path"]), ("pass", "cart.py"))
        code, said = self.ask("/act", type="more_questions")
        self.assertEqual(code, 400)
        self.assertIn("no repository", said["error"])


if __name__ == "__main__":
    unittest.main()
