"""Buttons do what a repo's settings say, and the words beside them say the same."""

import unittest

from core import config, flow, publish, store, watch, work
from dashboard import view
from tests import test_card


class FlowTest(unittest.TestCase):
    started, commit, reviewed, handed_over, pr = (getattr(test_card.CardTest, n) for n in
                                                  ("started", "commit", "reviewed", "handed_over", "pr"))

    def setUp(self):
        test_card.CardTest.setUp(self)

    def set(self, lines):
        """More settings for the repo `app`, as someone's agent would write them."""
        text = config.CONFIG.read_text()
        config.CONFIG.write_text(text.replace('test = "true"\n', f'test = "true"\n{lines}\n'))

    def test_approving_opens_the_pull_request_and_says_so(self):
        card_id = self.handed_over()
        self.assertIn("Marks the pull request into trunk ready for review", view.card(card_id)["does"]["result"])
        publish.approve_result(card_id)
        self.assertFalse(self.pr()["draft"])

    def test_a_team_that_readies_its_own_pull_requests(self):
        self.set('after_approval = "draft"')
        card_id = self.handed_over()
        self.assertIn("leaves it a draft", view.card(card_id)["does"]["result"])
        publish.approve_result(card_id)
        self.assertEqual((store.get(card_id)["state"], self.pr()["draft"]), ("shipping", True))
        self.assertIn("until you mark it ready", view.card(card_id)["does"]["shipping"])
        work.host(store.get(card_id)).ready(self.pr_number(card_id))
        watch.once()
        self.assertIn("Waiting on reviewers", view.card(card_id)["does"]["shipping"])

    def test_a_repo_without_drafts_opens_its_pull_request_only_on_approval(self):
        self.set('drafts = false')
        self.assertIn("No pull request yet", dict(flow.lines("work", "app"))["Result ready"])
        card_id = self.handed_over()
        card = store.get(card_id)
        self.assertFalse((config.DATA / "filehost.json").exists())  # pushed, and nothing opened
        self.assertEqual(publish._remote_head(card), card["pr"]["pushed"])
        self.assertIn("Opens the pull request into trunk", view.card(card_id)["does"]["result"])
        with self.assertRaisesRegex(config.Refused, "only once the result is approved"):
            publish._draft(card)
        publish.approve_result(card_id)
        self.assertEqual((store.get(card_id)["state"], self.pr()["draft"]), ("shipping", False))
        publish.mark_ready(card_id)  # again changes nothing
        self.assertEqual(len(__import__("json").loads((config.DATA / "filehost.json").read_text())), 1)

    def test_a_repo_without_drafts_says_what_approving_does_to_the_story_and_refuses_to_keep_a_draft(self):
        self.set('drafts = false')
        config.CONFIG.write_text(config.CONFIG.read_text() + '[spaces.work.story]\nkind = "shortcut"\nteam = "t"\nreview_state = "In review"\n')
        self.assertIn("Opens the pull request into trunk, and moves sc-345 to In review.", dict(flow.lines("work", "app"))["Approve result"])
        self.assertEqual(flow.problems("work", "app"), [])
        self.set('after_approval = "draft"')
        self.assertIn("cannot keep one as a draft", "; ".join(flow.problems("work", "app")))

    def pr_number(self, card_id):
        return store.get(card_id)["pr"]["number"]

    def test_the_flow_in_words_is_the_teams_own(self):
        plain = dict(flow.lines("work", "app"))
        self.assertNotIn("story", plain["Start"])
        self.assertNotIn("Try it out", plain)
        self.set('branch_name = "sam/{title}"\n[spaces.work.repos.app.moves.lab]\nlabel = "Try it out"\nhow = "merge"\nto = "lab"')
        config.CONFIG.write_text(config.CONFIG.read_text() + '[spaces.work.story]\nkind = "shortcut"\nteam = "t"\nreview_state = "In review"\n')
        mine = dict(flow.lines("work", "app"))
        self.assertIn("Makes a Shortcut story, then a branch such as sam/show-the-date", mine["Start"])
        self.assertIn("moves sc-345 to In review", mine["Approve result"])
        self.assertIn("into lab and pushes it", mine["Try it out"])
        self.assertIn("lab", mine["No card pushes to"])
        space = view.state()["spaces"][0]
        self.assertEqual((space["base"], space["tracker"]), ({"app": "trunk"}, "Shortcut"))

    def test_what_cannot_work_is_said_before_a_card_finds_out(self):
        self.assertEqual(flow.problems("work", "app"), [])
        self.set('after_approval = "merge"\nbases = ["release"]\npull_title = "{who}"\n[spaces.work.repos.app.moves.x]\nhow = "copy"\nto = "lab"')
        said = "; ".join(flow.problems("work", "app"))
        for part in ("after_approval is ready or draft", "bases leaves out", "the move x has no label", "pull_title", "no branch lab, release"):
            self.assertIn(part, said)
