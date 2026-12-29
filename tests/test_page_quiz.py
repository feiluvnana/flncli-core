"""The questions on the page, drawn in node with made-up data: they stay open, and nothing offers to throw them away."""
import json
import shutil
import unittest
from pathlib import Path

import home  # noqa: F401  a made-up setup, before the program is imported
from test_page_modules import ALL, Texts, english, run

Q = {"id": "q1", "question": "What does `total` return?", "choices": ["`0`", "`None`"]}


def task(key, **more):
    return {"key": key, "title": f"Task {key}", "stage": "done", "turn": "done", "group": "done", "label": None, "tally": {"total": 1, "open": 1, "right": 0, "first": 0}, "challenge": {"items": [Q]}, **more}


@unittest.skipUnless(shutil.which("node"), "needs node")
class Page(unittest.TestCase):
    def test_a_finished_task_keeps_its_questions_open(self):
        page = run("sel='challenge';const all=detail();sel='W-1';return[all,detail()]", ALL, items=[task("W-1")])
        self.assertIn("About your tasks", page[0])
        self.assertIn("1 not answered", page[0])
        self.assertIn('data-k="quiz:W-1"', page[1])

    def test_a_skipped_mark_from_before_hides_nothing(self):
        page = run("sel='quiz:W-1';return detail()", ALL, items=[task("W-1", challenge={"items": [Q], "skipped": "2030-01-01"})])
        self.assertIn('data-pickq="q1"', page)
        self.assertNotIn("skipquiz", page)

    def test_only_a_task_that_waits_there_can_go_on(self):
        page = run("sel='quiz:W-1';return detail()", ALL, items=[task("W-1", stage="quiz", turn="you", group="you")])
        self.assertIn('id="skipquiz">Go on, answer later', page)

    def test_a_task_in_the_archive_can_be_opened(self):
        old = {k: v for k, v in task("W-9", archived=True).items() if k != "challenge"}
        code = "sel='quiz:W-9';const a=detail();TALK[sel]={key:'W-9',challenge:{items:[" + '{"id":"q1","question":"What?","choices":["a","b"]}' + "]}};const b=detail();sel='challenge';return[a,b,detail()]"
        wait, page, all_ = run(code, ALL, quizzes=[old])
        self.assertNotIn("data-pickq", wait)
        self.assertIn('data-pickq="q1"', page)
        self.assertIn('data-k="quiz:W-9"', all_)

    def test_answered_questions_can_be_taken_again(self):
        q = lambda i, v: {**Q, "id": f"q{i}", "verdict": v, "right": "`0`", "why": "So", "remember": "It"}
        draw = lambda *v: run("sel='quiz:W-1';return detail()", ALL, items=[task("W-1", tally={"total": 2, "open": 0, "right": v.count("pass"), "first": 0}, challenge={"items": [q(i, x) for i, x in enumerate(v)], "rounds": [{"at": "2030-01-02T10:00", "right": 1, "total": 2}]})])
        self.assertIn('data-redo="all"', draw("pass", "wrong"))
        self.assertIn('data-redo="missed"', draw("pass", "wrong"))
        self.assertIn("(2030-01-02)", draw("pass", "wrong"))
        self.assertNotIn('data-redo="missed"', draw("pass", "pass"))
        self.assertNotIn("data-redo", run("sel='quiz:W-1';return detail()", ALL, items=[task("W-1")]))

    def test_the_count_is_said_in_vietnamese(self):
        words = json.loads((Path(home.CORE) / "lang" / "vi.json").read_text(encoding="utf-8"))
        self.assertEqual(words.get("{0} not answered"), "{0} câu chưa trả lời")  # without its own line, "{0} answered" was used for it
        page = run("sel='quiz:W-1';return detail()", ALL, items=[task("W-1")])
        self.assertNotIn("0 of 1 right", page)  # nothing is answered yet, so there is no score

    def about(self, **more):
        return {"key": "project-1", "title": "What an empty cart costs", "stage": "done", "group": "done", "archived": True, "tally": {"total": 1, "open": 1, "right": 0}, "project": {"name": "me/shop", "dir": "/x", "place": "cart.py"}, **more}

    def test_a_set_about_a_project_is_told_apart_from_the_tasks(self):
        code = "sel='challenge';const all=detail(),left=mods().find(m=>m.id==='challenge').list();sel='quiz:project-1';TALK[sel]={key:'project-1',challenge:{items:[" + json.dumps(Q) + "]}};return[all,left,detail()]"
        all_, left, one = run(code, ALL, items=[task("W-1")], quizzes=[self.about()], more_questions="on")
        mine, about = all_[all_.index("About your tasks"):all_.index("About the project")], all_[all_.index("About the project"):]
        self.assertTrue('"quiz:W-1"' in mine and '"quiz:project-1"' not in mine)
        self.assertTrue('"quiz:project-1"' in about and '"quiz:W-1"' not in about)
        self.assertEqual(left.count("About the project"), 1)
        self.assertIn("me/shop", one)
        self.assertIn('data-pickq="q1"', one)
        self.assertNotIn("in the archive", one)

    def test_after_the_click_the_page_shows_where_it_stands(self):
        q = {**Q, "verdict": "pass", "right": "`0`", "why": "So", "remember": "It", "proof": [{"path": "a/<b>.py", "line": 12, "text": "return 0"}]}
        page = run("sel='quiz:project-1';TALK[sel]={key:'project-1',challenge:{items:[" + json.dumps(q) + "]}};return detail()", ALL, quizzes=[self.about(tally={"total": 1, "open": 0, "right": 1})])
        self.assertIn("a/&lt;b&gt;.py:12</code>", page)

    def test_the_button_is_there_only_when_it_can_be_used(self):
        draw = lambda **more: run("sel='challenge';return detail()", ALL, **more)
        self.assertIn('id="quizmore"', draw(more_questions="on"))
        self.assertIn("is writing new questions", draw(more_questions="writing"))
        self.assertIn("when it is open", draw(more_questions="writing", listening=False))
        self.assertNotIn("quizmore", draw(more_questions="writing"))
        for off in ("", None):  # turned off, or a server from before
            self.assertNotIn("About the project", draw(more_questions=off))

    def test_the_button_asks_the_server(self):
        got = run("const got=[];globalThis.fetch=async(p,o)=>{if(o?.body)got.push(JSON.parse(o.body));return{ok:true,status:200,json:async()=>({})}};const b={id:'quizmore',dataset:{},closest:q=>q==='button'?b:null};await clicks.reduce((p,f)=>p.then(()=>f({target:b})),Promise.resolve());return got", ALL, more_questions="on")
        self.assertIn({"type": "more_questions"}, got)

    def test_the_new_texts_are_in_vietnamese(self):
        words = json.loads((Path(home.CORE) / "lang" / "vi.json").read_text(encoding="utf-8"))
        for more in ({"more_questions": "on"}, {"more_questions": "writing"}, {"more_questions": "writing", "listening": False}):
            texts = Texts(run("sel='challenge';return detail()", ALL, items=[task("W-1")], quizzes=[self.about()], **more)).texts
            self.assertGreater(len(texts), 4)
            self.assertEqual(english(texts, words), [])


if __name__ == "__main__":
    unittest.main()
