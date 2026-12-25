"""A liaison that has handed over leaves Claude Code's list; the one at work, and anything not a liaison, stay."""

import json
import unittest
from unittest import mock

from core import config, liaison, session, standing
from tests import test_card


class TidyTest(unittest.TestCase):
    def setUp(self):
        test_card.CardTest.setUp(self)
        config.CONFIG.write_text(config.CONFIG.read_text() + '\n[liaison]\nspace = "work"\n')
        config.DATA.mkdir(parents=True, exist_ok=True)
        (config.DATA / "liaison.json").write_text(json.dumps({"session": "aaaa0000-new", "started": "2026-12-20T10:00:00"}))
        root = str(config.ROOT)
        self.rows = [{"id": "aaaa0000", "sessionId": "aaaa0000-new", "name": liaison.NAME, "cwd": root, "state": "working"},
                     {"id": "bbbb1111", "sessionId": "bbbb1111-old", "name": liaison.NAME, "cwd": root, "state": "stopped"},
                     {"id": "cccc2222", "sessionId": "cccc2222-old", "name": "Shipyard liaison 26 Dec 04:10", "cwd": root, "state": "done"},
                     {"id": "dddd3333", "sessionId": "dddd3333-x", "name": liaison.NAME, "cwd": root, "state": "working"},  # just started by a replace
                     {"id": "eeee4444", "sessionId": "eeee4444-x", "name": "s-12 fix it", "cwd": root, "state": "done"},
                     {"id": "ffff5555", "sessionId": "ffff5555-x", "name": liaison.NAME, "cwd": "/elsewhere", "state": "done"}]
        self.ran = []
        patch = mock.patch.object(standing, "online", lambda: True)
        patch.start()
        self.addCleanup(patch.stop)

    def claude(self, card, *args, **more):
        self.ran.append(args)
        if args[:2] == ("agents", "--json"):
            return json.dumps(self.rows if "--all" in args else [{**self.rows[0], "pid": 1}])
        return ""

    def test_only_earlier_liaisons_of_this_folder_are_archived(self):
        with mock.patch.object(session, "claude", self.claude):
            said = liaison.tidy()
        self.assertEqual([a[1] for a in self.ran if a[0] == "rm"], ["bbbb1111", "cccc2222"])
        self.assertEqual(said, ["liaison: archived 2 earlier sessions"])

    def test_a_handover_archives_the_one_that_handed_over(self):
        with mock.patch.object(session, "claude", self.claude), mock.patch.object(session, "stop") as stop:
            liaison._archive({"session": "bbbb1111-old", "id": "liaison", "space": "work", "worktree": None})
        self.assertEqual(self.ran, [("rm", "bbbb1111")])
        stop.assert_not_called()
