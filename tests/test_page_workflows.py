"""The tab "Workflows" and the item of a run, drawn in node with made-up data: what comes first, which buttons are there and what a click sends."""
import json
import re
import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE))

import explain  # noqa: E402
import recap  # noqa: E402
import test_page_modules  # noqa: E402
from test_page_modules import ALL, Texts, english, run  # noqa: E402
from test_page_todo import Folded  # noqa: E402

BAD = "<img src=x onerror=a>"


def flow(id_="report", on="on", **more):
    """One workflow as `runner.listing` and GET /workflow give it."""
    steps = [{"id": "get", "name": "Collect", "do": "run", "cmd": "python3 get.py", "sends": None, "always": False},
             {"id": "read", "name": "Look at it", "do": "you", "cmd": "", "sends": None, "always": False},
             {"id": "put", "name": "Share", "do": "run", "cmd": "python3 put.py", "sends": {"do": "Upload it", "to": "the team folder", "why": ""}, "always": False}]
    return {"id": id_, "name": f"Name of {id_}", "about": "For the team", "on": on, "hash": "h1", "when": ["weekdays 09:00"], "dates": ["2030-01-07T09:00"], "next": "2030-01-07T09:00" if on == "on" else "", "steps": steps, "inputs": [],
            "bad": [], "warn": [], "changed": "", "files": [{"name": "get.py", "text": "print(1)"}, {"name": "workflow.json", "text": "{}"}], "last": [], "missed": None, **more}


def item(state="you", buttons=("done", "skip", "stop"), now=None, **more):
    """The item of a run that waits at one step."""
    return {"key": "report-1", "title": "Name of report", "from": "Workflow", "stage": "action", "turn": "you", "action": "Look at it", "label": None, "tally": {"total": 0, "open": 0},
            "step_list": [{"id": "get", "name": "Collect", "text": "", "state": "past"}, {"id": "read", "name": "Look at it", "text": "", "state": "now"}],
            "run": {"flow": "report", "step": "read", "state": state, "buttons": list(buttons), "now": {"id": "read", "name": "Look at it", "do": "you", "state": state, "hash": "h1", **(now or {})}}, **more}


def page(w, ready=False, before="", **more):
    """The page of one workflow. `ready`: everything that needs reading was on the screen."""
    seen = 'for(const s of ["get","put","(changed)"])for(const e of "az")READ.add(`h1:${s}:${e}`);' if ready else ""
    return run(f"sel='wf:{w['id']}';WF[{json.dumps(w['id'])}]={json.dumps(w)};{seen}{before};return detail()", ALL, workflows=[w], **more)


def draw(i, before="", **more):
    return run(f"sel='report-1';{before};return detail()", ALL, **{"items": [i], "workflows": [flow()], **more})


def press(i, w, key, **data):
    """What the page sends for a click on a button with these data-… values."""
    d, names = json.dumps(data), ("draw", "show", "say", "soon", "pullFlow", "post")
    script = re.sub(rf"^(let \w+=0;)?const (?=.*\b({'|'.join(names)})=)", r"\1let ", test_page_modules.SCRIPT, flags=re.M)  # these are replaced: nothing is drawn and nothing leaves
    with mock.patch.object(test_page_modules, "SCRIPT", script):
        return run(f"sel={json.dumps(key)};draw=()=>{{}};show=()=>{{}};say=()=>{{}};soon=()=>false;pullFlow=async()=>{{}};const sent=[];post=async b=>(sent.push(b),{{key:'k'}});WF.report={json.dumps(w)};"
                   f"drafts['flow:report:place']='north';drafts['give:report-1:read:total']='7';drafts['run:report-1:read']=' my words ';await flowPress({{disabled:false}},{d});return sent", ALL, items=[i] if i else [], workflows=[w])


def buttons(html):
    return [re.sub(r"<[^>]+>", "", b).strip() for b in re.findall(r"<button[^>]*>(.*?)</button>", html, re.S)]


