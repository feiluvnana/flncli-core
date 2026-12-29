"""The tab "What to do" of one item, drawn in node with made-up data: what comes first, what is folded and which buttons are there."""
import html.parser
import re
import shutil
import unittest

from test_page_modules import ALL, run

RECAP = {"url": "https://example.com/1", "recap": {"recap:English": "What it is about"}}


def draw(**more):
    item = {"key": "W-1", "title": "Fix", "stage": "action", "turn": "you", "action": "Do the thing", "label": None, "tally": {"total": 0, "open": 0}, **more}
    return run("sel='W-1';return detail()", ALL, items=[item])


class Folded(html.parser.HTMLParser):
    """The texts inside a closed <details>, and those a person sees at once."""
    def __init__(self, page):
        super().__init__()
        self.open, self.folded, self.seen = [], "", ""
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        if tag == "details":
            self.open.append("open" in dict(attrs))

    def handle_endtag(self, tag):
        if tag == "details":
            self.open.pop()

    def handle_data(self, text):
        if all(self.open):
            self.seen += text + "\n"
        else:
            self.folded += text + "\n"


@unittest.skipUnless(shutil.which("node"), "needs node")
class Todo(unittest.TestCase):
    def in_order(self, page, *parts):
        at = [page.find(p) for p in parts]
        self.assertNotIn(-1, at, parts)
        self.assertEqual(at, sorted(at), parts)

    def test_every_step_of_an_open_item_is_seen(self):
        for n in (5, 10):
            steps = [{"id": f"s{i}", "name": f"Part {i}.", "text": "", "state": "past" if i < 3 else "skipped" if i == 3 else "now" if i == 4 else "next"} for i in range(n)]
            page = draw(stage="code", step_list=steps)
            seen = Folded(page).seen
            self.assertEqual(re.findall(r"Part \d+\.", seen), [s["name"] for s in steps])
            self.assertEqual(len(re.findall(r'aria-current="step"[^>]*>.*?Part 4\.', page)), 1)
        self.assertNotIn("Part 1.", Folded(draw(stage="done", turn="done", step_list=steps)).seen)  # over, so there one line is enough

    def test_the_next_action_comes_before_the_recap(self):
        page = draw(**RECAP)
        self.in_order(page, "Do the thing", "In plain words")
        self.assertIn("What it is about", Folded(page).folded)
        for more in ({"stage": "candidate"}, {"stage": "done", "turn": "done"}):  # here reading it is the point
            page = draw(**RECAP, **more)
            self.in_order(page, "In plain words", "Do the thing")
            self.assertIn("What it is about", Folded(page).seen)

    def test_only_required_steps_come_before_the_action(self):
        must, could = {"id": "a", "text": "Pay it", "day": "2030-01-08"}, {"id": "b", "text": "Could also", "optional": True}
        self.in_order(draw(todo=[must]), "Pay it", "Do the thing")
        self.in_order(draw(todo=[could]), "Do the thing", "Could also")
        over = draw(todo=[{**must, "done": "2030"}, {**must, "id": "c", "skipped": "2030"}])
        self.assertNotIn("Pay it", over)

    def test_only_what_works_is_folded_while_tests_are_open(self):
        rows = [{"id": str(n), "do": f"Try {n}.", "expect": "x", "result": r} for n, r in enumerate(("pass", "fail", None, "pass"))]
        page = Folded(draw(stage="test", tests=rows))
        self.assertEqual((re.findall(r"Try \d\.", page.seen), re.findall(r"Try \d\.", page.folded)), (["Try 1.", "Try 2."], ["Try 0.", "Try 3."]))
        self.assertIn("2 tried", page.folded)
        page = Folded(draw(stage="test", tests=[r for r in rows if r["result"]]))
        self.assertEqual((re.findall(r"Try \d\.", page.seen), re.findall(r"Try \d\.", page.folded)), (["Try 0.", "Try 1.", "Try 3."], []))
        works = [r for r in rows if r["result"] == "pass"]
        self.assertEqual(re.findall(r"Try \d\.", Folded(draw(stage="review", turn="others", tests=works)).seen), [])  # nobody has to try it again
        self.assertEqual(re.findall(r"Try \d\.", Folded(draw(stage="review", turn="others", tests=rows)).seen), ["Try 1.", "Try 2."])
        self.assertEqual(re.findall(r"Try \d\.", Folded(draw(stage="test", tests=works)).seen), ["Try 0.", "Try 3."])

    def test_a_title_is_not_said_twice(self):
        title, hint = "Mai asks for a review of the export when there is time", "Read the message, then do what it asks"
        for action, again in ((title, True), (title[:30], True), (title[:30] + "…", True), ("Answer Mai", False)):
            page = draw(title=title, action=action, url="https://example.com/m")
            self.assertEqual((hint in page, Folded(page).seen.count(action) > 1), (again, False), action)
        self.assertNotIn(hint, draw(title=title, action=title, stage="code"))
        own = Folded(draw(title="Pay the bill", action="Pay the bill", **{"from": "You"})).seen  # nobody wrote a message
        self.assertNotIn(hint, own)
        self.assertIn('Do it, then press "I did this"', own)
        self.assertIn("\nI did this\n", own)  # the button that it names

    def test_a_due_date_and_a_later_day_are_two_fields(self):
        page = draw(due="2030-01-08")
        self.assertRegex(page, r'<span>Due</span> <input type="date" id="dueday"[^>]*value="2030-01-08"')
        self.assertRegex(page, r'<span>Put off until</span> <input type="date" id="laterday"')
        for more in ({"auto": True}, {"run": {"flow": "x", "buttons": []}}, {"stage": "done", "turn": "done"}):
            self.assertNotIn('id="dueday"', draw(**more), more)

    def test_every_look_of_the_status_has_a_picture(self):
        for more in ({}, {"turn": "claude"}, {"turn": "others"}, {"stage": "done"}, {"stage": "candidate"}, {"fyi": True, "turn": "others"}, {"stage": "done", "skipped": True}, {"later": "2099-01-01", "turn": "others"}):
            for page in (draw(**more), run("return list()", ALL, items=[{"key": "W-1", "title": "Fix", "stage": "action", "turn": "you", "action": "Do", "tally": {}, **more}])):
                self.assertNotIn('d="undefined"', page, more)

    def test_a_message_shows_the_name_without_reading_and_team(self):
        long = "Ann Lee（アン　リー）/Shop（web）: please review the cart"
        name = lambda title, source: run(f"return nameOf({{title:{title!r},from:{source!r}}})", ALL)
        self.assertEqual(name(long, "Slack"), "Ann Lee: please review the cart")
        self.assertEqual(name("Ann: please", "Slack"), "Ann: please")
        self.assertEqual(name(long, "GitHub"), long)

    def test_how_to_do_it_is_for_the_one_who_does_it(self):
        self.assertIn("Open the app", draw(how=["Open the app"]))
        self.assertNotIn("Open the app", draw(how=["Open the app"], stage="review", turn="others"))

    def test_only_an_own_action_can_be_given(self):
        there = lambda **more: 'data-give="W-1"' in draw(**more)
        self.assertTrue(there())
        send = {"do": "Post", "to": "Mai", "text": "Hello", "mark": "m", "allowed": False}
        for more in ({"auto": True}, {"stage": "code"}, {"stage": "candidate"}, {"stage": "done"}, {"turn": "claude"}, {"turn": "others"}, {"send": send}, {"question": {"text": "Which day?"}}, {"nudge": 3}, {"digest": "1"}):
            with self.subTest(more):
                self.assertFalse(there(**more))

    def test_what_the_user_did_can_be_skipped_too(self):
        beside = lambda page: re.findall(r'(I did this|I reminded them)</button><button[^>]*(data-[a-z]+="[^"]*")[^>]*>Skip', page)
        steps = [{"id": i, "text": f"Step {i}"} for i in "ab"]
        for more, want in (({}, [("I did this", 'data-close="skipped"')]), ({"nudge": 3}, [("I reminded them", 'data-nudge="skipped"')]),
                           ({"stage": "code", "todo": steps}, [("I did this", f'data-skiptodo="{i}"') for i in "ab"])):
            page = draw(**more)
            self.assertEqual(beside(page), want)
            self.assertEqual(len(re.findall("I did this|I reminded them", page)), len(want))


if __name__ == "__main__":
    unittest.main()
