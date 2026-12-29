"""How a browser gets into the page and stays in: with made-up requests, and with the script of the page in node against the real server."""
import json
import os
import shutil
import subprocess
import sys
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import home  # noqa: E402
import board  # noqa: E402
import system  # noqa: E402

# One tab of a browser. The script comes from the server like in a browser, and its requests really go there. `storage` is what the browser keeps for this port
TAB = r"""
const {execFileSync}=require("child_process"),fs=require("fs"),G=JSON.parse(process.argv[2]),seen={asked:[],reloads:0,address:[],sent:[]},real=fetch,at=new URL(G.url);
const node=()=>{const c=new Set();return{style:{},dataset:{},value:"",classList:{add:x=>c.add(x),remove:x=>c.delete(x),has:x=>c.has(x)},querySelectorAll:()=>[],append(){},addEventListener(){},closest:()=>null}},nodes={},body=node();
globalThis.document={getElementById:k=>nodes[k]??=node(),addEventListener(){},querySelectorAll:()=>[],querySelector:()=>null,body,documentElement:node(),activeElement:null,hidden:false};
globalThis.localStorage={getItem:k=>{if(G.blocked)throw new Error("blocked");return G.storage[k]??null},setItem:(k,v)=>{if(G.blocked)throw new Error("blocked");G.storage[k]=String(v)}};
globalThis.sessionStorage={getItem:()=>null,setItem(){}};globalThis.addEventListener=()=>{};globalThis.innerWidth=1200;globalThis.setInterval=()=>0;
globalThis.MutationObserver=class{observe(){}disconnect(){}};
globalThis.location={get hash(){return at.hash},set hash(v){at.hash=v},get search(){return at.search},get pathname(){return at.pathname},reload(){seen.reloads++}};
globalThis.history={replaceState(a,b,u){const n=new URL(u,at);at.search=n.search;at.hash=n.hash;seen.address.push(n.href)}};
globalThis.fetch=(p,o={})=>{seen.asked.push(p);seen.sent.push(o.headers||{});return real(new URL(p,at.origin),{...o,headers:{...o.headers,...(o.method==="POST"?{Origin:at.origin}:{})}})};
const settle=()=>new Promise(r=>setTimeout(r,G.wait||400)),run=(...a)=>execFileSync(a[0],a.slice(1),{encoding:"utf8"});
(async()=>{
 const r=await real(G.url,{headers:G.cookie?{Cookie:G.cookie}:{}}),html=await r.text();seen.status=r.status;seen.cookie=r.headers.get("set-cookie");seen.html=html;
 const script=html.slice(html.indexOf("<script>")+8,html.lastIndexOf("</script>"));
 const now=`()=>({locked:body.classList.has("locked"),down:body.classList.has("down"),data:!!D,sel})`;
 const out=await new Function("body","G","settle","run","fs","seen",`return(async()=>{${script}\n;const now=${now};await settle();const steps=[now()];${G.then||""};return steps})()`)(body,G,settle,run,fs,seen);
 process.stdout.write(JSON.stringify({...seen,steps:out,storage:G.storage,href:at.href}),()=>process.exit(0));
})().catch(e=>{console.error(e);process.exit(1)});
"""


