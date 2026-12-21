"""Sending a card's commits elsewhere too, waiting for and stacking on other cards, and cards without code."""

import json
import unittest
from pathlib import Path
from unittest import mock

from core import checks, config, moves, publish, session, store, watch, work
from core.config import Refused

from tests import test_card
from tests.test_card import sh

MOVES = """
[spaces.work.repos.app.moves.dev]
label = "Merge to dev"
how = "merge"
to = "dev"
[spaces.work.repos.app.moves.main]
label = "Early to main"
how = "pick"
to = "main"
only_base = "trunk"
"""


class MovesTest(unittest.TestCase):
    started, commit, reviewed, handed_over, pr, set_pr = (getattr(test_card.CardTest, n) for n in (
        "started", "commit", "reviewed", "handed_over", "pr", "set_pr"))

    def setUp(self):
        test_card.CardTest.setUp(self)
        with open(config.CONFIG, "a") as out:
            out.write(MOVES)
        sh(self.repo, "git", "push", "-q", "origin", "HEAD:dev", "HEAD:main")

    def other(self, branch, text, name="a.txt"):
        """Somebody else's commit on a shared branch."""
        sh(self.repo, "git", "fetch", "-q")
        sh(self.repo, "git", "checkout", "-q", "--detach", f"origin/{branch}")
        (self.repo / name).write_text(text)
        sh(self.repo, "git", "add", ".")
        sh(self.repo, "git", "commit", "-qm", f"other on {branch}")
        sh(self.repo, "git", "push", "-q", "origin", f"HEAD:{branch}")

    def at(self, branch, name="a.txt"):
        sh(self.repo, "git", "fetch", "-q")
        return work.git(self.repo, "show", f"origin/{branch}:{name}")

    def test_merge_to_dev_is_asked_sent_and_leaves_the_card_alone(self):
        card_id = self.handed_over()
        self.other("dev", "theirs\n", "b.txt")
        head = checks.head(store.get(card_id))
        self.assertIn("merged", moves.start(card_id, "dev"))
        self.assertEqual(self.asked[-1], "start a move")
        self.assertEqual((self.at("dev"), self.at("dev", "b.txt")), ("two", "theirs"))
        self.assertEqual(checks.head(store.get(card_id)), head)
        publish.approve_result(card_id)  # still exactly what was handed over

    def test_a_refused_press_sends_nothing_and_a_session_cannot_send_by_itself(self):
        card_id = self.handed_over()
        with mock.patch.object(publish, "by_person", side_effect=Refused("no")), self.assertRaises(Refused):
            moves.start(card_id, "dev")
        with self.assertRaisesRegex(Refused, "no open approval"):
            moves.send(card_id, "dev")
        self.assertEqual(self.at("dev"), "one")

    def test_a_conflict_goes_to_the_session_which_may_add_nothing(self):
        card_id = self.handed_over()
        self.other("dev", "theirs\n")
        self.assertIn("conflicts", moves.start(card_id, "dev"))
        self.assertIn("shipyard moved", session.pending(card_id)[-1]["text"])
        tree = config.card_dir(card_id) / "move-dev"
        with self.assertRaisesRegex(Refused, "unfinished"):
            moves.send(card_id, "dev")
        (tree / "a.txt").write_text("both\n")
        sh(tree, "git", "commit", "-qam", "merged")
        (tree / "more.txt").write_text("x")
        sh(tree, "git", "add", ".")
        sh(tree, "git", "commit", "-qm", "something nobody asked for")
        with self.assertRaisesRegex(Refused, "nobody approved"):
            moves.send(card_id, "dev")
        sh(tree, "git", "reset", "-q", "--hard", "HEAD~1")
        moves.send(card_id, "dev")
        self.assertEqual(self.at("dev"), "both")
        with self.assertRaisesRegex(Refused, "no open approval"):
            moves.send(card_id, "dev")

    def test_early_to_main_opens_its_own_pull_request(self):
        card_id = self.handed_over()
        self.assertIn("file-pr/2", moves.start(card_id, "main"))
        both = json.loads((config.DATA / "filehost.json").read_text())
        self.assertEqual((both["2"]["base"], both["2"]["draft"], both["1"]["base"]), ("main", False, "trunk"))
        self.assertEqual(self.at("main"), "one", "main itself is never pushed to")

    def second(self, **options):
        card = store.create("work", "Next thing", "do it", "app", options)
        work.start(card["id"])
        return store.get(card["id"])

    def test_a_card_waits_for_another_and_can_stack_on_it(self):
        first = self.started()
        second = self.second(after=first, stack=True)
        self.assertEqual(second["state"], "assigned")
        publish.submit_plan(first)
        self.commit(first)
        self.reviewed(first)
        checks.run_tests(first, "true")
        (config.card_dir(first) / "result.md").write_text("# Done\n\nBody.\n\n## Risk\nlow\n")
        publish.submit_result(first)
        work.start(second["id"])
        second, parent = store.get(second["id"]), store.get(first)
        self.assertEqual((second["state"], second["base"]), ("planning", parent["branch"]))
        self.assertEqual((Path(second["worktree"]) / "a.txt").read_text(), "two\n")
        publish.approve_result(first)
        sh(parent["worktree"], "git", "push", "-q", "origin", "HEAD:trunk")
        self.set_pr(state="merged")
        watch.once()
        watch.once()
        second = store.get(second["id"])
        self.assertEqual((second["base"], "stack_base" in second["options"]), ("trunk", False))

    def test_a_review_card_reads_a_fork_even_when_its_branch_has_the_name_of_one_of_ours(self):
        self.handed_over()
        self.other("main", "ours\n")
        (self.repo / "a.txt").write_text("from the fork\n")
        sh(self.repo, "git", "commit", "-qam", "theirs")
        sh(self.repo, "git", "push", "-q", "origin", "HEAD:refs/pull/1/head")  # where the host keeps the pull request's head
        self.set_pr(branch="main", ref="refs/pull/1/head")
        card = self.second(kind="review", review_pr="1")
        self.assertEqual((Path(card["worktree"]) / "a.txt").read_text(), "from the fork\n")

    def test_an_inbox_card_says_what_it_waits_for(self):
        from dashboard import view
        first = self.started()
        card = store.create("work", "Next thing", "do it", "app", {"after": first})
        seen = view.card(card["id"])
        self.assertEqual((seen["state"], seen["word"]), ("inbox", f"waits for {first}"))
        self.assertEqual([(a["id"], a["column"], a["ready"]) for a in seen["after"]], [(first, store.STATES["planning"], False)])
        self.assertEqual(view.card(first)["after"], [])

    def test_a_card_that_waits_for_one_that_is_not_there_says_so_and_breaks_nothing(self):
        from dashboard import view
        first = self.started()
        for state in ("inbox", "assigned"):
            card = store.create("work", "Next thing", "do it", "app", {"after": first})["id"]
            store.amend(card, {"after": f"{first}, s-99"})  # from before this was refused
            if state == "assigned":
                store.move(card, "assigned", "person")
                self.assertEqual(work.start(card)["state"], "assigned", "it waits, and is not tried and failed every time")
            shown = next(c for c in view.state()["cards"] if c["id"] == card)
            self.assertEqual(shown["word"], f"waits for {first}, s-99 (not found)")
            self.assertEqual([(a["id"], a["column"]) for a in view.card(card)["after"]], [(first, "Planning"), ("s-99", "not found")])

    def test_a_card_cannot_be_filed_to_wait_for_one_that_is_not_there(self):
        before = len(store.cards())
        for key in ("after", "pair"):
            with self.assertRaisesRegex(Refused, "no card s-99"):
                store.create("work", "Next", "do it", "app", {key: "s-99"})
        with self.assertRaisesRegex(Refused, "names cards by id"):
            store.create("work", "Next", "do it", "app", {"after": "the login one"})
        self.assertEqual(len(store.cards()), before)

    def test_a_review_card_reads_someone_elses_branch_and_never_publishes(self):
        self.handed_over()
        card = self.second(kind="review", review_pr="1")
        self.assertEqual((Path(card["worktree"]) / "a.txt").read_text(), "two\n")
        self.assertIn("Change and commit nothing", work.write_brief(card["id"]).read_text())
        deny = json.loads(session.settings(card).read_text())["permissions"]["deny"]
        for rule in ("Bash(*git commit*)", "Bash(*gh pr merge*)", "Bash(*gh pr ready*)", "Bash(*gh api*)", "mcp__github"):
            self.assertIn(rule, deny)  # only the person approves and ships, whichever tool is signed in
        (config.card_dir(card["id"]) / "plan.md").write_text("# Plan\n")
        publish.submit_plan(card["id"])
        (config.card_dir(card["id"]) / "result.md").write_text("# Findings\n")
        with self.assertRaisesRegex(Refused, "no pull request"):
            publish.submit_result(card["id"])
        (config.card_dir(card["id"]) / "comments.json").write_text('{"verdict": "comment", "comments": []}')
        publish.submit_result(card["id"], no_code="two findings")
        self.assertEqual(store.get(card["id"])["state"], "result_ready")


if __name__ == "__main__":
    unittest.main()
