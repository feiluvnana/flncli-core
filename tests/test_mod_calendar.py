"""The tool Calendar: which invitations become work, when one closes, and that nothing but listing is possible. The answers of the small model are made up."""
import datetime
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import home  # noqa: F401  a made-up setup, before the program is imported
import config
import loader
import slack
import watch

NOW = datetime.datetime.now().replace(hour=9, minute=0, second=0, microsecond=0)


def event(id_, days=1, answer="needsAction", hour=15, **more):
    at = (NOW + datetime.timedelta(days=days)).replace(hour=hour)
    return {"id": id_, "summary": f"Talk {id_}", "status": "confirmed", "eventType": "DEFAULT", "htmlLink": f"https://calendar.example/{id_}", "organizer": {"email": "kim@example.com"}, "start": {"dateTime": at.astimezone().isoformat()},
            "attendees": [{"email": "a@example.com", "responseStatus": "needsAction"}, *([{"email": "me@example.com", "self": True, "responseStatus": answer}] if answer else [])], **more}


class Calendar(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(self.clean)
        self.works = True
        for p in (mock.patch.dict(config.CFG), mock.patch.object(config, "STATE", self.tmp), mock.patch.object(loader, "FILE", self.tmp / config.NAME), mock.patch.object(loader, "OWN", self.tmp / "own"),
                  mock.patch.object(loader.shutil, "which", lambda name: f"/bin/{name}"), mock.patch.object(loader, "working", lambda when=None: self.works), mock.patch.object(slack, "turn", self.turn)):
            p.start()
            self.addCleanup(p.stop)
        self.clean()
        config.CFG.clear()
        config.CFG.update({"modules": {"calendar": {"on": True}}})
        self.events, self.calls, self.said = [], [], None

    def clean(self):
        for d in (loader._code, loader.errors, loader._next, loader._answers):
            d.clear()
        loader._found = None

    def turn(self, prompt, cwd, tool, what):
        self.calls.append((prompt, tool, what))
        text = self.said if self.said is not None else json.dumps({"accessRole": "owner", "events": self.events})
        return [{"type": "system"}, {"type": "user", "message": {"content": [{"type": "tool_result", "content": [{"type": "tool_reference"}]}, {"type": "tool_result", "content": text}]}}, {"type": "result", "result": "done"}]

    def read(self, again=False):
        if again and (f := self.tmp / "calendar" / "shown.json").exists():
            f.write_text(json.dumps({**json.loads(f.read_text()), "at": 1}))
        return watch.from_modules(force=True)["calendar"]()

    def test_what_comes(self):
        self.events = [event("a"), event("b", answer="accepted", hour=10), event("c", answer="declined", hour=11), event("own", answer="", hour=12), event("gone", status="cancelled"), event("away", eventType="OUT_OF_OFFICE"),
                       event("d1", days=2, recurringEventId="d"), event("d2", days=9, recurringEventId="d", summary="Talk d1"), event("d3", days=5, recurringEventId="other part of it", summary="Talk d1"), event("all", days=3, start={"date": "2030-01-02"}), {"id": "odd", "start": {"dateTime": "x"}}]
        rows = self.read()
        asks = [x for x in rows.values() if x["kind"] in ("ask", "choice")]
        self.assertEqual([x["title"].split(" (")[0] for x in asks], ["Answer the invitation: Talk a", "Answer the invitation: Talk d1", "Answer the invitation: Talk all"])
        self.assertEqual([(x["kind"], x["named"], x["by"], x["from"]) for x in asks], [("ask", True, "kim@example.com", "Calendar"), ("choice", False, "kim@example.com", "Calendar"), ("ask", True, "kim@example.com", "Calendar")])
        self.assertEqual(asks[1]["sig"], "open")  # its next day is no news
        day = (NOW + datetime.timedelta(days=1)).date()
        self.assertEqual([x["title"] for x in rows.values() if x["kind"] == "fyi"], [f"Meetings on {day}: 10:00 Talk b · 12:00 Talk own · 15:00 Talk a"])
        self.assertEqual(watch.usable(rows)[1], [])

    def test_the_page_gets_what_another_process_read(self):
        self.events = [event("a")]
        first = self.read()
        self.assertIsNone(self.read())
        self.clean()  # a new process: the module is loaded again
        self.assertEqual(self.read(), first)
        self.assertIsNone(self.read())
        self.assertEqual(len(self.calls), 1)

    def test_it_can_only_list(self):
        self.read()
        self.assertEqual([x[1:] for x in self.calls], [("mcp__claude_ai_Google_Calendar__list_events", "calendar")])

    def test_an_answer_closes_it(self):
        self.events = [event("a"), event("b")]
        first = {x["ref"]: x for x in self.read().values() if x["kind"] == "ask"}
        self.events = [event("a", answer="accepted"), event("b")]
        rows = self.read(again=True).values()
        over = [x for x in rows if x.get("settled")]
        self.assertEqual([(first[x["ref"]]["title"].split(" (")[0], x["url"]) for x in over], [("Answer the invitation: Talk a", "https://calendar.example/a")])
        self.assertEqual(len([x for x in rows if x.get("kind") == "ask"]), 1)
        self.assertEqual(len([x for x in self.read(again=True).values() if x.get("settled")]), 1)  # said again: the look before may have been by `flncli check`
        f = self.tmp / "calendar" / "shown.json"
        d = json.loads(f.read_text())
        f.write_text(json.dumps({**d, "over": {k: {**x, "at": 1} for k, x in d["over"].items()}}))
        self.assertFalse([x for x in self.read(again=True).values() if x.get("settled")])

    def test_a_meeting_that_is_over_does_not_change_the_list_of_the_day(self):
        now = datetime.datetime.now().astimezone().replace(second=0, microsecond=0)
        at = lambda minutes: {"dateTime": (now + datetime.timedelta(minutes=minutes)).isoformat()}
        self.events = [event("a", start=at(-1), end=at(0))]
        rows = list(self.read().values())
        self.assertFalse([x for x in rows if x["kind"] == "ask"])  # nobody answers a meeting that is over
        self.assertEqual([x["day"] for x in rows if x["kind"] == "fyi"], [(now - datetime.timedelta(minutes=1)).date().isoformat()] if now.hour or now.minute else [])
        self.assertIn('T00:00:00', self.calls[0][0])

    def test_it_is_read_a_few_times_a_day_and_in_work_hours(self):
        self.works = False
        self.assertIsNotNone(self.read())  # the first time at once
        self.assertIsNone(self.read(again=True))
        self.works = True
        self.assertIsNotNone(self.read(again=True))
        self.assertIsNone(self.read())
        self.assertEqual(len(self.calls), 2)

    def test_an_answer_that_cannot_be_read_closes_nothing(self):
        self.events = [event("a")]
        self.read()
        self.said = "Error: not connected"
        with self.assertRaisesRegex(RuntimeError, "connection"):
            self.read(again=True)
        self.said = None
        self.assertFalse([x for x in self.read(again=True).values() if x.get("settled")])

    def test_text_of_others_is_only_a_title(self):
        self.events = [event("a", summary="Hi\n\x1b[31m" + "x" * 500, htmlLink="javascript:alert(1)")]
        x = next(iter(self.read().values()))
        self.assertTrue(x["title"].isprintable() and len(x["title"]) < 190 and x["url"] == "")


if __name__ == "__main__":
    unittest.main()