@unittest.skipUnless(shutil.which("node"), "needs node")
class Tab(unittest.TestCase):
    def test_those_that_need_the_user_come_first_and_are_counted(self):
        flows = [flow("a"), flow("b", "off"), flow("c", "new"), flow("d", "changed"), flow("e", "broken")]
        got = run("return [flowList(),BUILTIN.find(t=>t.id==='workflows').count()]", ALL, workflows=flows)
        self.assertEqual(re.findall(r'data-k="wf:(\w)"', got[0]), ["c", "d", "e", "a", "b"])
        self.assertEqual(got[1], 3)
        for state in ("Not turned on yet", "Changed, needs your yes again", "Cannot run", ">Off<"):
            self.assertIn(state, got[0])

    def test_an_open_run_that_waits_is_named(self):
        w = flow(last=[{"key": "report-1", "state": "open", "at": "2030-01-01T09:00:00"}])
        self.assertIn("A run waits for you", run("return flowList()", ALL, workflows=[w], items=[item()]))
        self.assertNotIn("A run waits for you", run("return flowList()", ALL, workflows=[w], items=[item(turn="claude", state="running")]))

    def test_routines_are_listed_as_reminders(self):
        more = {"workflows": [], "routines": [{"at": "thu 16:00", "title": f"Meeting {BAD}"}], "coming": [{"day": "2030-01-10", "title": f"Meeting {BAD}", "url": ""}]}
        for code in ("return flowList()", "sel='reminders';return flowPage()"):
            html = run(code, ALL, **more)
            self.assertIn("Meeting", html)
            self.assertNotIn("<img", html)
        self.assertEqual(run("return ['reminders','workflows','wf:x'].map(k=>{sel=k;return mod().id})", ALL, **more), ["workflows"] * 3)
        self.assertNotIn("Reminders", run("return flowList()", ALL, workflows=[]))  # nothing there, so no empty heading; an older server gives no `routines`

    def test_the_empty_tab_explains_and_asks(self):
        html = run("sel=BUILTIN.find(t=>t.id==='workflows').home();return detail()", ALL, workflows=[])
        for part in ("A workflow is something you do again and again", "An example", "Describe what you do again and again"):
            self.assertIn(part, html)
        self.assertNotIn('data-do="assistant"', html)  # it is on
        off = run("return flowNew()", ALL, workflows=[], listening=False)
        self.assertIn("Your assistant writes the steps", off)
        self.assertIn('data-do="assistant">Open the assistant<', off)
        self.assertNotIn("An example", run("return flowNew()", ALL, workflows=[flow()]))  # your own ones say it better

    def test_a_finished_run_says_so_once(self):
        html = draw(item(stage="done", turn="done", action="Finished", state="done"))
        self.assertIn(">Finished<", html)
        self.assertNotIn('<span class="sub">Done</span>', html)

    def test_the_words_go_to_the_assistant(self):
        new, old = run("return [flowNote('workflows','Sort my mail'),flowNote('wf:report','Later')]", ALL)
        self.assertEqual((new["type"], new["key"], new["chat"]), ("note", "chat", "new"))
        self.assertTrue(new["text"].startswith("Sort my mail\n") and "workflow" in new["text"])  # the first line is the name of the chat
        self.assertTrue(old["text"].endswith("\nLater") and "report" in old["text"])


