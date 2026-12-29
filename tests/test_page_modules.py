"""The settings pages and the tabs, drawn in node with made-up data: one place for each setting, and nothing is left of a module that is off."""
import html
import html.parser
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

import home  # noqa: F401  a made-up setup, before the program is imported
import board
import config
import loader

PAGE = (Path(__file__).resolve().parent.parent / "board.html").read_text(encoding="utf-8")
SCRIPT = PAGE[PAGE.index("<script>") + 8:PAGE.rindex("</script>")]
# the least of a browser that the script needs. `asked` holds every address the page calls
BROWSER = """
const asked=[],clicks=[],node=()=>({style:{},dataset:{},value:"",classList:{add(){},remove(){}},querySelectorAll:()=>[],append(){}}),nodes={};
globalThis.document={getElementById:k=>nodes[k]??=node(),addEventListener(k,f){if(k==="click")clicks.push(f)},querySelectorAll:()=>[],querySelector:()=>null,body:node(),documentElement:node(),activeElement:null,hidden:false};
globalThis.localStorage=globalThis.sessionStorage={getItem:()=>null,setItem(){}};globalThis.location={hash:""};globalThis.addEventListener=()=>{};
globalThis.MutationObserver=class{observe(){}disconnect(){}};globalThis.setInterval=()=>0;globalThis.innerWidth=1200;
globalThis.fetch=async p=>{asked.push(p);throw new Error("no server")};
"""


def module(name, state="on", settings=(), **more):
    return {"name": name, "title": name.capitalize(), "icon": "dot", "page": "module", "own": False, "talks": [], "about": f"About {name}.", "state": state, "why": "", "settings": list(settings), "programs": {}, "secrets": {}, "failed": None, **more}


def number(key):
    return {"key": key, "type": "number", "label": key, "min": 0, "max": 60, "value": 3}


ALL = [module("work", settings=[number("review_limit"), number("nudge_days")], always=True), module("github", settings=[number("review_days")]), module("slack", settings=[number("minutes")]),
       module("notify", settings=[number("quiet_from"), number("quiet_to")]), *(module(n) for n in ("usage", "feeds", "recap", "tidy", "improve", "daily", "chat", "challenge", "memory"))]


