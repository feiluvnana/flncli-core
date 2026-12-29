"""How a browser gets into the page and stays in: with made-up requests, and with the script of the page in node against the real server."""
import contextlib
import hmac
import io
import json
import os
import shutil
import socket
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
import home  # noqa: E402
import board  # noqa: E402
import system  # noqa: E402

# One tab of a browser. The script comes from the server like in a browser, and its requests really go there. `storage` is what the browser keeps for this port
TAB = r"""
const {execFileSync}=require("child_process"),fs=require("fs"),http=require("http"),G=JSON.parse(process.argv[2]),seen={asked:[],reloads:0,address:[],sent:[]},real=fetch,at=new URL(G.url);
const node=()=>{const c=new Set();return{style:{},dataset:{},value:"",classList:{add:x=>c.add(x),remove:x=>c.delete(x),has:x=>c.has(x)},querySelectorAll:()=>[],append(){},addEventListener(){},closest:()=>null}},nodes={},body=node();
globalThis.document={getElementById:k=>nodes[k]??=node(),addEventListener(){},querySelectorAll:()=>[],querySelector:()=>null,body,documentElement:node(),activeElement:null,hidden:false};
globalThis.localStorage={getItem:k=>{if(G.blocked)throw new Error("blocked");return G.storage[k]??null},setItem:(k,v)=>{if(G.blocked)throw new Error("blocked");G.storage[k]=String(v)}};
globalThis.sessionStorage={getItem:()=>null,setItem(){}};globalThis.addEventListener=()=>{};globalThis.innerWidth=1200;globalThis.setInterval=()=>0;
globalThis.NodeFilter={};document.createTreeWalker=()=>({nextNode:()=>false});globalThis.MutationObserver=class{observe(){}disconnect(){}};
globalThis.location={get hash(){return at.hash},set hash(v){at.hash=v},get search(){return at.search},get pathname(){return at.pathname},reload(){seen.reloads++}};
globalThis.history={replaceState(a,b,u){const n=new URL(u,at);at.search=n.search;at.hash=n.hash;seen.address.push(n.href)}};
globalThis.fetch=(p,o={})=>{seen.asked.push(p);seen.sent.push(o.headers||{});return real(new URL(p,at.origin),{...o,headers:{...o.headers,...(o.method==="POST"?{Origin:at.origin}:{})}})};
const settle=()=>new Promise(r=>setTimeout(r,G.wait||400)),run=(...a)=>execFileSync(a[0],a.slice(1),{encoding:"utf8"});
(async()=>{
 const r=await real(G.url,{headers:G.cookie?{Cookie:G.cookie}:{}}),html=await r.text();seen.status=r.status;seen.cookie=r.headers.get("set-cookie");seen.html=html;
 const script=html.slice(html.indexOf("<script>")+8,html.lastIndexOf("</script>"));
 const now=`()=>({locked:body.classList.has("locked"),down:body.classList.has("down"),data:!!D,sel})`;
 const out=await new Function("body","G","settle","run","fs","seen","http",`return(async()=>{${script}\n;const now=${now};for(let n=0;n<200&&!Object.values(now()).includes(true);n++)await new Promise(r=>setTimeout(r,50));const steps=[now()];${G.then||""};return steps})()`)(body,G,settle,run,fs,seen,http);
 process.stdout.write(JSON.stringify({...seen,steps:out,storage:G.storage,href:at.href}),()=>process.exit(0));
})().catch(e=>{console.error(e);process.exit(1)});
"""


