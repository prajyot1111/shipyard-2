"""The person's name and rules, and the branches no card may push to, come from this computer's own files."""

import unittest
from unittest import mock

from core import config, publish, store, work
from core.config import Refused
from tests import test_card


class PersonTest(unittest.TestCase):
    def setUp(self):
        test_card.CardTest.setUp(self)
        self.card = store.create("work", "Fix it", "please", "app")

    def add(self, text):
        with open(config.CONFIG, "a") as f:
            f.write(text)

    def test_sessions_hear_the_name_and_old_records_stay_theirs(self):
        self.assertEqual((config.person(), config.person(True)), ("the person", "The person"))
        store.note(self.card["id"], "sam", "approved", "", what="plan")
        self.add('[person]\nname = "Sam"\nwas = ["sam"]\n')
        self.assertEqual(config.person(True), "Sam")
        self.assertEqual(store.events(self.card["id"], "approved")[0]["actor"], "person")

    def test_no_card_pushes_to_a_branch_its_settings_mention(self):
        self.add('bases = ["trunk", "release"]\nshared = ["nightly"]\n[spaces.work.repos.app.moves.dev]\nlabel = "Dev"\nhow = "merge"\nto = "try-out"\n')
        for branch in ("main", "trunk", "release", "nightly", "try-out"):
            with self.assertRaises(Refused):
                publish._push({**self.card, "branch": branch, "worktree": str(self.repo)})

    def test_the_persons_rules_reach_every_brief(self):
        with mock.patch.object(config, "RULES", self.tmp / "RULES.md"):
            self.assertNotIn("own rules", work.write_brief(self.card["id"]).read_text())
            config.RULES.write_text("# My rules\n\n- Plans in one page.\n")
            self.assertIn("> - Plans in one page.", work.write_brief(self.card["id"]).read_text())
