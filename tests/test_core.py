"""Runs on Windows, macOS and Linux with the standard library only. No agent and no GitHub login needed."""
import datetime
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

CORE = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
ROOT = Path(tempfile.mkdtemp()).resolve()
(ROOT / "src.py").write_text('''
def tickets():
    """My tickets."""
    return {"issue:T-1": {"kind": "issue", "from": "Tracker", "ref": "T-1", "title": "First", "url": "https://example.com/1", "sig": "a"}}
def read(url):
    return "text of " + url
SOURCES = {"tickets": tickets}
''')
(ROOT / "flncli.json").write_text(json.dumps({
    "state_dir": "state", "sources": "src.py", "flows": {"study": {"name": "Study", "file": "study.md"}},
    "agents": {"fake": {"chat": [sys.executable, "{session}", "{prompt}"], "new": [], "resume": ["--again"], "job": [sys.executable, "-c", "print('did it')"],
                        "text": [sys.executable, "-c", "import sys;print(sys.argv[1].upper())", "{prompt}"], "models": {}}},
    "work_dir": "work", "settings": {"agent": "fake", "github_on": False}}))
(ROOT / "work").mkdir()
(ROOT / "study.md").write_text("# Study\n\nLearn one thing a day.\n")
os.environ["FLNCLI_HOME"] = str(ROOT)
sys.path.insert(0, str(CORE))
import agents  # noqa: E402
import board  # noqa: E402
import config  # noqa: E402
import practice  # noqa: E402
import stats  # noqa: E402
import system  # noqa: E402
import watch  # noqa: E402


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
        cls.url = f"http://127.0.0.1:{board.start(8790)}"
        cls.token = urllib.request.urlopen(cls.url).read().decode().split('TOKEN="')[1].split('"')[0]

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

    def test_strangers_are_refused(self):
        for more in ({"token": "wrong"}, {"host": "evil.example"}):
            with self.assertRaises(urllib.error.HTTPError) as e:
                self.call("/data", **more)
            self.assertEqual(e.exception.code, 403)

    def test_question_goes_round(self):
        flncli("board", "put", "T-9", given=json.dumps({"title": "Tâche 日本語", "stage": "quiz", "turn": "you", "challenge": {
            "current": "q1", "items": [{"id": "q1", "question": "Why?", "points": ["SECRET"]}]}}))
        self.assertNotIn("SECRET", json.dumps(self.call("/data")))
        self.call("/act", {"type": "answer", "key": "T-9", "id": "q1", "text": "Because é"})
        news = json.loads(flncli("board", "wait", "T-9", "--seconds", "20"))
        self.assertEqual((news[0]["type"], news[0]["text"]), ("answer", "Because é"))
        self.assertEqual(json.loads(flncli("board", "wait", "T-9", "--seconds", "1")), [])
        flncli("board", "judge", "T-9", "q1", "wrong", given="Look again")
        self.assertEqual([w["question"] for w in practice.weak()], ["Why?"])
        self.assertEqual(self.call("/stats")["days"][datetime.date.today().isoformat()]["answered"], 1)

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
        flncli("board", "put", "T-8", given=json.dumps({"title": "x", "stage": "code", "turn": "you", "repos": [{"name": "r", "dir": str(ROOT / "repo"), "base": "main"}]}))
        text = self.call("/diff?key=T-8&repo=0")["text"]
        for part in ("-one", "+two", "+new"):
            self.assertIn(part, text)

    def test_draft_without_code(self):
        flncli("board", "put", "T-5", given=json.dumps({"title": "Essay", "stage": "code", "turn": "you", "draft": "Dear all"}))
        self.call("/act", {"type": "code_review", "key": "T-5", "ok": True, "note": "Shorter"})
        news = json.loads(flncli("board", "wait", "T-5", "--seconds", "20"))
        self.assertEqual((news[0]["ok"], news[0]["note"]), (False, "Shorter"))

    def test_about_tells_what_is_there(self):
        a = self.call("/about")
        self.assertEqual({f["id"]: f["about"] for f in a["flows"]}["study"], "Learn one thing a day.")
        self.assertTrue(all(f["about"] for f in a["flows"]))
        self.assertEqual(a["sources"], [{"name": "tickets", "about": "My tickets."}])
        self.assertIn("flncli setup", a["help"])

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
        self.assertIn({"key": "T-6", "title": "Reply", "sub": "Chat", "urgent": False}, you)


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
        out = self.run_it(bad, "check", code=1)
        self.assertIn("FIX  work_dir", out)
        self.assertIn("FIX  Flow x", out)


class Parts(unittest.TestCase):
    def test_only_changes_are_news(self):
        row = {"kind": "ask", "from": "x", "ref": "r", "title": "t", "url": "u"}
        self.assertEqual(watch.changes("demo", {"a": {**row, "sig": "1"}}), [])
        self.assertEqual(watch.changes("demo", {"a": {**row, "sig": "1"}}), [])
        got = watch.changes("demo", {"a": {**row, "sig": "2"}, "b": {**row, "sig": "1"}})
        self.assertEqual([x["size"] for x in got], ["small", "small"])
        self.assertEqual(watch.changes("demo", {}), [])
        self.assertEqual(watch.changes("demo", {"b": {**row, "sig": "1"}}), [])

    def test_links_from_messages_are_checked(self):
        ok = "https://team.slack.com/archives/C1/p123"
        self.assertEqual(list(watch.slack_rows([(ok, "a"), ("https://evil.example/archives/C1/p1", "b"), (ok + '"><b', "c")])), ["slack:C1:123"])

    def test_questions_come_back_later_each_time(self):
        q, day = {"question": "Q", "area": "A"}, datetime.date(2030, 1, 1)
        practice.record("practice", q, "wrong", day)
        due = []
        for n in range(1, 4):
            practice.record("practice", q, "pass", day + datetime.timedelta(days=n))
            due.append(next(c["due"] for c in practice.load().values() if c["question"] == "Q"))
        self.assertEqual(due, ["2030-01-05", "2030-01-10", "2030-01-20"])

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
