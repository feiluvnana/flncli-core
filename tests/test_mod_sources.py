"""The modules github, slack, feeds, notify and usage: old keys, on and off, and what slack.py and ready.py read."""
import datetime
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import home
import config
import loader
import ready
import slack

NAMES = ("feeds", "github", "notify", "slack", "usage")
SWITCH = {"github": "github_on", "slack": "slack_on", "notify": "notify", "usage": "usage_on"}
OLD = {"settings": {"github_on": False, "slack_on": True, "notify": False, "usage_on": False, "review_days": 4, "slack_minutes": 30, "quiet_from": 22, "quiet_to": 6},
       "github_probe": "repos/team/shop", "slack_groups": ["S1"], "slack_named_only": ["C9"], "slack_bots": ["U9"],
       "watch": [{"folder": "inbox", "name": "Box", "kind": "issue"}, {"rss": "https://example.com/feed.xml"}]}
# module.key: (default, value in OLD, lowest, highest)
KEYS = {"github.review_days": (1, 4, 0, 60), "github.probe": ("", OLD["github_probe"]), "slack.minutes": (10, 30, 5, 240), "slack.groups": ([], ["S1"]), "slack.named_only": ([], ["C9"]),
        "slack.bots": ([], ["U9"]), "feeds.places": ([], OLD["watch"]), "notify.quiet_from": (21, 22, 0, 24), "notify.quiet_to": (8, 6, 0, 24)}


class Case(unittest.TestCase):
    """The real modules with a made-up flncli.json. Every program counts as installed."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(self.clean)
        self.found = {"gh", "claude"}
        for p in (mock.patch.dict(config.CFG), mock.patch.object(loader, "FILE", self.tmp / config.NAME), mock.patch.object(loader, "OWN", self.tmp / "own"),
                  mock.patch.object(loader.shutil, "which", lambda name: f"/bin/{name}" if name in self.found else None), mock.patch.dict(slack.due, {"at": 0.0})):
            p.start()
            self.addCleanup(p.stop)
        self.clean()
        self.config({})

    def clean(self):
        for d in (loader._code, loader.errors, loader._answers):
            d.clear()
        loader._found = None

    def config(self, cfg):
        loader.FILE.write_text(json.dumps(cfg), encoding="utf-8")
        config.CFG.clear()
        config.CFG.update(json.loads(json.dumps(cfg)))

    def replace(self, name):
        """The user's own module with the name of a built-in one, and their yes to it."""
        folder = loader.OWN / name
        folder.mkdir(parents=True)
        (folder / "module.json").write_text(json.dumps({"title": "Mine", "about": "For a test."}), encoding="utf-8")
        loader.refresh()
        self.config({**OLD, "modules": {name: {"on": "own"}}})
        self.assertTrue(loader.on(name))


class Settings(Case):
    def test_a_new_setup_has_the_defaults_of_before(self):
        self.assertEqual({k: loader.setting(k) for k in KEYS}, {k: v[0] for k, v in KEYS.items()})
        self.assertEqual({n: loader.on(n) for n in NAMES}, {"feeds": True, "github": True, "notify": True, "slack": False, "usage": True})
        for name, old in SWITCH.items():
            self.assertEqual(loader.modules()[name]["on"], config.DEFAULTS[old])
        for k in ("github.review_days", "slack.minutes", "notify.quiet_from", "notify.quiet_to"):
            self.assertEqual(loader.setting(k), config.DEFAULTS[loader.modules()[k.split(".")[0]]["settings"][k.split(".")[1]]["was"].split(".")[1]])

    def test_the_old_keys_still_work_and_the_file_stays_as_it_is(self):
        self.config(OLD)
        before = loader.FILE.read_bytes()
        self.assertEqual({k: loader.setting(k) for k in KEYS}, {k: v[1] for k, v in KEYS.items()})
        self.assertEqual({n: loader.on(n) for n in NAMES}, {"feeds": True, "github": False, "notify": False, "slack": True, "usage": False})
        self.assertEqual([x for x in loader.check() if x[1] in NAMES], [])
        self.assertEqual(loader.FILE.read_bytes(), before)

    def test_the_new_place_wins(self):
        self.config({"settings": {**OLD["settings"], "github_on": True}, "slack_groups": ["S1"]})
        loader.save("github", {"on": False, "review_days": 0})
        loader.save("slack", {"groups": ["S2", "S3"]})
        self.assertEqual((loader.on("github"), loader.setting("github.review_days"), loader.setting("slack.groups")), (False, 0, ["S2", "S3"]))
        kept = json.loads(loader.FILE.read_text(encoding="utf-8"))
        self.assertEqual((kept["settings"]["github_on"], kept["slack_groups"]), (True, ["S1"]))

    def test_the_ranges_are_the_ones_of_before(self):
        for path, v in KEYS.items():
            name, key = path.split(".")
            if len(v) == 4:
                was = loader.modules()[name]["settings"][key]["was"].split(".")[1]
                for n, good in ((v[2] - 1, False), (v[2], True), (v[3], True), (v[3] + 1, False), (True, False)):
                    for save in (lambda: loader.save(name, {key: n}), lambda: config.SETTINGS[was](n)):  # the check of before gives the same answer
                        with self.subTest(path, n=n):
                            if good:
                                save()
                            else:
                                self.assertRaises(ValueError, save)

    def test_the_page_cannot_change_a_path(self):
        for name, new in (("github", {"probe": "user"}), ("feeds", {"places": [{"folder": "/"}]})):
            with self.assertRaisesRegex(ValueError, "only be changed"):
                loader.save(name, new)

    def test_a_missing_program_is_named(self):
        self.config(OLD)
        self.found.clear()
        self.assertEqual({n: loader.state(n) for n in ("github", "slack")}, {"github": ("off", ""), "slack": ("needs", "needs the program claude")})

    def test_every_connection_is_listed(self):
        self.assertEqual({n: [t[0] for t in loader.modules()[n]["talks"]] for n in NAMES},
                         {"feeds": ["The sites of your feeds"], "github": ["GitHub"], "notify": [], "slack": ["Slack", "claude", "GitHub"], "usage": []})


