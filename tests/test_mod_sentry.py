"""The tool Sentry: which errors become work or an offer, when an item closes, and what is said when the program fails. The program is a made-up one."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import home  # noqa: F401  a made-up setup, before the program is imported
import board
import config
import loader
import watch


def error(id_, sub="new", users=0, **more):
    return {"id": str(id_), "shortId": f"SHOP-{id_}", "title": f"TypeError {id_}", "permalink": f"https://shop.sentry.example/issues/{id_}/", "status": "unresolved", "substatus": sub, "userCount": users, "count": "9", "assignedTo": None, **more}


class Sentry(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(self.clean)
        for p in (mock.patch.dict(config.CFG), mock.patch.object(config, "STATE", self.tmp), mock.patch.object(loader, "FILE", self.tmp / config.NAME), mock.patch.object(loader, "OWN", self.tmp / "own"),
                  mock.patch.object(loader.shutil, "which", lambda name: f"/bin/{name}")):
            p.start()
            self.addCleanup(p.stop)
        self.clean()
        self.use(projects=["shop/web", "shop/api"])
        self.mine, self.new, self.ended, self.calls, self.code, self.wrap = [], [], [], [], 0, lambda rows: {"data": rows, "hasMore": False, "hasPrev": False}

    def clean(self):
        for d in (loader._code, loader.errors, loader._next, loader._answers):
            d.clear()
        loader._found = None

    def use(self, **values):
        config.CFG.clear()
        config.CFG.update({"modules": {"sentry": {"on": True, **values}}})

    def program(self, args, **more):
        self.assertEqual((more["stdin"], more["encoding"], more["env"]["SENTRY_CLI_NO_TELEMETRY"]), (subprocess.DEVNULL, "utf-8", "1"))
        self.assertGreater(more["timeout"], 0)
        self.calls.append(args[1:])
        if args[1:3] == ["auth", "status"]:
            return subprocess.CompletedProcess(args, self.code, json.dumps({"authenticated": True, "verification": {"success": True}}), "")
        query = args[args.index("-q") + 1]
        rows = self.mine if "assigned:me" in query else self.new if "substatus:[new,regressed,escalating]" in query else [x for x in self.ended if x["id"] in query]
        return subprocess.CompletedProcess(args, self.code, "" if self.code else json.dumps(self.wrap(rows)), "warn: x\nError: the project was not found\n" if self.code else "")

    def read(self):
        with mock.patch("subprocess.run", self.program):
            return watch.from_modules(force=True)["sentry"]()

    def short(self):
        return {k: (x.get("settled") or x["kind"], x.get("why")) for k, x in self.read().items()}

    def test_what_comes(self):
        self.mine = [error(1, "ongoing", 5)]
        self.new = [error(1), error(2, users=12), error(3, "regressed", 1), error(4, "escalating"), error(5, "ongoing", 99), error(6, users=3, assignedTo={"type": "user", "id": "7"}), error(7, assignedTo={"type": "team", "id": "8"})]
        rows = self.read()
        self.assertEqual({k: x.get("why") for k, x in rows.items()}, {"issue:sentry-SHOP-1": None, "choice:sentry-SHOP-2": "New error, 12 users", "choice:sentry-SHOP-3": "Was solved and came back, 1 user", "choice:sentry-SHOP-4": "Happens much more often now", "choice:sentry-SHOP-7": "New error"})
        self.assertEqual(watch.usable(rows)[1], [])
        self.assertEqual([c[:3] for c in self.calls], [["issue", "list", "shop/web,api"]] * 2)
        words = loader.words("vi")
        self.assertTrue(all(w in words for w in ("New error", "New error, {0} users", "Was solved and came back, 1 user", "Resolved in Sentry", "Archived in Sentry")))
        self.wrap = lambda rows: rows  # an answer that is only the list
        self.assertEqual(self.read(), rows)

    def test_what_grows_fast_comes_with_few_users_too(self):
        self.use(projects=["shop/web"], users=5)
        self.new = [error(1, users=4), error(2, users=5), error(3, "regressed", 1), error(4, "escalating")]
        self.assertEqual(list(self.read()), ["choice:sentry-SHOP-2", "choice:sentry-SHOP-4"])

    def test_no_flood(self):
        self.new = [error(n, users=100 - n) for n in range(1, 31)]
        self.assertEqual(len(self.read()), 10)
        self.new = [error(n, users=200 - n) for n in range(40, 60)] + self.new  # later the same day: those of before stay, and nothing is added
        self.assertEqual(set(self.short()), {f"choice:sentry-SHOP-{n}" for n in range(1, 11)})
        self.use(projects=["shop/web"], users=95)
        self.assertEqual(len(self.read()), 5)

    def test_what_is_finished_closes_and_can_come_back(self):
        self.mine, self.new = [error(1)], [error(2), error(3)]
        self.read()
        self.mine, self.new, self.ended = [], [error(3)], [error(1, status="resolved"), error(2, status="ignored")]
        for _ in range(2):  # said again each time, so a crash loses nothing
            self.assertEqual(self.short(), {"choice:sentry-SHOP-3": ("choice", "New error"), "over:sentry-SHOP-1": ("Resolved in Sentry", None), "over:sentry-SHOP-2": ("Archived in Sentry", None)})
        self.new, self.ended = [error(1, "regressed")], []
        self.assertIn("choice:sentry-SHOP-1.2", self.read())
        self.ended = [error(3, "ongoing")]  # only older now: nothing closes
        self.assertNotIn("over:sentry-SHOP-3", self.read())

    def test_the_item_of_a_finished_error_closes_unless_work_began(self):
        page, item = board.Github(), lambda n: board.load(board.SD / f"sentry-SHOP-{n}.json")
        self.addCleanup(lambda: [(board.SD / f"sentry-SHOP-{n}.json").unlink(missing_ok=True) for n in (1, 2, "1.2")])
        board.SD.mkdir(parents=True, exist_ok=True)
        self.new = [error(1), error(2)]
        page.tell(list(self.read().values()))
        self.assertEqual([(item(n)["stage"], item(n)["why"]) for n in (1, 2)], [("candidate", "New error")] * 2)
        with board.locked("sentry-SHOP-2") as s:
            s.update(stage="code", turn="claude")
        self.new, self.ended = [], [error(1, status="resolved"), error(2, status="resolved")]
        page.close(self.read())
        self.assertEqual([(item(n)["stage"], item(n)["action"]) for n in (1, 2)], [("done", "Resolved in Sentry"), ("code", "TypeError 2")])
        self.new, self.ended = [error(1, "regressed")], []
        for skipped in (True, False):  # what the user skipped stays away
            with board.locked("sentry-SHOP-1") as s:
                s["skipped"] = skipped
            page.tell([x for x in self.read().values() if "kind" in x])
            self.assertEqual(item("1.2").get("stage"), None if skipped else "candidate")
        self.assertEqual((item("1.2")["why"], item(1)["stage"]), ("Was solved and came back", "done"))

    def test_texts_of_others_are_one_line(self):
        self.new = [error(1, title="Bad\n\u202e" + "x" * 500, permalink="javascript:alert(1)")]
        x = self.read()["choice:sentry-SHOP-1"]
        self.assertEqual((len(x["title"]), x["title"][:5], x["title"].isprintable(), x["url"]), (200, "Bad x", True, ""))

    def test_failures_say_what_to_do(self):
        for self.code, text in ((10, "sentry auth login"), (11, "sentry auth login"), (23, "Error: the project was not found")):
            with self.assertRaisesRegex(RuntimeError, text):
                self.read()
        with mock.patch("subprocess.run", side_effect=self.program):
            self.code = 12
            self.assertIn("sentry auth login", str(loader.check()))
            self.code = 0
            self.assertIn((True, "sentry", "logged in"), loader.check())
        for self.wrap in (lambda rows: {"error": "x"}, lambda rows: [{"other": 1}]):
            with self.assertRaisesRegex(RuntimeError, "could not be read"):
                self.read()
        for projects, text in (([], "no project is chosen"), (["--help"], "organization/project"), (["shop/web -q x"], "organization/project")):
            self.use(projects=projects)
            self.calls.clear()
            with self.assertRaisesRegex(RuntimeError, text):
                self.read()
            self.assertEqual(self.calls, [])

    def test_it_is_off_at_first(self):
        config.CFG.clear()
        self.assertFalse(loader.on("sentry"))


if __name__ == "__main__":
    unittest.main()
