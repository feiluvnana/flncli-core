"""The settings pages and the tabs, drawn in node with made-up data: one place for each setting, and nothing is left of a module that is off."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

PAGE = (Path(__file__).resolve().parent.parent / "board.html").read_text(encoding="utf-8")
SCRIPT = PAGE[PAGE.index("<script>") + 8:PAGE.rindex("</script>")]
# the least of a browser that the script needs. `asked` holds every address the page calls
BROWSER = """
const asked=[],node=()=>({style:{},dataset:{},value:"",classList:{add(){},remove(){}},querySelectorAll:()=>[],append(){}}),nodes={};
globalThis.document={getElementById:k=>nodes[k]??=node(),addEventListener(){},querySelectorAll:()=>[],querySelector:()=>null,body:node(),documentElement:node(),activeElement:null,hidden:false};
globalThis.localStorage=globalThis.sessionStorage={getItem:()=>null,setItem(){}};globalThis.location={hash:""};globalThis.addEventListener=()=>{};
globalThis.MutationObserver=class{observe(){}disconnect(){}};globalThis.setInterval=()=>0;globalThis.innerWidth=1200;
globalThis.fetch=async p=>{asked.push(p);throw new Error("no server")};
"""
OLD = {"github_on": True, "slack_on": True, "notify": True, "usage_on": True, "quiet_from": 21, "quiet_to": 8, "slack_minutes": 10, "review_days": 1, "nudge_days": 3, "review_limit": 3}


def module(name, state="on", settings=(), **more):
    return {"name": name, "title": name.capitalize(), "icon": "dot", "page": "module", "own": False, "talks": [], "about": f"About {name}.", "state": state, "why": "", "settings": list(settings), "programs": {}, "secrets": {}, "failed": None, **more}


def number(key):
    return {"key": key, "type": "number", "label": key, "min": 0, "max": 60, "value": 3}


ALL = [module("work", settings=[number("review_limit"), number("nudge_days")], always=True), module("github", settings=[number("review_days")]), module("slack", settings=[number("minutes")]),
       module("notify", settings=[number("quiet_from"), number("quiet_to")]), *(module(n) for n in ("usage", "feeds", "recap", "tidy", "improve", "daily", "chat", "challenge", "memory"))]


def run(code, modules, **more):
    data = {"settings": {**OLD, "interface": "en", "languages": ["English"], "agent": "fake", "assistant_model": "normal", "check_seconds": 60}, "items": [], "asked": [], "flows": [], "coming": [], "checks": {}, "modules": modules,
            "agents": {"fake": True, "claude": True}, "interfaces": {"en": "English"}, "languages": ["English"], "uses": [], "lang": {}, "project": "/made/up", "learned": "", "listening": True, "chat": {}, **more}
    js = f"{BROWSER}\n{SCRIPT}\n;(async()=>{{await new Promise(r=>setImmediate(r));asked.length=0;D={json.dumps(data)};const out=await(async()=>{{{code}}})();console.log(JSON.stringify(out))}})()"
    done = subprocess.run(["node", "-"], input=js, capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        raise AssertionError(done.stderr[-1500:])
    return json.loads(done.stdout)


def pages(modules, **more):
    return run("return[overviewPage(),modulePage()]", modules, **more)


def keys(html):
    return re.findall(r'data-m?set="([^"]+)"', html)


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

    def test_without_the_folders_it_is_as_before(self):
        overview, modules = pages([])
        got = keys(overview + modules)
        self.assertEqual(len(got), len(set(got)))
        self.assertEqual(set(got), {*OLD, "agent", "assistant_model", "check_seconds", "interface", "languages"})
        self.assertEqual((overview + modules).count("data-clearuse"), 1)
        self.assertEqual(run("return mods().map(m=>m.id)", []), ["work", "chat", "challenge", "memory", "settings"])
        self.assertEqual(set(re.findall(r'data-f="mod:([^"]+)"', modules)), {"work", "chat", "challenge", "memory", "github", "slack"})

    def test_a_module_that_is_off_has_no_tab_and_only_its_switch(self):
        self.assertEqual(run("return mods().map(m=>m.id)", off("chat", "challenge", "memory")), ["work", "settings"])
        self.assertEqual(run("return mods().map(m=>m.id)", [module("memory", "needs", why="needs chat")]), ["work", "chat", "challenge", "settings"])
        modules = pages(off("notify", "github"))[1]
        self.assertEqual([k for k in keys(modules) if k.split(".")[0] in ("notify", "github")], ["github.on", "notify.on"])
        self.assertNotRegex(modules, r'data-mset="notify.on"[^>]*checked')
        self.assertRegex(modules, r'data-mset="slack.on"[^>]*checked')

    def test_what_is_off_is_not_asked_for(self):
        code = "const got={};for(const k of ['chat','chat:c1','memory','mem:x','challenge','quiz:W-1','today']){sel=k;asked.length=0;DN=null;await pullTalk();await pullDaily();got[k]=[sel,asked.map(p=>p.split('?')[0])]}return got"
        gone = run(code, off("chat", "memory", "challenge", "daily"))
        self.assertEqual({tuple(map(str, x)) for x in gone.values()}, {("today", "[]")})
        there = run(code, ALL)
        self.assertEqual(there["chat"][1], ["/chats", "/daily"])
        self.assertEqual(there["mem:x"], ["mem:x", ["/memory", "/memory/entry", "/daily"]])
        self.assertEqual(there["quiz:W-1"][0], "quiz:W-1")
        self.assertEqual([run("return todayPage().includes('Your daily note')", m) for m in (ALL, [], off("daily"))], [True, True, False])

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

    def test_texts_of_a_module_stay_text(self):
        x = '"><img src=x onerror=alert(1)>'
        kinds = [("text", x, {}), ("list", [x], {}), ("list", [x], {"options": [x]}), ("choice", x, {"options": [x]}), ("dates", [x], {}), ("number", x, {"min": x, "max": x}), ("text", x, {"file_only": True})]
        rows = [{"key": f"{x}{n}", "type": t, "label": x, "help": x, "wrong": x, "value": v, **more} for n, (t, v, more) in enumerate(kinds)]
        for own in (False, True):
            m = module("a", settings=rows, own=own, title=x, about=x, icon=x, why=x, talks=[[x, x]], programs={x: False}, secrets={x: False}, failed={"hook": "read", "error": x})
            modules = pages([m], checks={x: {"error": x}, "a": {"error": x}}, flows=[{"id": x, "name": x}])[1]
            self.assertNotIn("<img", modules)
            self.assertGreater(modules.count("&lt;img"), 20)

    def test_every_page_has_the_same_padding(self):
        css = re.sub(r"/\*.*?\*/", "", PAGE[PAGE.index("<style>") + 7:PAGE.index("</style>")], flags=re.S)
        rules = [(sel.strip(), re.findall(r"padding[^;}]*", body)) for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css) if re.search(r"(^|[\s,>\]])main(\.\w+|\[[^\]]*\])*\s*$", sel) or re.search(r"main>\*$", sel.strip())]
        self.assertEqual([(s, p) for s, p in rules if p], [("main", ["padding:20px 28px 60px"]), ("main", ["padding:16px"])])


if __name__ == "__main__":
    unittest.main()
