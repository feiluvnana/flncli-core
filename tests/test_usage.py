"""The usage record: what gets in, what never does, how it stays small, and the facts counted from it."""
import datetime
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from home import CORE  # noqa: E402
import board  # noqa: E402
import config  # noqa: E402
import improve  # noqa: E402
import insights  # noqa: E402
import stats  # noqa: E402
import system  # noqa: E402
from test_page_modules import ALL, run  # noqa: E402

SECRET = "hunter2 my private words"
NOW = datetime.datetime.now().astimezone().replace(hour=12, minute=0, second=0, microsecond=0)


def row(what, days=0, seconds=0, **more):
    return {"at": (NOW - datetime.timedelta(days=days, seconds=-seconds)).isoformat(timespec="seconds"), "what": what, **more}


def write(rows):
    stats.USED.parent.mkdir(parents=True, exist_ok=True)
    stats.USED.write_text("".join(json.dumps(x) + "\n" for x in rows))


def did(on, how, n, **more):
    return [row("did", seconds=i, on=on, how=how, key=f"K-{how.replace(' ', '')}{i}", **more) for i in range(n)]


class Case(unittest.TestCase):
    def setUp(self):
        self.addCleanup(stats.clear_used)
        stats.clear_used()
        stats._was.clear()
        stats._short.clear()

    def rows(self):
        return list(stats._lines(stats.USED))

    def facts(self, rows):
        write(rows)
        return {x["id"]: x for x in insights.insights()}