@unittest.skipUnless(shutil.which("node"), "needs node")
class OneWorkflow(unittest.TestCase):
    def bar(self, html):
        return re.search(r'<div class="dbar wbar">.*?</div>', html, re.S)[0]

    def test_never_more_than_two_buttons(self):
        for on, want in (("new", ["Turn on", "Try it"]), ("off", ["Turn on", "Try it"]), ("changed", ["Turn on", "Try it"]), ("on", ["Run now", "Turn off"])):
            self.assertEqual(buttons(self.bar(page(flow(on=on)))), want, on)
        html = page(flow(on="broken", steps=[], files=[], bad=[f"step get: {BAD}"]))
        self.assertNotIn("wbar", html)
        self.assertIn("Ask the assistant to correct it", html)
        self.assertNotIn("<img", html)

    def test_a_yes_waits_until_everything_was_on_the_screen(self):
        for on, more in (("new", {}), ("changed", {"changed": "--- get.py\n@@ -1 +1 @@\n-a\n+b"})):
            for ready in (False, True):
                bar = self.bar(page(flow(on=on, **more), ready))
                self.assertEqual(len(re.findall(r"\sdisabled", bar)), 0 if ready else 2, (on, ready))
                self.assertIn('data-hash="h1"', bar)
        only = "READ.add('h1:get:a');READ.add('h1:get:z');READ.add('h1:put:a')"  # the end of the last one was not seen
        self.assertIn("disabled", self.bar(page(flow(on="new"), before=only)))
        self.assertIn("disabled", self.bar(page(flow(on="new", hash="h2"), True)))  # other commands than those that were read

    def test_what_it_runs_is_open_until_the_yes(self):
        for on, is_open in (("new", True), ("off", True), ("on", False)):
            f = Folded(page(flow(on=on)))
            self.assertIn("python3 get.py", f.seen if is_open else f.folded, on)
            self.assertIn("print(1)", f.folded)

    def test_the_facts_come_first_and_the_rest_is_in_details(self):
        w = flow()
        w["steps"][0].update(retry=2, minutes=5, safe=True, **{"if": {"value": "read.answer", "is": "yes"}})
        f = Folded(page(w))
        for part in ("weekdays", "09:00", "Collect", "Look at it", "Upload it", "the team folder", "You are asked each time"):
            self.assertIn(part, f.seen)
        for part in ("At most 5 min", "Tried again after an error: 2", "May run twice", "read.answer"):
            self.assertIn(part, f.folded)
            self.assertNotIn(part, f.seen)

    def test_a_change_is_shown_as_what_changed(self):
        lines = ["--- get.py", "@@ -1,2 +1,3 @@", " import a", "--- b", "+++ c", f"+{BAD}\u202e"]
        html = page(flow(on="changed", changed="\n".join(lines)))
        self.assertLess(html.index("What changed since your yes"), html.index("Starts"))
        self.assertEqual(re.findall(r'<span class="([ad])">', html), ["d", "a", "a"])  # a line that looks like the head of a file is still shown
        self.assertNotIn("<img", html)
        self.assertIn("<mark>U+202E</mark>", html)
        self.assertNotIn("python3 get.py", Folded(html).seen)

    def test_what_a_click_sends(self):
        w = flow(inputs=[{"id": "place", "label": "Which place?", "default": "south"}])
        sent = lambda **d: press(None, w, "wf:report", **d)
        self.assertEqual(sent(wfon="report", hash="h1"), [{"type": "flow_on", "id": "report", "hash": "h1"}])
        self.assertEqual(sent(wfoff="report"), [{"type": "flow_off", "id": "report"}])
        self.assertEqual(sent(wfrun="report", how="now", hash=""), [{"type": "flow_run", "id": "report", "values": {"place": "north"}}])
        self.assertEqual(sent(wfrun="report", how="try", hash="h1"), [{"type": "flow_run", "id": "report", "trial": True, "hash": "h1", "values": {"place": "north"}}])
        html = page(w, before="filling='now'")
        self.assertIn("Which place?", html)
        self.assertIn('value="south"', html)
        self.assertNotIn("Which place?", page(w))

    def test_last_runs_and_a_missed_start(self):
        w = flow(missed={"at": "2030-01-01T09:00:00", "why": f"It did not start: {BAD}"}, last=[{"key": "report-1", "state": "open", "at": "2030-01-01T09:00:00"}, {"key": "report-0", "state": "stopped", "at": "2029-12-01T09:00:00", "ended": "2029-12-01T09:05:00", "trial": True}])
        html = page(w, items=[item()])
        for part in ("Waits for you", "Stopped", "Trial", "It did not start"):
            self.assertIn(part, html)
        self.assertNotIn("<img", html)

    def test_the_same_data_draws_nothing_again(self):
        """Every 4 seconds the data comes again. A page that is the same must stay as it is, with what the user marked and typed."""
        w = flow()
        code = f"sel='wf:report';WF.report={json.dumps(w)};const box=$('main');let n=0,h='';Object.defineProperty(box,'innerHTML',{{configurable:true,get:()=>h,set:x=>{{n++;h=x}}}});last='';draw();last='';draw();last='';draw();return n"
        self.assertEqual(run(code, ALL, workflows=[w]), 1)