@unittest.skipUnless(shutil.which("node"), "needs node")
class Enter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.port = board.start(int(os.environ.get("FLNCLI_TEST_PORT", 8860)))
        cls.url = f"http://127.0.0.1:{cls.port}/"

    @classmethod
    def tearDownClass(cls):
        board.running(stop=True)
        time.sleep(0.5)

    def ask(self, path, body=None, **headers):
        """(status, text) of a plain request, as any program can send it."""
        r = urllib.request.Request(self.url + path, None if body is None else json.dumps(body).encode(), {k.replace("_", "-"): v for k, v in headers.items()})
        try:
            with urllib.request.urlopen(r, timeout=20) as got:
                return got.status, got.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    def tab(self, url=None, storage=None, **more):
        p = subprocess.run(["node", "-", json.dumps({"url": url or self.url, "storage": storage or {}, **more})], input=TAB, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr[-1500:])
        return json.loads(p.stdout)

    def enter(self):
        return self.tab(board.address(self.port))

    IN, OUT = {"locked": False, "down": False, "data": True}, {"locked": True, "down": False, "data": False}

    def is_(self, step, want):
        self.assertEqual({k: step[k] for k in want}, want)

    def test_a_link_opens_the_page_and_leaves_the_address(self):
        link = board.address(self.port)
        self.assertNotIn(board.page_key(), link)
        t = self.tab(link + "#overview")
        self.is_(t["steps"][0], {**self.IN, "sel": "overview"})
        self.assertEqual((t["address"], t["href"], t["reloads"]), ([self.url + "#overview"], self.url + "#overview", 0))
        self.assertEqual(t["storage"]["flncli-key"], board.page_key())
        self.assertFalse(any(board.page_key() in p for p in t["asked"]))
        again = self.tab(storage=t["storage"])  # a reload, a bookmark or a second tab
        self.is_(again["steps"][0], self.IN)
        self.assertNotIn("/enter", again["asked"])
        self.is_(self.tab(link, storage=t["storage"])["steps"][0], self.IN)  # the used link again, in a browser that is in
        other = self.tab(link)  # and in another browser
        self.is_(other["steps"][0], self.OUT)
        self.assertEqual(other["storage"], {})

    def test_without_the_key_there_is_a_message_and_no_data(self):
        for more in ({}, {"cookie": f"flncli{self.port}={board.page_key()}"}, {"storage": {"flncli-key": "old"}}, {"url": self.url + "?k=" + board.page_key()}):
            with self.subTest(more):
                t = self.tab(**more)
                self.is_(t["steps"][0], self.OUT)
                self.assertEqual((t["status"], t["reloads"]), (200, 0))
                self.assertIn("<h1>Open this page from flncli</h1>", t["html"])
                for secret in (board.page_key(), str(home.ROOT), board.PIDFILE.read_text().split()[1]):
                    self.assertNotIn(secret, t["html"])
                self.assertEqual("Max-Age=0" in (t["cookie"] or ""), "cookie" in more)  # the browser forgets the old one

    def test_a_cookie_opens_nothing(self):
        """Every other server at 127.0.0.1 gets the cookies of this address, so it must not help to have one."""
        old = {"Cookie": f"flncli{self.port}={board.page_key()}", "Origin": self.url[:-1]}
        for path in ("data", "stats", "about", "history?A-1"):
            self.assertEqual(self.ask(path, **old)[0], 403)
        for key in ({}, {"X_Board_Token": ""}, {"X_Board_Token": "é".encode().decode("latin-1")}):
            self.assertEqual(self.ask("act", {"type": "module", "name": "hours", "values": {"from": 8}}, **old, **key)[0], 403)
        self.assertEqual(self.ask("data", X_Board_Token=board.page_key())[0], 200)

    def test_a_code_works_once_for_a_short_time_and_only_from_the_page(self):
        code, here = board.address(self.port).split("k=")[1], {"Origin": self.url[:-1]}
        for more in ({}, {"Origin": "http://127.0.0.1:1"}, {**here, "Host": "evil.example"}):
            self.assertEqual(self.ask("enter", {"code": code}, **more)[0], 403)
        for bad in ({"code": ""}, {"code": code[:-1]}, {}, [], {"code": None}, {"code": board.page_key()}):
            self.assertEqual(self.ask("enter", bad, **here)[0], 403)
        self.assertEqual([self.ask("enter", {"code": code}, **here)[0] for _ in range(2)], [200, 403])
        self.assertEqual(self.ask("link?x")[0], 404)
        links = board.Links()
        first, second = links.new(), links.new()
        self.assertTrue(links.use(first))
        with mock.patch("time.time", return_value=time.time() + board.LINK + 1):
            self.assertFalse(links.use(second))
            links.new()
            self.assertEqual(len(links.codes), 1)

    def test_a_refusal_always_arrives(self):
        """Also for a long request and a wrong length."""
        for _ in range(20):
            self.assertEqual(self.ask("act", {"text": "x" * 300_000})[0], 403)
        self.assertEqual(self.ask("act", {}, Content_Length="-1")[0], 403)

    def test_an_open_tab_survives_a_restart(self):
        restart = json.dumps([*system.PYTHON, str(home.CORE / "board.py"), "restart", "--port", str(self.port)])
        t = self.tab(self.enter()["href"], storage=self.enter()["storage"], then=f"run(...{restart});await load();steps.push({{...now(),reloads:seen.reloads}});")
        self.is_(t["steps"][0], self.IN)
        self.assertEqual((t["steps"][1]["locked"], t["steps"][1]["reloads"]), (False, 1))  # the page itself may have changed, so it is loaded again
        after = self.tab(storage=t["storage"])
        self.is_(after["steps"][0], self.IN)
        self.assertEqual(after["reloads"], 0)

    def test_a_link_waits_while_the_server_is_away(self):
        t = self.tab(self.url + "?k=x", then="""const f=fetch;let n=0;ticket="y";TOKEN="";globalThis.fetch=async()=>{n++;throw new Error("away")};await load();steps.push({...now(),ticket});globalThis.fetch=f;""")
        self.assertEqual((t["steps"][1]["down"], t["steps"][1]["ticket"]), (True, "y"))

    def test_a_new_key_locks_the_tab_until_another_one_is_in(self):
        file = json.dumps(str(board.PAGEKEY))
        t = self.tab(storage=self.enter()["storage"], then=f"""fs.unlinkSync({file});await load();steps.push(now());await load();steps.push(now());
            G.storage["flncli-key"]=fs.readFileSync({file},"utf8");await load();steps.push(now());""")
        self.assertEqual([s["locked"] for s in t["steps"]], [False, True, True, False])
        self.assertEqual(t["reloads"], 0)
        self.is_(self.tab(storage={"flncli-key": "the old one"})["steps"][0], self.OUT)

    def test_a_browser_that_keeps_nothing_works_until_it_is_closed(self):
        t = self.tab(board.address(self.port), blocked=True, then="await load();steps.push(now());")
        for s in t["steps"]:
            self.is_(s, self.IN)

    def test_the_icon_always_has_a_fresh_link(self):
        path = board.SD / ".menu-state"

        def link(old=""):
            for _ in range(100):
                if path.exists() and (url := json.loads(path.read_text())["url"]) != old:
                    return url
                time.sleep(0.2)
            self.fail("no new link")
        first = link()
        self.assertTrue(first.startswith(self.url + "?k="))
        self.assertNotIn(board.page_key(), path.read_text())
        self.is_(self.tab(first)["steps"][0], self.IN)
        self.is_(self.tab(link(first))["steps"][0], self.IN)

    @unittest.skipIf(system.WINDOWS, "ps")
    def test_no_key_is_in_the_arguments_of_a_program(self):
        lines = [x for x in subprocess.run(["ps", "-axww", "-o", "command="], capture_output=True, text=True).stdout.splitlines() if f"--port {self.port}" in x and "serve" in x]
        self.assertEqual(len(lines), 1)
        for key in (board.PIDFILE.read_text().split()[1], board.page_key()):
            self.assertNotIn(key, lines[0])
        self.assertEqual(board.PAGEKEY.stat().st_mode & 0o77, 0)
        with mock.patch("system.MAC", True), mock.patch("subprocess.run", return_value=mock.Mock(returncode=0)) as run:
            system.browser(self.url + '?k=abc#a"b')
        self.assertNotIn("abc", " ".join(run.call_args.args[0]))
        self.assertEqual(run.call_args.kwargs["input"], f'open location "{self.url}?k=abc#a%22b"')


if __name__ == "__main__":
    unittest.main()