class Record(Case):
    def test_only_known_names_short_choices_and_numbers_get_in(self):
        find = lambda key: {"key": "T-1", "title": SECRET, "from": "Tracker", "stage": "action", "turn": "you", "since": row("x", days=1)["at"]} if key == "T-1" else {}
        stats.used("allow", {"key": "T-1", "visit": "0a1b2c3d", "ago": 0}, find)
        stats.used("fold:refs", {"how": "open"})
        stats.used("look", {"on": "view:item", "sec": 90})
        stats.used("skip", {"key": "hunter2"}, find)  # it could be typed, because no item has it
        one, fold, look, skip = self.rows()
        self.assertEqual({k: one[k] for k in ("what", "visit", "key", "group", "stage", "src", "kind")}, {"what": "allow", "visit": "0a1b2c3d", "key": "T-1", "group": "you", "stage": "action", "src": "Tracker", "kind": "other"})
        self.assertRegex(one["at"], r"T\d\d:\d\d:\d\d")
        self.assertGreaterEqual(one["wait"], 0)
        self.assertEqual((fold["how"], look["sec"], "key" in skip), ("open", 90, False))
        for what, more in ((SECRET, {}), (["allow"], {}), ("allow", {"text": SECRET}), ("allow", {"visit": SECRET}), ("allow", {"visit": 5}), ("allow", {"ago": "1"}), ("allow", {"ago": -1}), ("fold:refs", {"how": SECRET}), ("look", {"on": SECRET}),
                           ("look", {"on": "view:item", "sec": 1801}), ("look", {"on": "view:item", "sec": True}), ("search", {"found": SECRET}), ("search", {"found": 1}), ("unsent", {"on": "chat", "len": "57"}), ("error", {"on": "allow", "how": SECRET}),
                           ("dead", {"on": ["tag"]}), ("allow", {"group": "you"}), ("visit", {"wide": "1234"})):
            with self.assertRaises((ValueError, TypeError), msg=(what, more)):
                stats.used(what, more)
        self.assertEqual(len(self.rows()), 4)
        with mock.patch.object(config, "setting", return_value=False):
            stats.used("allow")
        self.assertEqual(len(self.rows()), 4)

    def test_an_open_that_arrives_after_the_answer_is_counted_before_it(self):
        since = (stats._now() - datetime.timedelta(seconds=60)).isoformat()
        c = {"key": "T-1", "stage": "action", "turn": "you", "since": since}
        stats.keep(stats.meant({"type": "close", "how": "skipped", "key": "T-1"}, c))
        stats.used("view:item", {"key": "T-1", "ago": 10}, lambda key: {**c, "stage": "done", "skipped": True})
        self.assertEqual([(x["group"], x["wait"] // 10) for x in self.rows()], [("you", 6), ("you", 5)])

    def test_what_is_decided(self):
        offer, ask = {"key": "T-1", "stage": "candidate", "from": "Slack", "low": True}, {"key": "T-2", "question": {"text": "?", "options": ["Yes"]}}
        for b, c, want in (({"type": "allow"}, {}, ("send", "as it is")), ({"type": "deny"}, {}, ("send", "no")), ({"type": "deny", "text": SECRET}, {}, ("send", "changed")), ({"type": "code_review", "ok": True}, {}, ("draft", "as it is")),
                           ({"type": "code_review", "ok": True, "note": SECRET}, {}, ("draft", "changed")), ({"type": "code_review", "ok": False}, {"repos": [{}], "comments": [{"status": "new"}]}, ("code", "changed")),
                           ({"type": "reply", "text": "Yes"}, ask, ("question", "choice")), ({"type": "reply", "text": SECRET}, ask, ("question", "own words")), ({"type": "pick"}, offer, ("item", "picked")),
                           ({"type": "close", "how": "skipped"}, offer, ("item", "skipped")), ({"type": "settings", "values": {"review_days": SECRET}}, {}, ("setting", None))):
            got = stats.meant(b, c)
            self.assertEqual((got[0]["on"], got[0].get("how")), want)
            self.assertNotIn("hunter2", json.dumps(got))
        self.assertEqual({k: got[0][k] for k in ("on", "name")}, {"on": "setting", "name": "review_days"})
        self.assertEqual(stats.meant({"type": "pick"}, offer)[0]["kind"], "team")
        self.assertEqual([stats.meant(b, {}) for b in ({"type": "close", "how": SECRET}, {"type": "settings", "values": 3}, {})], [[], [], []])
        self.assertEqual([stats.meant({"type": "note", "text": "x" * n, "key": "chat"}, {})[0]["len"] for n in (1, 21, 400, 401)], ["1-20", "21-100", "101-400", "400+"])

    def test_old_rows_become_counts_and_the_file_stays_small(self):
        old = [{"at": (datetime.date.today() - datetime.timedelta(days=95)).isoformat() + "T09:12+00:00", "what": "skip"}] * 3  # as 1.0.1 wrote them
        write([row("skip", days=500), *old, row("look", days=95, on="view:item", sec=40, key="T-1"), row("look", days=95, on="view:item", sec=2, key="T-2"), row("skip", days=2, key="T-3")])
        stats.used("skip")
        rows = self.rows()
        self.assertEqual([(x["what"], x.get("n"), x.get("sec")) for x in rows], [("look", 2, 42), ("skip", 3, None), ("skip", None, None), ("skip", None, None)])
        self.assertEqual((len(rows[0]["at"]), "key" in rows[0], rows[2]["key"]), (10, False, "T-3"))
        self.assertEqual(stats.used_summary()["used"][0]["times"], 5)
        with mock.patch.object(stats, "LIMIT", 4000):
            for _ in range(200):
                stats.used("skip", {"visit": "0a1b2c3d"})
            self.assertLess(stats.USED.stat().st_size, 4200)
        self.assertEqual(next(x["times"] for x in stats.used_summary()["used"] if x["name"] == stats.USES["skip"]), 205)

    def test_two_at_once_lose_nothing(self):
        ts = [threading.Thread(target=lambda: [stats.used("skip") for _ in range(50)]) for _ in range(4)]
        [t.start() for t in ts], [t.join() for t in ts]
        self.assertEqual(len(self.rows()), 200)


class Facts(Case):
    def test_too_little_says_nothing(self):
        self.assertEqual(self.facts([]), {})
        self.assertEqual(self.facts([*did("item", "skipped", 4, src="Slack", kind="team"), *did("send", "changed", 4), *[row("again", on="allow")] * 4, *[row("view:item", key="T-1", group="you", visit="a")] * 9]), {})
        self.assertEqual(self.facts([*did("item", "skipped", 6, src="Slack", kind="team"), *did("item", "picked", 4, src="Slack", kind="team")]), {})  # 60 %

    def test_each_fact_has_its_numbers(self):
        opened = [x for i in range(4) for x in (row("view:item", seconds=20 * i, key="T-1", group="you", visit="a", wait=600), row("view:today", seconds=20 * i + 9, visit="a"))]
        pair = [x for i in range(10) for x in (row("t", days=1, seconds=300 * i, visit="b"), row("tdone", days=1, seconds=300 * i + 5, visit="b"))]
        got = self.facts([row("skip", days=20), *did("item", "skipped", 9, src="Slack", kind="team"), *did("item", "picked", 1, src="Slack", kind="team"), *did("send", "changed", 5), *did("question", "own words", 5, wait=7200), *[row("allow")] * 10, *[row("again", on="allow")] * 5,
                          *[row("error", on="allow", how="save")] * 3, *[row("dead", on="tag")] * 10, *[row("search", found=False)] * 5, *[row("unsent", seconds=i, on="chat", len="1-20") for i in range(5)], *[row("did", on="setting", name="review_days")] * 3, *opened, *pair,
                          *[row("look", on="view:chat", sec=1800)] * 4, *[row("visit", wide="narrow")] * 5])
        text = lambda k: got[k]["text"]
        self.assertIn("9 of 10 team requests (Slack)", text("skip:Slack team"))
        self.assertIn("nothing done: T-1.", text("stuck"))
        self.assertIn("5 of 5 texts", text("style"))
        self.assertIn('"Allow a text to be sent", 5 of 10', text("again:allow"))
        self.assertIn("(10 of 10 times)", text("pair:t tdone"))
        self.assertIn("5 of 5 searches", text("search"))
        self.assertIn("review_days 3 times", text("setting:review_days"))
        self.assertIn("2 h after", text("answered"))
        self.assertIn('"Chat" the longest: 2 h', text("longest"))
        self.assertIn("in 20 days", text("unused"))
        self.assertEqual({k for k in got if not got[k]["change"]}, {"answered", "longest", "narrow", "unused"})
        self.assertLessEqual({"own", "error:allow", "dead:tag", "unsent:chat"}, set(got))
        words = json.loads((CORE / "lang" / "vi.json").read_text(encoding="utf-8")) | json.loads((CORE / "modules" / "usage" / "vi.json").read_text(encoding="utf-8"))
        for x in [*insights.TEXTS.values(), *insights.KINDS.values(), *stats.USES.values(), *stats.PLACES.values(), *stats.DEAD.values()]:
            self.assertIn(x, words)
        self.assertEqual(board.say(text("skip:Slack team"), words), "Đã bỏ qua: 9 trên 10 yêu cầu cho nhóm (Slack). flncli có thể hiện ít loại này hơn")

    def test_an_action_or_a_skip_taken_back_clears_it(self):
        opens = [x for i in range(5) for x in (row("view:item", seconds=20 * i, key="T-1", group="you", visit="a"), row("view:today", seconds=20 * i + 9, visit="a"))]
        self.assertIn("stuck", self.facts(opens))
        self.assertNotIn("stuck", self.facts([row("did", seconds=200, key="T-1", on="item", how="given"), *opens]))  # written first, but it happened last
        skips = did("item", "skipped", 5, src="Slack", kind="team")
        self.assertNotIn("skip:Slack team", self.facts([*skips, *(row("did", seconds=60, on="item", how="back", key=x["key"]) for x in skips)]))

    def test_improve_takes_them_once_and_the_table_is_short(self):
        self.addCleanup(lambda: improve.STATE.unlink(missing_ok=True))
        improve.STATE.unlink(missing_ok=True)
        write([row("skip", days=1), *did("item", "skipped", 9, src="Slack", kind="team"), *[row("look", on="view:chat", sec=1800)] * 4])
        out = improve.report()
        self.assertIn("- Use of the page, 30 days: Skipped: 9 of 9 team requests (Slack)", out)
        self.assertIn("Use: You look at", out[out.index("Numbers:"):])
        improve.done([])
        self.assertFalse([x for x in improve.collect()["reasons"] if "Use of the page" in x])
        self.assertIn("- Skipped: 9 of 9", stats.used_table())
        self.assertLess(len(stats.used_table()), 4000)
        with mock.patch.dict(config.CFG, {"modules": {"usage": {"on": False}}}):
            improve.STATE.unlink(missing_ok=True)
            self.assertFalse([x for x in improve.collect()["reasons"] if "Use of the page" in x])


@unittest.skipUnless(shutil.which("node"), "needs node")
class InThePage(unittest.TestCase):
    USES = list(stats.USES)

    def page(self, code, **more):
        items = [{"key": "T-1", "title": SECRET, "stage": "action", "turn": "you", "label": None, "tally": {"total": 0}}]
        return run("const got=[];globalThis.fetch=async(p,o)=>{if(o?.body)got.push(JSON.parse(o.body));return{ok:true,status:200,json:async()=>({}),text:async()=>''}};let at=1e6;Date.now=()=>at;const hold={};localStorage.setItem=(k,v)=>hold[k]=v;"
                   f"const button=(id,dataset)=>{{const b={{id,dataset,closest:q=>q==='button'?b:null}};return b}};{code}", ALL, **{"items": items, "uses": self.USES, **more})

    def test_what_the_page_sends_is_what_the_server_takes(self):
        got = self.page(f"""sel="T-1";used(viewName());at+=65000;const k="note:T-1";drafts[k]={json.dumps(SECRET)};typed.set(k,{{on:spotOf(k,{{dataset:{{}}}}),key:itemKey()}});
          const b=button("",{{copyof:"draft"}});press(b,"copyof");at+=500;press(b,"copyof");press(button("",{{odd:"1"}}));say("Not saved: "+{json.dumps(SECRET)},true);
          nothing({{closest:q=>q===".tag"}});sel="today";used(viewName());at+=3000;await sendRows();return got""")
        self.assertEqual([x["type"] for x in got], ["used"])
        rows = got[0]["list"]
        self.assertNotIn("hunter2", json.dumps(rows))
        self.assertEqual([(x["what"], x.get("on")) for x in rows], [("visit", None), ("view:item", None), ("copyof", None), ("copyof", None), ("again", "copyof"), ("button", None), ("error", "copyof"), ("dead", "tag"), ("look", "view:item"), ("unsent", "item"), ("view:today", None)])
        self.assertEqual([(x.get("sec"), x.get("len")) for x in rows if x["what"] in ("look", "unsent")], [(66, None), (None, "21-100")])
        self.assertEqual((rows[1]["key"], rows[1]["ago"], "key" in rows[-1]), ("T-1", 69, False))
        for x in rows:
            with mock.patch.object(stats, "keep") as keep:
                stats.used(x.pop("what"), x)
            keep.assert_called_once()

    def test_a_lost_connection_shows_nothing_and_keeps_the_rows(self):
        left, sent = self.page("used('skip');const ok=fetch;globalThis.fetch=async()=>{throw new Error('down')};await sendRows();const n=useRows.length;globalThis.fetch=ok;await sendRows();return[n,got[0].list.length]")
        self.assertEqual((left, sent), (2, 2))
        self.assertEqual(self.page("used('skip');await sendRows();return got", uses=[]), [])  # turned off

    def test_the_statistics_show_what_was_noticed(self):
        usage = {"on": True, "used": [{"name": "Skip a review", "times": 3, "last": "2030-01-01"}], "never": [], "noticed": ["5 of 5 searches found nothing <b>"]}
        page = self.page(f"ST={{days:{{}},tokens:[],jobs:[],merged:[],sent:[],record:[],usage:{json.dumps(usage)}}};return statsPage()")
        self.assertRegex(page, r"What flncli noticed</b></p><ul><li>5 of 5 searches found nothing &lt;b&gt;</li>")
        self.assertIn("Never what you typed", page)
        self.assertIn("data-clearuse", page)


class OverHttp(Case):
    """Everything a user can type, through the real server, and then a look into the file."""
    @classmethod
    def setUpClass(cls):
        port = board.start(int(os.environ.get("FLNCLI_TEST_PORT", 8890)) + 20)
        cls.url, cls.key = f"http://127.0.0.1:{port}", board.page_key(port)

    @classmethod
    def tearDownClass(cls):
        subprocess.run([*system.PYTHON, str(CORE / "flncli.py"), "board", "stop"], capture_output=True, timeout=60)
        time.sleep(0.5)

    def act(self, **b):
        r = urllib.request.Request(self.url + "/act", json.dumps(b).encode(), {"X-Board-Token": self.key, "Origin": self.url})
        try:
            return urllib.request.urlopen(r, timeout=20).status
        except urllib.error.HTTPError as e:
            with e:
                return e.code

    def put(self, key, **more):
        with board.locked(key) as s:
            s.update({"title": SECRET, "stage": "code", "turn": "you", "action": SECRET, "from": "Tracker", **more})
        self.addCleanup(lambda: (board.SD / f"{key}.json").unlink(missing_ok=True))

    def test_typed_text_never_gets_into_the_file(self):
        there, send = set(board.SD.glob("*.json")), {"do": SECRET, "to": SECRET, "text": SECRET}
        self.addCleanup(lambda: [f.unlink(missing_ok=True) for f in set(board.SD.glob("*.json")) - there])
        self.put("US-1", send=send)
        self.put("US-2", question={"text": SECRET, "options": [SECRET, "Other"]})
        self.put("US-3", draft=SECRET)
        self.put("US-4")
        mark = board.mark(board.load(board.SD / "US-1.json"))
        ok = [self.act(type="deny", key="US-1", mark=mark, text=SECRET), self.act(type="reply", key="US-2", text=SECRET), self.act(type="code_review", key="US-3", ok=False, note=SECRET), self.act(type="note", key="US-4", text=SECRET),
              self.act(type="note", key="chat", text=SECRET), self.act(type="learned", text=SECRET), self.act(type="add", title=SECRET, due="", to="me"), self.act(type="comment", key="US-4", repo=0, file="a", line=1, text=SECRET)]
        self.assertEqual(ok, [200] * len(ok))
        self.addCleanup(lambda: config.LEARNED.unlink(missing_ok=True))
        fields = ("what", "key", "visit", "on", "how", "len", "found", "wide", "text", "group", "src", "name", "ago")
        bad = [self.act(type="used", list=[{"what": "allow", **{f: v}}]) for f in fields if f != "key" for v in (SECRET, "hunter2", ["hunter2"])]
        bad += [self.act(type="close", key="US-4", how=SECRET), self.act(type="module", name="hunter2", values={"on": True}), self.act(type="settings", values={"hunter2": 1}), self.act(type="used", list=SECRET), self.act(type="used", list=[{"what": "allow"}] * 201)]
        self.assertEqual(set(bad), {400})
        self.assertEqual(self.act(type="used", list=[{"what": "allow", "key": "hunter2"}, {"what": "view:item", "key": "US-4"}]), 200)
        text = stats.USED.read_text()
        self.assertNotRegex(text, r"(?i)hunter|private|words my")
        got = [(x["what"], x.get("on"), x.get("how") or x.get("len")) for x in self.rows()]
        for want in (("did", "send", "changed"), ("text", "deny", "21-100"), ("did", "question", "choice"), ("did", "draft", "changed"), ("text", "item", "21-100"), ("text", "chat", "21-100"), ("text", "learned", "21-100"), ("text", "add", "21-100"), ("text", "comment", "21-100"), ("view:item", None, None)):
            self.assertIn(want, got)

    def test_a_decision_counts_only_when_it_worked_and_clear_empties(self):
        self.put("US-5", stage="candidate")
        self.assertEqual(self.act(type="allow", key="US-5", mark="wrong"), 400)
        self.assertEqual(self.rows(), [])
        self.assertEqual(self.act(type="close", key="US-5", how="skipped"), 200)
        self.assertEqual([(x["on"], x["how"], x["key"], x["src"], x["group"]) for x in self.rows()], [("item", "skipped", "US-5", "Tracker", "candidate")])
        self.assertEqual(self.act(type="clear_usage"), 200)
        self.assertFalse(stats.USED.exists())


if __name__ == "__main__":
    unittest.main()