@unittest.skipUnless(shutil.which("node"), "needs node")
class Runs(unittest.TestCase):
    def test_a_question_has_one_main_button_and_the_rest_behind_more(self):
        html = draw(item())
        f, main = Folded(html), re.findall(r'<button class="primary"[^>]*>(.*?)</button>', html)
        self.assertEqual(main[0], "Done")
        self.assertIn("Stop this run", f.seen)
        for part in ("Leave this step out", "Show the run"):
            self.assertIn(part, f.folded)

    def test_choices_text_and_files(self):
        now = {"choices": ["Right", BAD], "ask": "What is missing?", "files": [{"name": "a.md", "text": f"**bold** {BAD}"}, {"name": "b.csv", "text": BAD}, {"name": "c.txt", "text": "", "error": "there is no file c.txt"}]}
        html = draw(item(now=now))
        self.assertNotIn("<img", html)
        self.assertIn("<b>bold</b>", html.replace("strong>", "b>"))
        at = [html.index(x) for x in ("a.md", "there is no file c.txt", "What is missing?", ">Right<")]
        self.assertEqual(at, sorted(at))
        self.assertIn("bold", Folded(html).seen)  # to read them is the step, so they are open
        self.assertNotIn(">Done<", html)

    def test_each_state_has_its_own_buttons(self):
        four = ["again", "finished", "skip", "stop"]
        failed = Folded(draw(item("failed", four, {"out": f"line\n{BAD}"}, action="A step failed: Look at it")))
        self.assertIn("Run again", failed.seen)
        self.assertIn(BAD, failed.seen)  # as text
        self.assertIn("I did it myself", failed.folded)
        unsure = Folded(draw(item("unsure", four)))
        self.assertIn("It finished, go on", unsure.seen)
        self.assertIn("Run again", unsure.seen)
        off = Folded(draw(item("off", ["stop"])))
        self.assertIn("Read it and turn it on", off.seen)
        self.assertIn("Stop this run", off.seen)
        alone = Folded(draw(item("unsure", ["stop"], turn="claude", why="The program of this step still runs")))
        self.assertIn("The program of this step still runs", alone.seen)
        self.assertNotIn("It finished", alone.seen)

    def test_no_buttons_that_make_no_sense_on_a_run(self):
        for i in (item(), item("failed", ["again", "stop"]), item("running", ["stop"], turn="claude")):
            html = draw(i)
            for wrong in ("I did this", "Mark as done", ">Skip<", "Not explained yet", "In plain words"):
                self.assertNotIn(wrong, html)

    def test_a_click_that_was_taken_leaves_nothing_to_press_again(self):
        """Between the click and the next step the item still has the buttons of the old step. A second click could run a step twice."""
        for state in ("you", "unsure", "failed", "off"):
            html = draw(item(state, ["done", "again", "finished", "skip", "stop"], turn="claude", action="Going on"))
            self.assertNotIn("data-wfstep", html, state)
            self.assertIn("Stop this run", html)
        self.assertIn("data-wfstep", draw(item("assistant", ["done", "skip", "stop"], turn="claude")))  # that step really is open

    def test_the_name_of_a_step_is_never_translated(self):
        i = item(action="Look at it")
        i["step_list"][0]["name"] = "Settings"
        self.assertIn("<span data-raw>Settings</span>", draw(i))

    def test_stop_and_always_ask_once_more_in_the_page(self):
        self.assertNotIn('data-wfstep="stop"', draw(item()))
        self.assertIn('data-wfstep="stop"', draw(item(), "sure='stop:report-1'"))
        send = {"id": "report-1-read", "do": "Upload it", "to": "the team folder", "text": "Runs: x", "hash": "t"}
        waits = item("allow", ["always", "skip", "stop"], send=send)
        html = draw(waits)
        self.assertIn(">Allow<", html)
        self.assertIn("Always allow this step", Folded(html).folded)
        self.assertNotIn("data-wfalways", html)
        self.assertIn('data-wfalways="yes"', draw(waits, "sure='always:report-1'"))
        self.assertNotIn("Always allow this step", draw(waits, workflows=[flow(on="changed", hash="h2")]))  # this run has other files than the ones on the page

    def test_what_a_run_sends(self):
        i = item(now={"gives": ["total"], "ask": "What?"})
        step = {"type": "flow_step", "key": "report-1", "step": "read"}
        sent = lambda **d: press(i, flow(), "report-1", step="read", **d)
        self.assertEqual(sent(wfstep="done", choice="Right"), [{**step, "how": "done", "choice": "Right", "text": "my words"}])
        self.assertEqual(sent(wfstep="stop")[0]["how"], "stop")
        self.assertEqual(sent(wfstep="finished")[0]["values"], {"total": "7"})
        self.assertEqual(press(i, flow(), "report-1", wfalways="yes", id="report", step="read", hash="h1"), [{"type": "flow_always", "id": "report", "step": "read", "hash": "h1", "yes": True}])

    def test_it_finished_asks_for_what_the_next_steps_need(self):
        i = item("unsure", ["again", "finished", "stop"], {"gives": ["total"]})
        self.assertNotIn('data-wfstep="finished"', draw(i))
        html = draw(i, "sure='finished:report-1'")
        self.assertIn('data-d="give:report-1:read:total"', html)
        self.assertIn('data-wfstep="finished"', html)

    def test_what_a_run_did_is_shown_and_escaped(self):
        v = {"by": "at", "at": "2030-01-02T09:00:00", "ended": "", "day": "2030-01-01", "trial": True, "values": {"place": BAD}, "folder": "/x", "files": [{"name": "a.md"}], "flow_files": [{"name": "get.py", "text": BAD}],
             "steps": [{"id": "get", "name": "Collect", "do": "run", "state": "failed", "at": "2030-01-02T09:00:00", "why": BAD, "out": BAD, "values": {"total": BAD}},
                       {"id": "put", "name": "Share", "do": "run", "state": "done", "trial": {"do": "Upload it", "to": "the team folder", "text": BAD, "why": ""}}]}
        html = run(f"RUNS.k={json.dumps(v)};return runView('k')", ALL)
        self.assertNotIn("<img", html)
        for part in ("Planned for 2030-01-01, started 2030-01-02", "Would have sent:", "the team folder", "get.py", "What it printed"):
            self.assertIn(part, html)

    def test_the_reason_of_a_step_is_escaped(self):
        i = item()
        i["step_list"][0]["text"] = BAD
        self.assertNotIn("<img", draw(i))

    def test_a_run_needs_no_explanation_and_no_recap(self):
        self.assertEqual(explain.gaps({**item(), "from": "Workflow"}), [])
        self.assertTrue(recap._due({**item(why="x"), "run": None}, "English"))
        self.assertFalse(recap._due(item(why="x"), "English"))  # each would cost tokens, and its steps already say it