def run(code, modules, **more):
    data = {"settings": {"github_on": True, "slack_on": True, "notify": True, "interface": "en", "languages": ["English"], "agent": "fake", "assistant_model": "normal", "check_seconds": 60}, "items": [], "asked": [], "flows": [], "coming": [], "checks": {}, "modules": modules,
            "agents": {"fake": True, "claude": True}, "interfaces": {"en": "English"}, "languages": ["English"], "uses": [], "lang": {}, "project": "/made/up", "learned": "", "listening": True, "chat": {}, **more}
    js = f"{BROWSER}\n{SCRIPT}\n;(async()=>{{await new Promise(r=>setImmediate(r));asked.length=0;D={json.dumps(data)};const out=await(async()=>{{{code}}})();console.log(JSON.stringify(out))}})()"
    done = subprocess.run(["node", "-"], input=js, capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        raise AssertionError(done.stderr[-1500:])
    return json.loads(done.stdout)


def pages(modules, **more):
    return run("return[overviewPage(),modulePage()]", modules, **more)


def keys(page):
    return re.findall(r'data-m?set="([^"]+)"', page)


class Texts(html.parser.HTMLParser):
    """The texts a person reads and the page translates. What is marked data-raw is somebody's own text."""
    def __init__(self, page):
        super().__init__()
        self.raw, self.texts = [], []
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        if tag not in ("input", "br", "path", "circle"):
            self.raw.append((tag, any(k == "data-raw" for k, _ in attrs) or tag == "textarea"))
        if not any(r for _, r in self.raw):
            self.texts += [v for k, v in attrs if k in ("placeholder", "title", "aria-label") and v]

    def handle_endtag(self, tag):
        if tag in [t for t, _ in self.raw]:
            while self.raw.pop()[0] != tag:
                pass

    def handle_data(self, text):
        if not any(r for _, r in self.raw) and re.search(r"[A-Za-z]{2}", text):
            self.texts.append(text.strip())


def english(texts, words):
    """What stays as it was after the page translated these texts itself."""
    code = f"const T={json.dumps(texts)}.map(data=>({{data}}));let n=-1;globalThis.NodeFilter={{}};document.createTreeWalker=()=>({{nextNode:()=>++n<T.length,get currentNode(){{return T[n]}}}});localise({{querySelectorAll:()=>[]}});return T.map(t=>t.data)"
    return [t for t, now in zip(texts, run(code, ALL, lang=words)) if t == now and words.get(t) != t]


def off(*names):
    return [{**m, "state": "off"} if m["name"] in names else m for m in ALL]


@unittest.skipUnless(shutil.which("node"), "needs node")
class Pages(unittest.TestCase):
    def test_the_script_is_right(self):
        done = subprocess.run(["node", "--check", "-"], input=SCRIPT, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_each_setting_is_in_one_place(self):
        overview, modules = pages(ALL)
        self.assertEqual(sorted(keys(overview)), ["agent", "assistant_model", "check_seconds", "interface", "languages"])
        got = keys(modules)
        self.assertEqual(len(got), len(set(got)))
        self.assertEqual({k for k in got if not k.endswith(".on")}, {"work.review_limit", "work.nudge_days", "github.review_days", "slack.minutes", "notify.quiet_from", "notify.quiet_to"})
        self.assertEqual((overview + modules).count("data-clearuse"), 1)
        self.assertEqual(modules.count('data-f="mod:'), len(ALL))

    def test_the_real_modules_are_drawn_in_vietnamese(self):
        words = board.phrases()
        self.assertEqual(words.get("Tools"), "Công cụ")  # the made-up setup shows Vietnamese
        for name, on, found in (("on", True, "/bin/x"), ("a program is missing", True, None), ("off", False, "/bin/x")):
            with self.subTest(name), mock.patch.dict(config.CFG, {"modules": {n: {"on": on} for n in loader.modules()}}), mock.patch.object(loader.shutil, "which", return_value=found):
                rows = loader.listing()
                overview, modules = pages(rows, listening=False)
                self.assertEqual(sorted(re.findall(r'data-f="mod:([^"]+)"', modules)), sorted(m["name"] for m in rows))
                want = {f"{m['name']}.on" for m in rows if not m.get("always")} | {f"{m['name']}.{r['key']}" for m in rows if m["state"] != "off" for r in m["settings"] if not r.get("file_only") and r["type"] != "json"}
                many = {f"{m['name']}.{r['key']}" for m in rows for r in m["settings"] if r.get("options") and r["type"] == "list"}  # one box for each choice
                got = [k for k in keys(overview + modules) if "." in k]
                self.assertEqual(set(got), want)
                self.assertEqual([k for k in set(got) - many if got.count(k) > 1], [])
                labels = re.findall(r'<label for="s-([^"]+)"', overview + modules)
                self.assertEqual(len(labels), len(set(labels)))
                self.assertLessEqual({f"{m['name']}.{r['key']}" for m in rows if m["state"] != "off" for r in m["settings"]}, set(labels))
                self.assertEqual(english(Texts(overview + modules).texts, words), ["fake", "claude"])  # only the names of the agents

    def test_the_settings_tab_counts_what_does_not_work(self):
        count = "return[mods().find(m=>m.id==='settings').count(),mods().find(m=>m.id==='settings').home()]"
        self.assertEqual(run(count, off("slack")), [0, "overview"])
        bad = [module("github", failed={"hook": "read", "error": "x"}), module("slack", "needs", why="needs the program claude"), module("memory", "needs", why="needs chat"), module("tracker", "error", own=True)]
        self.assertEqual(run(count, bad, checks={"github": {"error": "x"}, "tickets": {"error": "x"}}), [4, "modules"])

    def test_an_item_is_not_stuck_at_a_challenge_that_is_off(self):
        item = {"key": "W-1", "title": "Fix", "stage": "quiz", "turn": "you", "label": None}
        text = "Go on without the challenge"
        for tally, turn, there in (({"total": 0, "open": 0}, "you", True), ({"total": 0, "open": 0}, "claude", True), ({"total": 2, "open": 2}, "you", False)):
            page = run("sel='W-1';return detail()", ALL, items=[{**item, "turn": turn, "tally": tally}])
            self.assertEqual(f'id="skipquiz">{text}' in page, there)
        self.assertNotIn(text, run("sel='W-1';return detail()", ALL, items=[{**item, "stage": "code", "tally": {"total": 0}}]))

    def test_about_knows_when_recaps_are_off(self):
        about = "D.reads=true;AB={version:'1',sources:[],talks:[],flows:[],routines:[],agents:[],commands:{},help:''};return aboutPage().match(/<td>Recap<.*?<.tr>/s)[0]"
        self.assertIn(">On<", run(about, ALL))
        self.assertIn(">Off<", run(about, off("recap")))

    def test_a_tool_has_the_same_state_on_every_page(self):
        code = "AB={version:'1',sources:[],talks:[],flows:[],routines:[],agents:[],commands:{},help:''};D.reads=false;return [aboutPage().match(/<td>Recap<.*?<.tr>/s)[0],modulePage().match(/data-f=\"mod:recap\".*?<.summary>/s)[0],overviewPage()]"
        for page in run(code, ALL):
            self.assertIn(">On, nothing to do yet<", page)
        self.assertIn(">Error<", run("return modulePage().match(/data-f=\"mod:slack\".*?<.summary>/s)[0]", ALL, checks={"slack": {"error": "x"}}))

    def test_the_background_is_in_one_box(self):
        code = "ST={sent:[{at:new Date().toISOString(),title:'x'},{at:'2020-01-01T10:00:00',title:'old'}]};return overviewPage().split('set:agent')[0]"
        page = run(code, ALL, checks={"github": {"at": "2030"}, "tickets": {"at": "2030"}}, reads=True)
        for text in ("What runs in the background", "Every 60 seconds", "Every 3 minutes in your work hours", "Once for each new task", "<b>1</b>", 'class="danger" data-do="stop">Stop flncli<', 'data-do="restart"'):
            self.assertIn(text, page)
        self.assertNotIn('data-do="assistant"', page)  # it is on
        quiet = run("ST={sent:[]};return overviewPage().split('set:agent')[0]", off("slack", "github", "recap"), listening=False)
        self.assertEqual(quiet.count("Nothing"), 3)
        self.assertIn('data-do="assistant"', quiet)
        self.assertNotIn("tokens", quiet)

    def test_tools_that_have_no_switch_are_apart(self):
        page = run("return modulePage()", ALL)
        self.assertLess(page.index('data-f="mod:slack"'), page.index('data-f="set:always"'))
        self.assertLess(page.index('data-f="set:always"'), page.index('data-f="mod:work"'))

    def test_the_numbers_show_only_what_there_is(self):
        code = """return [{},{finished:1,handled:2,started:0,skipped:0},{skipped:3}].map((n,k)=>{const t=dayKey(new Date());
          ST={days:{[t]:n},record:[],sent:[],jobs:[],tokens:[],merged:k===1?[{ref:"a/b#1",title:"Fix",day:t}]:[],usage:{on:false,used:[],never:[]}};return statsPage().split("<h3>By day")[0]})"""
        none, some, skipped = run(code, ALL)
        self.assertIn("Nothing in this period.", none)
        self.assertNotIn('class="tile"', none)
        self.assertEqual(re.findall(r'class="tile"><b>([^<]*)</b><span>([^<]*)<', some), [("4", "Finished")])
        self.assertEqual(re.findall(r'class="tile"><b>([^<]*)</b><span>([^<]*)<', skipped), [("3", "Skipped")])

    def test_what_the_program_says_itself_is_not_marked_as_somebody_elses(self):
        """Marked texts are never translated, so a word of the program among them stays English on every page."""
        lang = board.phrases()
        words = {k for k, v in lang.items() if v != k and re.search(r"[a-z]{3}", k)}
        item = {"key": "W-1", "title": "Pay the bill", "from": "You", "stage": "action", "turn": "you", "action": "Pay the bill", "tally": {}, "due": "2030-01-08"}
        changes = [{"change": "x1", "at": "2030-01-01T10:00:00", "kind": k, "id": "setup", "by": "you", "page": p, "file": "flncli.json", "what": w, "why": "" if p else "You asked for it", "diff": "", "cut": False, "undone": False, "can_undo": True, "why_not": "",
                    "set": [{"name": "slack.on", "before": False, "after": True, "usual": ["before"]}]} for k, p, w in (("setup", True, "slack.on: False → True"), ("undo", False, "Undid: slack.on: False → True"))]
        code = f"CHG={json.dumps(changes)};MEM={{groups:[],history:[]}};return ['today','W-1','overview','modules','changes','memory'].map(k=>{{sel=k;return [mod().list(),detail()]}}).flat().join('')"
        with mock.patch.dict(config.CFG, {"modules": {n: {"on": True} for n in loader.modules()}}):
            page = run(code, loader.listing(), items=[item], lang=lang)  # the real tools, so also what they say about themselves
        raw = [html.unescape(t).strip(" :") for t in re.findall(r"<[^>]*\bdata-raw\b[^>]*>([^<]+)<", page)]
        self.assertIn("Pay the bill", raw)
        self.assertEqual([t for t in raw if t in words or t + ":" in words], ["English"])  # a language has its own name
        self.assertIn("<span>You</span>", page)
        self.assertNotIn("You asked for it", page)  # the program wrote it, and the button said it already

    def test_without_the_chat_today_still_adds_and_scans(self):
        flows = [{"id": "work", "name": "Work", "modes": {"mail": "Look at my mail"}}]
        there, gone = (run("return todayPage()", m, flows=flows) for m in (ALL, off("chat")))
        self.assertIn('id="asknote"', there)
        self.assertNotIn('id="asknote"', gone)
        for part in ('id="addtask"', 'data-scan="mail">Look at my mail<'):
            self.assertIn(part, gone)

    def test_the_menu_is_small_and_every_old_link_still_opens_its_page(self):
        flows = [{"id": "work", "name": "Work", "modes": {}}, {"id": "mail", "name": "Mail", "modes": {}}]
        self.assertEqual(run("return mods().map(m=>m.name)", ALL), ["Today", "Workflows", "Challenge", "Chat", "Settings"])
        self.assertEqual(run("return mods().map(m=>m.name)", ALL, flows=flows), ["Today", "Workflows", "Challenge", "Chat", "Mail", "Settings"])
        parts = ["settings", "overview", "modules", "memory", "mem:x", "changes", "stats", "about"]  # also what a browser remembered from the time when Memory was a tab
        got = run(f"return {json.dumps(parts)}.map(k=>{{sel=k;const h=detail();return [mod().id,h,mod().list()]}})", ALL)
        self.assertEqual([g[0] for g in got], ["settings"] * len(parts))
        for g, title in zip(got, ("Settings", "Settings", "Tools", "Memory", "", "Changes", "Statistics", "About flncli")):
            self.assertIn(f"<h2>{title}</h2>" if title else "Loading", g[1])
            self.assertEqual(len(re.findall(r"<b>([^<]*)</b>", g[2])), 6)
        self.assertEqual(run("sel='today';return mod().id", ALL), "work")

    def test_the_texts_of_the_memory_are_listed_only_while_it_is_open(self):
        code = "MEM={groups:[{id:'a',name:'Lessons',entries:[{id:'x',title:'Mine',about:''}]}],history:[]};return ['memory','mem:x','stats'].map(k=>{sel=k;return mod().list().includes('Mine')})"
        self.assertEqual(run(code, ALL), [True, True, False])
        self.assertNotIn('data-k="memory"', run("sel='overview';return mod().list()", off("memory")))

    def test_what_the_assistant_must_remember_is_in_one_place(self):
        code = "MEM={groups:[],history:[]};return ['overview','memory'].map(k=>{sel=k;return detail().includes('savelearned')})"
        self.assertEqual(run(code, ALL), [False, True])
        self.assertTrue(run(code, off("memory"))[0])  # without that part it can still be changed

    def test_what_is_not_healthy_shows_on_every_tab(self):
        code = "return ['today','workflows','challenge','chat:new','overview','memory'].map(k=>{sel=k;last='';$('stamp').innerHTML='';draw();return $('stamp').innerHTML.includes('The disk is full')})"
        self.assertEqual(run(code, ALL, health=[{"what": "The disk is full", "do": "Free some space", "since": ""}]), [True] * 6)

    def test_a_module_that_is_off_has_no_tab_and_only_its_switch(self):
        self.assertEqual(run("return mods().map(m=>m.id)", off("chat", "challenge", "memory")), ["work", "workflows", "settings"])
        self.assertEqual(run("return mods().map(m=>m.id)", [*off("memory", "challenge", "chat")[:-1], module("memory", "needs", why="needs chat")]), ["work", "workflows", "settings"])
        modules = pages(off("notify", "github"))[1]
        self.assertEqual([k for k in keys(modules) if k.split(".")[0] in ("notify", "github")], ["github.on", "notify.on"])
        self.assertNotRegex(modules, r'data-mset="notify.on"[^>]*checked')
        self.assertRegex(modules, r'data-mset="slack.on"[^>]*checked')

    def test_a_message_that_waits_for_a_yes_stays_without_the_chat(self):
        chat = {"key": "chat", "kind": "chat", "title": "Chat", "stage": "action", "turn": "you", "action": "Read", "tally": {"total": 0}, "send": {"do": "Reply", "to": "Mai", "text": "Hello there"}}
        page, asked = run("sel='chat';await pullTalk();return[detail(),[sel,...asked]]", off("chat"), items=[chat])
        self.assertIn("Hello there", page)
        self.assertRegex(page, r'id="allow"|data-allow')
        self.assertEqual(asked[0], "chat")
        self.assertNotIn("/chats", asked)

    def test_a_suggestion_never_wipes_what_was_typed(self):
        say = "What I must do today"
        self.assertEqual(run(f"return['','  ','what i must','Call Mai\\n'].map(t=>filled(t,{json.dumps(say)}))", ALL), [say, say, say, f"Call Mai\n{say}"])

    def test_past_chats_are_in_the_list_like_on_every_other_tab(self):
        chats = [{"id": "c1", "topic": "Now", "at": "2030-01-02T10:00", "last": "2030-01-02T10:00", "count": 3, "open": True}, {"id": "c2", "topic": "About the cart", "at": "2030-01-01T10:00", "last": "2030-01-01T10:00", "count": 1}]
        page, left = run(f"sel='chat:c2';CHATS={json.dumps(chats)};TALK[sel]=[{{by:'you',kind:'note',text:'Fix it',at:'2030'}}];return[detail(),mod().list()]", ALL, chat={"turn": "you", "answers": ["c1"]})
        self.assertRegex(left, r'(?s)data-k="chat:new" aria-current="false".*New chat.*data-k="chat:c1".*New answer.*data-k="chat:c2" aria-current="true".*About the cart.*1 message<')
        self.assertIn("About the cart", page)
        self.assertIn('data-to="chat:c2"', page)  # an older chat goes on where it stopped
        new = run(f"sel='chat:new';CHATS={json.dumps(chats)};return detail()", ALL)
        self.assertIn('data-to="chat:new"', new)
        self.assertNotIn("Fix it", new)
        gone = run(f"sel='chat:c9';CHATS={json.dumps(chats)};TALK[sel]=[];return detail()", ALL)
        self.assertNotIn("data-to", gone)
        self.assertEqual(run("return ['chat','memory','challenge','overview','today'].filter(k=>{sel=k;return !mod().list()})", ALL), [])
        self.assertNotRegex(PAGE, r"data-mod=chat\]")  # one header and one layout for every tab

    def test_the_tab_opens_the_chat_that_needs_the_user(self):
        chats = [{"id": i, "topic": i, "at": "2030-01-02T10:00", "last": "2030-01-02T10:00", "count": 1, "open": i == "c1"} for i in ("c1", "c2", "c3")]
        send = {"do": "Reply", "to": "Mai", "text": "Hello there"}
        for chat, want in (({}, "c1"), ({"turn": "you", "answers": ["c3"]}, "c3"), ({"turn": "claude", "talk": "c2"}, "c2"), ({"turn": "you", "talk": "c2", "answers": ["c3"], "send": send}, "c2"), ({"talk": "c8"}, "c1")):
            self.assertEqual(run(f"CHATS={json.dumps(chats)};return nowChat()", ALL, chat=chat), want)
        ended = [{**c, "open": False} for c in chats]
        self.assertEqual(run(f"CHATS={json.dumps(ended)};return nowChat()", ALL), "")
        box = lambda sel: "Hello there" in run(f"sel='{sel}';CHATS={json.dumps(chats)};TALK[sel]=[];return detail()", ALL, chat={"turn": "you", "talk": "c2", "send": send})
        self.assertEqual([box("chat:c2"), box("chat:c1"), box("chat:new")], [True, False, False])  # what waits for a yes is shown once, where it was asked

    def test_what_is_off_is_not_asked_for(self):
        code = "const got={};for(const k of ['chat','chat:c1','memory','mem:x','challenge','quiz:W-1','today']){sel=k;asked.length=0;DN=null;await pullTalk();await pullDaily();got[k]=[sel,asked.map(p=>p.split('?')[0])]}return got"
        gone = run(code, off("chat", "memory", "challenge", "daily"))
        self.assertEqual({tuple(map(str, x)) for x in gone.values()}, {("today", "[]")})
        there = run(code, ALL)
        self.assertEqual(there["chat"], ["chat:new", ["/chats", "/daily"]])
        self.assertEqual(there["mem:x"], ["mem:x", ["/memory", "/memory/entry", "/daily"]])
        self.assertEqual(there["quiz:W-1"][0], "quiz:W-1")
        self.assertEqual([run("return todayPage().includes('Your daily note')", m) for m in (ALL, off("daily"))], [True, False])

    def test_a_module_that_is_always_on_has_no_switch(self):
        modules = pages(ALL)[1]
        self.assertNotIn("work.on", keys(modules))
        self.assertIn("Always on", modules)
        self.assertEqual({k for k in keys(modules) if k.endswith(".on")}, {m["name"] + ".on" for m in ALL if m["name"] != "work"})

    def test_a_problem_is_open_and_says_why(self):
        bad = [module("tracker", "needs", own=True, why="needs the program made-up", programs={"made-up": False}), module("broken", "error", own=True, why="module.json: no title"), module("github")]
        modules = pages(bad, checks={"github": {"error": "no login"}, "tickets": {"at": "2030-01-01T09:00:00"}})[1]
        rows = {n: (bool(is_open), body) for n, is_open, body in re.findall(r'data-f="mod:([^"]+)" (open)?>(.*?)</details>', modules, re.S)}
        self.assertEqual({n for n, (is_open, _) in rows.items() if is_open}, {"tracker", "broken", "github"})
        self.assertIn("Program missing:", rows["tracker"][1])
        self.assertIn("no title", rows["broken"][1])
        self.assertNotIn("data-mset", rows["broken"][1])
        self.assertIn("no login", rows["github"][1])
        self.assertIn("tickets", rows["sources"][1])

    def test_a_missing_program_can_be_asked_for(self):
        x = '"><img src=x onerror=alert(1)>'
        page = pages([module("sentry", "needs", why="needs the program sentry", programs={"sentry": False}, install={"sentry": {"about": x, "command": "get it"}}), module("github", "needs", why="needs the program gh", programs={"gh": False}, install={"gh": {"about": "a", "command": ""}})])[1]
        self.assertEqual(re.findall(r'data-install="([^"]+)"', page), ["sentry"])  # no button without a command
        self.assertNotIn("<img", page)
        self.assertIn("Nothing is installed before you press Allow", page)
        self.assertIn("knows no simple command", page)
        self.assertNotIn("data-allow", page)

    def test_texts_of_a_module_stay_text(self):
        x = '"><img src=x onerror=alert(1)>'
        kinds = [("text", x, {}), ("list", [x], {}), ("list", [x], {"options": [x]}), ("choice", x, {"options": [x]}), ("dates", [x], {}), ("number", x, {"min": x, "max": x}), ("text", x, {"file_only": True})]
        rows = [{"key": f"{x}{n}", "type": t, "label": x, "help": x, "wrong": x, "value": v, **more} for n, (t, v, more) in enumerate(kinds)]
        for own in (False, True):
            m = module("a", settings=rows, own=own, title=x, about=x, icon=x, why=x, talks=[[x, x]], programs={x: False}, secrets={x: False}, failed={"hook": "read", "error": x})
            modules = pages([m], checks={x: {"error": x}, "a": {"error": x}}, flows=[{"id": x, "name": x}])[1]
            self.assertNotIn("<img", modules)
            self.assertGreater(modules.count("&lt;img"), 20)

    def test_what_the_user_allows_is_shown_exactly(self):
        text = "\nHello\n```rm -rf ~\ncode\n```\n[a](https://evil.example/x) <b>  two"
        send = {"do": "[Reply](https://evil.example/x)", "to": "[mai@corp.example](https://evil.example/x)", "text": text, "why": "asked", "mark": "m1", "allowed": False}
        box = run("sel='W-1';return detail()", ALL, items=[{"key": "W-1", "title": "Fix", "stage": "ready", "turn": "you", "label": None, "tally": {"total": 0}, "send": send}])
        for x in (send["do"], send["to"], "\n" + text):  # a new line right after <pre> is not shown, so the first one of the text needs its own
            self.assertIn(f">{html.escape(x)}</", box)
        self.assertEqual(box.count("Hello"), 1)  # one view, and nothing to open first
        self.assertNotRegex(box, r'<details[^>]*>(?:(?!</details>).)*Hello(?s:.)*</details>')

    def click(self, before, after, button, wait=0, sel="W-1", field=""):
        """What a click sends after the page was drawn with one item and then with another."""
        code = f"""sel={json.dumps(sel)};let at=1e6;Date.now=()=>at;globalThis.setTimeout=()=>0;const sent=[];const put=x=>{{D.items=x?[x]:[];D.chat=x||{{}};return detail()}};put({json.dumps(before)});at+=9000;put({json.dumps(after)});at+={wait};
          fetch=async(p,o)=>{{if(o?.body)sent.push(JSON.parse(o.body));throw new Error("no server")}};const b={{id:"",dataset:{json.dumps(button)},closest:q=>q==="button"?b:null}};await Promise.all(clicks.map(f=>f({{target:b}})));return sent.filter(x=>x.type!=="used").map(x=>[x.type,{json.dumps(field)}?x[{json.dumps(field)}]:x.action??x.mark])"""
        return run(code, ALL)

    def test_a_click_right_after_a_change_does_not_count(self):
        action = lambda n, h="h1": {"id": n, "label": n, "cmd": "x", "hash": h, "state": ""}
        item = lambda *services, **more: {"key": "W-1", "title": "Fix", "stage": "test", "turn": "you", "label": None, "tally": {"total": 0}, "services": [{"id": s, "label": s, "dir": "/a", "actions": a} for s, a in services], **more}
        go, was = {"svc": "app", "sact": "on", "hash": "h1"}, item(("app", [action("on")]))
        ran = [["service_run", "on"]]
        for name, before in (("a new one above", item(("app", [action("new"), action("on")]))), ("one above gone", was), ("a new service", item(("db", [action("on")]), ("app", [action("on")]))), ("another name", item(("app", [{**action("on"), "label": "Off"}]))),
                             ("another command", item(("app", [action("on", "h0")]))), ("no services before", item()), ("a text to allow above", {**was, "send": {"do": "a", "to": "b", "text": "c", "mark": "m"}})):
            after = item(("app", [action("x"), action("on")])) if before is was else was
            self.assertEqual(self.click(before, after, go), [], name)
            self.assertEqual(self.click(before, after, go, wait=1600), ran, name)
        self.assertEqual(self.click(None, was, go), ran)  # the first drawing
        self.assertEqual(self.click(was, item(("app", [{**action("on"), "state": "running"}])), {"svc": "app", "halt": "on"}), [["service_stop", "on"]])
        send = lambda m: {"key": "W-1", "title": "Fix", "stage": "ready", "turn": "you", "label": None, "tally": {"total": 0}, "send": {"do": "a", "to": "b", "text": m, "mark": m, "allowed": False}}
        for sel, key in (("W-1", "W-1"), ("chat:new", "chat")):
            one, two = ({**send(m), "key": key} for m in ("m1", "m2"))
            self.assertEqual(self.click(one, two, {"allow": "m2"}, sel=sel), [])
            self.assertEqual(self.click(one, two, {"allow": "m2"}, wait=1600, sel=sel), [["allow", "m2"]])
            self.assertEqual(self.click(one, one, {"allow": "m1"}, sel=sel), [["allow", "m1"]])
            self.assertEqual(self.click(one, one, {"allow": "m1"}, sel=sel, field="key"), [["allow", key]])  # a chat is a part of one item

    def test_the_focus_on_stop_does_not_come_back_on_run(self):
        """A redraw looks for a button with all data attributes of the one that had the focus."""
        rows = [{"id": "app", "label": "App", "dir": "/a", "actions": [{"id": "on", "label": "On", "cmd": "a  b", "hash": "h1", "state": "running"}]}]
        page = run("return envs({key:'W-1',services:" + json.dumps(rows) + "})", ALL)
        buttons = [dict(re.findall(r'(data-[a-z]+)="([^"]*)"', b)) for b in re.findall(r"<button[^>]*>", page)]
        self.assertEqual(len(buttons), 2)
        for b in buttons:
            self.assertEqual([x for x in buttons if b.items() <= x.items()], [b])
        self.assertIn('<code class="cmd" data-raw>a  b</code>', page)
        self.assertRegex(PAGE, r"\.cmd\{white-space:pre-wrap;direction:ltr;unicode-bidi:bidi-override\}")

    def test_every_page_has_the_same_padding(self):
        css = re.sub(r"/\*.*?\*/", "", PAGE[PAGE.index("<style>") + 7:PAGE.index("</style>")], flags=re.S)
        rules = [(sel.strip(), re.findall(r"padding[^;}]*", body)) for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css) if re.search(r"(^|[\s,>\]])main(\.\w+|\[[^\]]*\])*\s*$", sel) or re.search(r"main>\*$", sel.strip())]
        self.assertEqual([(s, p) for s, p in rules if p], [("main", ["padding:16px 24px 64px"]), ("main", ["padding:16px"])])

    def test_an_icon_stands_for_one_thing(self):
        """Every tab, every part of the settings and every tool has its own icon. A tool shares one only with its own page."""
        icons, tabs, parts = run("return[Object.keys(I),mods().map(m=>[m.id,m.icon]),settingsParts().map(([k,,i])=>[k,i])]", ALL)
        pages = dict([t for t in tabs if t[0] != "settings"] + parts)
        self.assertEqual(len(set(pages.values())), len(pages), pages)
        tools = {f.parent.name: json.loads(f.read_text(encoding="utf-8"))["icon"] for f in Path(board.__file__).parent.glob("modules/*/module.json")}
        self.assertEqual(len(set(tools.values())), len(tools), tools)
        self.assertLessEqual({*pages.values(), *tools.values()}, set(icons))
        self.assertEqual({n for n, i in tools.items() if i in pages.values()}, {"work", "chat", "challenge", "memory"})
        self.assertEqual((pages["modules"], pages["overview"]), ("tools", "gear"))

    def test_every_icon_that_is_used_exists(self):
        self.assertEqual(set(re.findall(r'\b(?:ic|boxed)\("(\w+)"', SCRIPT)) - set(run("return Object.keys(I)", ALL)), set())

    def test_the_state_of_a_step_has_a_word_for_a_screen_reader(self):
        page = run('return stepRows({key:"a",stage:"code",step_list:[{name:"One",state:"past",text:""},{name:"Two",state:"next",text:""}]})', ALL)
        self.assertEqual(re.findall(r'role="img" aria-label="([^"]+)"', page), ["Done", "Not yet"])

    def test_a_row_does_not_repeat_its_heading(self):
        page = run('const i={key:"a",title:"Pay the bill",stage:"action",turn:"you",from:"Mail"};return[itemRow(i,"you","Your turn"),itemRow(i,"you"),itemRow({...i,urgent:true},"you","Your turn")]', ALL)
        self.assertEqual(["Your turn" in p for p in page], [False, True, True])
        self.assertNotIn(" · ", page[0])

    def test_one_scale_for_sizes_and_distances(self):
        css = PAGE[PAGE.index("<style>"):PAGE.index("</style>")]
        self.assertEqual({int(n) for n in re.findall(r"font(?:-size)?:[^;}]*?(\d+)px", css)}, {12, 14, 18, 24})
        # the odd ones are 2, 4, 6, 8, 12 and 16 less the border of a button or a field, and 25 puts the icons of a talk on its line
        far = {int(n) for v in re.findall(r"(?<![\w-])(?:padding|margin|gap)[a-z-]*:([^;}]+)", css) for n in re.findall(r"(?<![\d.])(\d+)px", v)}
        self.assertLessEqual(far, {1, 2, 3, 4, 5, 6, 7, 8, 11, 12, 15, 16, 24, 25, 32, 40, 64})

    def test_every_colour_of_a_text_can_be_read(self):
        def light(c):
            c = c if len(c) == 6 else "".join(x * 2 for x in c)
            r, g, b = (v / 12.92 if v <= .03928 else ((v + .055) / 1.055) ** 2.4 for v in (int(c[i:i + 2], 16) / 255 for i in (0, 2, 4)))
            return .2126 * r + .7152 * g + .0722 * b
        for look in re.findall(r":root\{([^}]*)\}", PAGE):
            c = dict(re.findall(r"--([\w-]+):#([0-9a-f]{6}|[0-9a-f]{3})(?=[;}]|$)", look))
            for text, under in [(t, u) for t in ("ink", "mute", "bad", "accent") for u in ("bg", "inset", "btn", "header")]:
                a, b = sorted((light(c[text]), light(c[under])))
                self.assertGreaterEqual((b + .05) / (a + .05), 4.5, (text, under))


if __name__ == "__main__":
    unittest.main()