@unittest.skipUnless(shutil.which("node"), "needs node")
class Enter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.port = board.start(int(os.environ.get("FLNCLI_TEST_PORT", 8860)))
        cls.url = f"http://127.0.0.1:{cls.port}/"

    def setUp(self):
        board.start(self.port)  # it is there already, unless a test that stops it failed

    @property
    def key(self):
        return board.page_key(self.port)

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
        self.assertNotIn(self.key, link)
        t = self.tab(link + "#overview")
        self.is_(t["steps"][0], {**self.IN, "sel": "overview"})
        self.assertEqual((t["address"], t["href"], t["reloads"]), ([self.url + "#overview"], self.url + "#overview", 0))
        self.assertEqual(t["storage"]["flncli-key"], self.key)
        self.assertFalse(any(self.key in p for p in t["asked"]))
        again = self.tab(storage=t["storage"])  # a reload, a bookmark or a second tab
        self.is_(again["steps"][0], self.IN)
        self.assertNotIn("/enter", again["asked"])
        self.is_(self.tab(link, storage=t["storage"])["steps"][0], self.IN)  # the used link again, in a browser that is in
        other = self.tab(link)  # and in another browser
        self.is_(other["steps"][0], self.OUT)
        self.assertEqual(other["storage"], {})

    def test_without_the_key_there_is_a_message_and_no_data(self):
        for more in ({}, {"cookie": f"flncli{self.port}={self.key}"}, {"storage": {"flncli-key": "old"}}, {"url": self.url + "?k=" + self.key}):
            with self.subTest(more):
                t = self.tab(**more)
                self.is_(t["steps"][0], self.OUT)
                self.assertEqual((t["status"], t["reloads"]), (200, 0))
                self.assertIn("<h1>Open this page from flncli</h1>", t["html"])
                for secret in (self.key, str(home.ROOT), board.PIDFILE.read_text().split()[1]):
                    self.assertNotIn(secret, t["html"])
                self.assertEqual("Max-Age=0" in (t["cookie"] or ""), "cookie" in more)  # the browser forgets the old one

    def test_a_cookie_opens_nothing(self):
        """Every other server at 127.0.0.1 gets the cookies of this address, so it must not help to have one."""
        old = {"Cookie": f"flncli{self.port}={self.key}", "Origin": self.url[:-1]}
        for path in ("data", "stats", "about", "history?A-1"):
            self.assertEqual(self.ask(path, **old)[0], 403)
        for key in ({}, {"X_Board_Token": ""}, {"X_Board_Token": "é".encode().decode("latin-1")}):
            self.assertEqual(self.ask("act", {"type": "module", "name": "hours", "values": {"from": 8}}, **old, **key)[0], 403)
        self.assertEqual(self.ask("data", X_Board_Token=self.key)[0], 200)

    def test_a_code_works_once_for_a_short_time_and_only_from_the_page(self):
        code, here = board.address(self.port).split("k=")[1], {"Origin": self.url[:-1]}
        for more in ({}, {"Origin": "http://127.0.0.1:1"}, {**here, "Host": "evil.example"}):
            self.assertEqual(self.ask("enter", {"code": code}, **more)[0], 403)
        for bad in ({"code": ""}, {"code": code[:-1]}, {}, [], {"code": None}, {"code": self.key}):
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
            fs.writeFileSync({file},"new");G.storage["flncli-key"]={json.dumps(hmac.new(b"new", f"browser:{self.port}".encode(), "sha256").hexdigest())};await load();steps.push(now());""")
        self.assertEqual([s["locked"] for s in t["steps"]], [False, True, True, False])
        self.assertEqual(t["reloads"], 0)
        self.is_(self.tab(storage={"flncli-key": "the old one"})["steps"][0], self.OUT)

    def test_another_program_on_the_port_never_gets_the_key(self):
        """flncli stops and something else listens there. The tab has to notice it before it sends anything, also between two looks."""
        cmd = lambda *a: json.dumps([*system.PYTHON, str(home.CORE / "board.py"), *a])
        t = self.tab(storage=self.enter()["storage"], then=f"""run(...{cmd("stop")});seen.sent.length=0;const got=[];
            const evil=http.createServer((q,r)=>{{got.push([q.url,JSON.stringify(q.headers)]);r.end(q.url.startsWith("/prove")?"0".repeat(64):'{{"start":"evil"}}')}});
            for(let n=0;n<50;n++){{try{{await new Promise((ok,no)=>{{evil.once("error",no);evil.listen({self.port},"127.0.0.1",ok)}});break}}catch(e){{await settle()}}}}
            drafts.x="typed";await post({{type:"check"}});await load();steps.push({{...now(),reloads:seen.reloads,got}});
            await new Promise(r=>{{evil.close(r);evil.closeAllConnections()}});run(...{cmd("start", "--port", str(self.port))});await settle();await load();steps.push({{...now(),reloads:seen.reloads,typed:drafts.x}});""")
        first, away, back = t["steps"]
        self.is_(first, self.IN)
        self.assertEqual((away["locked"], away["reloads"]), (True, 0))
        self.assertTrue(away["got"])
        self.assertTrue(all(path.startswith("/prove?") for path, _ in away["got"]), away["got"])
        self.assertNotIn(self.key, json.dumps(away["got"]))
        self.assertEqual((back["locked"], back["reloads"], back["typed"]), (False, 1, "typed"))

    def test_a_key_of_one_port_opens_nothing_on_another(self):
        other = board.page_key(self.port + 1)
        self.assertNotEqual(other, self.key)
        self.assertEqual([self.ask("data", X_Board_Token=k)[0] for k in (self.key, other, board.PAGEKEY.read_text())], [200, 403, 403])

    def test_an_empty_key_file_counts_as_missing(self):
        before = board.PAGEKEY.read_text()
        try:
            board.PAGEKEY.write_text("\n")
            self.assertNotEqual(self.key, hmac.new(b"", f"browser:{self.port}".encode(), "sha256").hexdigest())
            self.assertGreater(len(board.PAGEKEY.read_text()), 30)
        finally:
            board.PAGEKEY.write_text(before)

    def test_a_restart_does_not_take_the_page_from_a_browser_that_keeps_nothing(self):
        t = self.tab(board.address(self.port), blocked=True, then=f"""drafts.x="typed";run(...{json.dumps([*system.PYTHON, str(home.CORE / "board.py"), "restart", "--port", str(self.port)])});await load();steps.push({{...now(),reloads:seen.reloads,typed:drafts.x}});""")
        self.assertEqual({k: t["steps"][1][k] for k in ("locked", "down", "data", "reloads", "typed")}, {**self.IN, "reloads": 0, "typed": "typed"})

    def test_a_wrong_body_gets_an_answer(self):
        for body in (b"[]", b"null", b"1", b"\xff", b"{", b"[" * 100_000):
            for path, code in (("act", 400), ("enter", 403)):
                r = urllib.request.Request(self.url + path, body, {"X-Board-Token": self.key, "Origin": self.url[:-1]})
                with self.subTest(body=body[:5], path=path), self.assertRaises(urllib.error.HTTPError) as e:
                    urllib.request.urlopen(r, timeout=20)
                self.assertEqual(e.exception.code, code)

    def test_a_request_that_never_ends_is_dropped_but_a_slow_answer_is_not_cut(self):
        page = board.Server(("127.0.0.1", 0), board.handler(0, board.Links(), None, "v"))
        port = page.server_address[1]
        page.RequestHandlerClass = board.handler(port, board.Links(), None, "v")
        self.assertGreater(page.RequestHandlerClass.timeout or 0, 5)
        page.RequestHandlerClass.timeout = 0.4
        threading.Thread(target=page.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (page.shutdown(), page.server_close()))
        with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
            s.sendall(f"POST /act HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nContent-Length: 10\r\n\r\n".encode())
            self.assertEqual(s.recv(100), b"")  # closed
        big = "x" * 8_000_000
        with mock.patch.object(board, "about", lambda: time.sleep(1) or big), socket.create_connection(("127.0.0.1", port), timeout=10) as s:
            s.sendall(f"GET /about HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nX-Board-Token: {board.page_key(port)}\r\n\r\n".encode())
            time.sleep(2)  # the reader is slow too
            n = 0
            while part := s.recv(1_000_000):
                n += len(part)
        self.assertGreater(n, len(big))

    def test_only_the_owner_asks_what_is_allowed(self):
        self.assertEqual(self.ask("allowed?A-1")[0], 403)
        self.assertEqual(self.ask("allowed?wrong&A-1")[0], 403)
        self.assertEqual(self.ask(f"allowed?{board.PIDFILE.read_text().split()[1]}&A-1"), (200, '{"mark": ""}'))

    def test_a_person_with_another_browser_gets_a_way_in(self):
        self.assertIn("flncli web --no-open", self.ask("")[1])
        with mock.patch("system.MAC", False), contextlib.redirect_stdout(io.StringIO()) as out:
            for ok in (True, False):
                with mock.patch("webbrowser.open", return_value=ok):
                    system.browser(self.url)
                self.assertEqual("flncli web --no-open" in out.getvalue(), not ok)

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
        self.assertNotIn(self.key, path.read_text())
        self.is_(self.tab(first)["steps"][0], self.IN)
        self.is_(self.tab(link(first))["steps"][0], self.IN)

    @unittest.skipIf(system.WINDOWS, "ps")
    def test_no_key_is_in_the_arguments_of_a_program(self):
        lines = [x for x in subprocess.run(["ps", "-axww", "-o", "command="], capture_output=True, text=True).stdout.splitlines() if f"--port {self.port}" in x and "serve" in x]
        self.assertEqual(len(lines), 1)
        for key in (board.PIDFILE.read_text().split()[1], self.key):
            self.assertNotIn(key, lines[0])
        self.assertEqual(board.PAGEKEY.stat().st_mode & 0o77, 0)
        with mock.patch("system.MAC", True), mock.patch("subprocess.run", return_value=mock.Mock(returncode=0)) as run:
            system.browser(self.url + '?k=abc#a"b')
        self.assertNotIn("abc", " ".join(run.call_args.args[0]))
        self.assertEqual(run.call_args.kwargs["input"], f'open location "{self.url}?k=abc#a%22b"')


if __name__ == "__main__":
    unittest.main()