@unittest.skipUnless(shutil.which("node"), "needs node")
class Vietnamese(unittest.TestCase):
    def test_everything_drawn_here_is_translated(self):
        words = json.loads((CORE / "lang" / "vi.json").read_text(encoding="utf-8"))
        w = flow(inputs=[{"id": "place", "label": "Ort", "default": ""}], when=["daily 09:00", "last workday 14:00", "day 25 09:00", "mon,thu 10:00", "thu every 2 weeks from 2030-01-10 10:00", "weekdays", "New file: ~/in/*.csv"], last=[{"key": "x", "state": "done", "at": "2030-01-01T09:00:00"}])
        htmls = [page({**w, "on": on}, before="filling='try'") for on in ("on", "off", "new", "changed")] + [page(flow(on="broken", bad=["step get: there is no file a.py in the folder of the workflow"])), run("sel='workflows';return detail()", ALL, workflows=[])]
        four = ["again", "finished", "skip", "stop"]
        htmls += [draw(item(st, four, {"gives": ["total"]}), f"sure='{ask}:report-1'") for st in ("failed", "unsure", "off", "you") for ask in ("stop", "always", "finished")]
        texts = sorted({t.strip() for h in htmls for t in Texts(h).texts if re.search(r"[A-Za-z]{3}", t)})
        self.assertGreater(len(texts), 60)
        self.assertEqual([t for t in english(texts, words) if not re.fullmatch(r"(Script|Model|Name of .*|Look at it|Collect|\W*\d.*)", t)], [])


if __name__ == "__main__":
    unittest.main()