class Notify(Case):
    def at(self, hour):
        return loader.quiet(datetime.datetime(2030, 1, 7, hour, 30))

    def test_quiet_hours(self):
        for a, b, hours in ((21, 8, {*range(21, 24), *range(8)}), (1, 5, {1, 2, 3, 4}), (6, 6, set()), (0, 24, set(range(24))), (24, 0, set()), (22, 24, {22, 23})):
            with self.subTest(a=a, b=b):
                loader.save("notify", {"quiet_from": a, "quiet_to": b})
                self.assertEqual({h for h in range(24) if self.at(h)}, hours)
        self.assertEqual(loader.errors, {})

    def test_off_means_no_notifications(self):
        self.assertFalse(self.at(12))
        loader.save("notify", {"on": False})
        self.assertTrue(self.at(12))


class Feeds(Case):
    def test_the_sources_keep_their_names(self):
        """What was seen is stored under these names, so another name would make every old file news again."""
        self.config(OLD)
        self.assertEqual({k: f.__doc__ for k, f in ready.sources().items()}, {"Box": f"New files in {config.ROOT / 'inbox'}", "example.com": "New entries of https://example.com/feed.xml"})
        self.config({"modules": {"feeds": {"places": OLD["watch"]}}})
        self.assertEqual(list(ready.sources()), ["Box", "example.com"])

    def test_nothing_is_read_when_it_is_off_or_not_set(self):
        self.assertEqual(ready.sources(), {})
        self.config({**OLD, "modules": {"feeds": {"on": False}}})
        self.assertEqual(ready.sources(), {})

    def test_an_own_module_takes_its_place(self):
        self.replace("feeds")
        self.assertEqual(ready.sources(), {})

    def test_an_own_module_that_is_broken_silences_nothing(self):
        self.replace("feeds")
        self.replace("slack")
        for n in ("feeds", "slack"):
            (loader.OWN / n / "module.json").write_text('{"title": ', encoding="utf-8")
        loader.refresh()
        self.assertTrue(loader.modules()["feeds"]["error"] and loader.modules()["slack"]["error"])
        self.assertEqual(list(ready.sources()), ["Box", "example.com"])
        with mock.patch.object(slack, "check", lambda: {"read": 1}), mock.patch.object(loader, "working", lambda when=None: True):
            self.assertEqual(slack.read(), {"read": 1})

    def test_a_feed_that_fails_waits_too_and_two_names_of_one_address_are_both_read(self):
        asked = []
        with mock.patch.dict(ready.LAST, clear=True), mock.patch.object(ready.urllib.request, "urlopen", side_effect=lambda r, **k: asked.append(r.full_url) or (_ for _ in ()).throw(OSError("down"))):
            for name in ("A", "B"):
                with self.assertRaises(OSError):
                    ready._rss(name, "https://example.com/f", "note")()
                self.assertIsNone(ready._rss(name, "https://example.com/f", "note")())
        self.assertEqual(len(asked), 2)

    def test_a_mistake_is_named(self):
        self.config({"watch": [{"url": "https://example.com"}]})
        with self.assertRaisesRegex(ValueError, "needs a folder or an rss address"):
            ready.sources()


class Slack(Case):
    def setUp(self):
        super().setUp()
        for p in (mock.patch.object(slack, "check", lambda: {"read": 1}), mock.patch.object(loader, "working", lambda when=None: self.work)):
            p.start()
            self.addCleanup(p.stop)
        self.work = True

    def test_it_reads_only_when_it_is_on(self):
        self.assertIsNone(slack.read())
        self.config(OLD)
        self.assertEqual(slack.read(), {"read": 1})
        slack.due["at"] = 0.0
        loader.save("slack", {"on": False})
        self.assertIsNone(slack.read())

    def test_it_waits_for_its_minutes_and_the_work_hours(self):
        self.config(OLD)
        with mock.patch.object(slack.time, "time", lambda: self.now):
            for self.now, got in ((1e9, True), (1e9 + 1799, False), (1e9 + 1800, True)):  # 30 minutes
                self.assertEqual(slack.read() is not None, got, self.now)
            loader.save("slack", {"minutes": 5})
            self.now += 300
            self.work = False
            self.assertIsNone(slack.read())
            slack.due["now"] = True  # "Check everything now"
            self.assertEqual((slack.read(), "now" in slack.due), ({"read": 1}, False))

    def test_an_own_module_takes_its_place(self):
        self.replace("slack")
        self.assertIsNone(slack.read())


class SlackSearch(Case):
    def test_the_lists_reach_the_search(self):
        for cfg in (OLD, {"modules": {"slack": {"on": True, "groups": ["S1"], "named_only": ["C9"], "bots": ["U9"]}}}):
            self.config(cfg)
            asked = []
            with mock.patch.object(slack, "turn", lambda prompt, *a: asked.append(prompt) or []), mock.patch.object(slack, "FILE", self.tmp / "slack.json"):
                with self.assertRaisesRegex(RuntimeError, "Slack was not read"):
                    slack.check()
            self.assertIn("-from:<@U9>", asked[0])
            self.assertIn('"keywords": ["<@S1>"]', asked[0])


if __name__ == "__main__":
    unittest.main()
