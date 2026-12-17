"""Comments for someone else's pull request: drafted by the session, posted only by the person, and only once."""

import json
import unittest
from unittest import mock

from core import config, flow, publish, remarks, store, work
from core.config import Refused
from dashboard import server, view
from integrations import bitbucket
from integrations.filehost import Host
from tests import test_card
from tests.test_card import sh


class RemarksTest(unittest.TestCase):
    def setUp(self):
        test_card.CardTest.setUp(self)
        sh(self.repo, "git", "checkout", "-qb", "theirs")
        (self.repo / "a.txt").write_text("one\ntwo\nthree\n")
        (self.repo / "far.txt").write_text("".join(f"{n}\n" for n in range(60)))
        sh(self.repo, "git", "add", ".")
        sh(self.repo, "git", "commit", "-qm", "their change")
        sh(self.repo, "git", "push", "-q", "origin", "theirs")
        config.DATA.mkdir(exist_ok=True)
        Host("").open_draft("Theirs", "theirs", "trunk", "")
        self.card = store.create("work", "Review it", "review it", "app", {"kind": "review", "review_pr": "1", "autonomy": "autonomous"})["id"]
        work.start(self.card)
        (config.card_dir(self.card) / "plan.md").write_text("# Plan\n")
        publish.submit_plan(self.card)
        (config.card_dir(self.card) / "result.md").write_text("# Review\n\nTwo findings.\n")

    def draft(self, *comments, **more):
        (config.card_dir(self.card) / "comments.json").write_text(json.dumps({"verdict": "changes", "because": "F1 is real.", **more, "comments": [
            {"id": "F1", "severity": "high", "file": "a.txt", "line": 2, "text": "This drops a row."},
            {"id": "F2", "severity": "low", "text": "Nice tests."}] if not comments else list(comments)}))

    def ready(self, *comments):
        self.draft(*comments)
        publish.submit_result(self.card, no_code="Two findings")
        return self.seen()

    def seen(self):
        return view.card(self.card)["remarks"]

    def pr(self):
        return json.loads((config.DATA / "filehost.json").read_text())["1"]

    def set_pr(self, **fields):
        Host("")._change(1, **fields)

    def press(self, kept=(("F1", "This drops a row."),), verdict="comment", **more):
        shown = view.card(self.card)
        server.post_review(self.card, {"ref": shown["result"]["ref"], "comments": shown["remarks"]["ref"], "verdict": verdict,
                                       "kept": [{"id": i, "text": t} for i, t in kept], **more})

    def test_the_page_ticks_the_serious_ones_and_only_suggests_a_verdict(self):
        shown = self.ready()
        self.assertEqual([(c["id"], c["keep"], c["inline"]) for c in shown["comments"]], [("F1", True, True), ("F2", False, False)])
        self.assertEqual((shown["verdict"], shown["chosen"]), ("changes", None))
        self.assertIn("Posts the comments you keep on pull request #1", flow.approve_result(store.get(self.card)))
        self.assertNotIn("posted", self.pr())

    def test_posting_sends_the_kept_words_and_nothing_else(self):
        self.ready()
        self.press([("F1", "This drops a row, I think.")])
        self.assertEqual(self.pr()["posted"], [["a.txt", 2, "This drops a row, I think."]])
        self.assertNotIn("verdict", self.pr())
        self.assertEqual(store.get(self.card)["state"], "done")
        self.assertEqual(len(self.asked), 1)

    def test_a_session_cannot_post_and_plain_approve_posts_nothing(self):
        self.ready()
        with mock.patch.object(publish, "by_person", side_effect=Refused("no")), self.assertRaises(Refused):
            self.press(verdict="approve")
        with self.assertRaisesRegex(Refused, "Choose which"):
            publish.approve_result(self.card)
        self.assertNotIn("posted", self.pr())
        self.assertNotIn("verdict", self.pr())
        self.assertEqual(store.get(self.card)["state"], "result_ready")

    def test_a_press_that_failed_halfway_goes_on_and_posts_nothing_twice(self):
        self.ready()
        kept = [("F1", "Edited."), ("F2", "Nice tests.")]
        real = Host.comment

        def fails(place, number, text, *where):
            if text == "Nice tests.":
                raise Refused("host is down")
            real(place, number, text, *where)
        with mock.patch.object(Host, "comment", fails), self.assertRaises(Refused):
            self.press(kept, "changes")
        shown = self.seen()
        self.assertEqual([(c["id"], c["posted"], c["keep"], c["now"]) for c in shown["comments"]],
                         [("F1", "Edited.", True, "Edited."), ("F2", None, True, "Nice tests.")])
        self.assertEqual(shown["chosen"], "changes")
        self.press([("F1", "Edited once more."), ("F2", "Nice tests.")], "changes")
        self.assertEqual(self.pr()["posted"], [["a.txt", 2, "Edited."], [None, None, "Nice tests."]])
        self.assertEqual((self.pr()["verdict"], store.get(self.card)["state"]), ("changes", "done"))

    def test_a_lost_answer_neither_posts_twice_nor_hides_what_is_there(self):
        self.ready()
        real = Host.comment

        def lost(place, *said):
            real(place, *said)
            raise Refused("timed out")
        with mock.patch.object(Host, "comment", lost), self.assertRaises(Refused):
            self.press([("F1", "First words.")])
        self.press([("F1", "Other words.")])
        self.assertEqual(self.pr()["posted"], [["a.txt", 2, "First words."]])
        self.assertIn("posted 1 comment", store.events(self.card, "state")[-1]["text"])

    def test_a_verdict_that_got_there_is_not_called_comment_only(self):
        self.ready()
        real = Host.judge

        def lost(place, *said):
            real(place, *said)
            raise Refused("timed out")
        with mock.patch.object(Host, "judge", lost), self.assertRaises(Refused):
            self.press([], "changes")
        with self.assertRaisesRegex(Refused, "did request changes on #1"):
            self.press([])
        self.press([], "changes")
        self.assertEqual(store.get(self.card)["state"], "done")

    def test_a_broken_draft_never_hides_the_card(self):
        path = config.card_dir(self.card) / "comments.json"
        path.write_text("{half")
        self.assertIsNone(self.seen())
        self.ready()
        path.write_text('{"comments": [{"id": "F1"}]}')
        self.assertIsNone(self.seen())
        with self.assertRaises(Refused):
            publish.approve_result(self.card)

    def test_lines_are_found_in_any_file(self):
        sh(self.repo, "git", "checkout", "-q", "theirs")
        (self.repo / "a.txt").write_text("one\n++ two\n" + "x\n" * 20)
        (self.repo / "old.txt").write_bytes(b"caf\xe9\n")
        sh(self.repo, "git", "add", ".")
        sh(self.repo, "git", "commit", "-qm", "more")
        sh(self.repo, "git", "push", "-q", "origin", "theirs")
        tree = store.get(self.card)["worktree"]
        sh(tree, "git", "fetch", "-q")
        sh(tree, "git", "reset", "-q", "--hard", "origin/theirs")
        self.assertEqual(remarks._shown(store.get(self.card)), {"a.txt": [(1, 22)], "far.txt": [(1, 60)], "old.txt": [(1, 1)]})

    def test_new_commits_are_said_before_anything_is_posted(self):
        self.ready()
        self.set_pr(head="f" * 40)
        self.assertTrue(view.target(self.card)["moved"])
        with self.assertRaisesRegex(Refused, "new commits"):
            self.press()
        self.assertNotIn("posted", self.pr())
        self.press(seen="f" * 40)
        self.assertEqual(len(self.pr()["posted"]), 1)

    def test_a_merged_pull_request_gets_nothing_and_the_card_can_still_end(self):
        self.ready()
        self.set_pr(state="merged")
        with self.assertRaisesRegex(Refused, "is merged"):
            self.press()
        self.press([])
        self.assertEqual((store.get(self.card)["state"], self.pr().get("posted")), ("done", None))

    def test_a_line_outside_the_change_becomes_a_general_comment_that_names_it(self):
        sh(self.repo, "git", "checkout", "-q", "theirs")
        shown = self.ready({"id": "F1", "severity": "medium", "file": "a.txt", "line": 40, "text": "Same problem here."})
        self.assertFalse(shown["comments"][0]["inline"])
        self.press([("F1", "Same problem here.")])
        self.assertEqual(self.pr()["posted"], [[None, None, "`a.txt:40`\n\nSame problem here."]])

    def test_a_hand_over_needs_whole_comments(self):
        with self.assertRaisesRegex(Refused, "Write comments.json"):
            publish.submit_result(self.card, no_code="x")
        good = {"id": "F1", "severity": "high", "text": "x"}
        for bad, why in (({**good, "text": " "}, "text to post"), ({**good, "severity": "bad"}, "severity"), ({**good, "file": "gone.txt", "line": 1}, "gone.txt"),
                         ({**good, "line": "2", "file": "a.txt"}, "line is a number"), ({**good, "id": ""}, "an id of its own")):
            self.draft(bad)
            with self.assertRaisesRegex(Refused, why):
                publish.submit_result(self.card, no_code="x")
        self.draft(good, good)
        with self.assertRaisesRegex(Refused, "an id of its own"):
            publish.submit_result(self.card, no_code="x")

    def test_comments_changed_behind_the_page_are_not_posted(self):
        shown = self.ready()
        self.draft({"id": "F1", "severity": "high", "text": "Other words."})
        with self.assertRaisesRegex(Refused, "changed since you opened"):
            remarks.post(self.card, [{"id": "F1", "text": "This drops a row."}], "comment", shown["ref"])


class BitbucketTest(unittest.TestCase):
    """What is sent to the real code host. Nothing leaves this computer: the one function that calls it is replaced."""

    def sent(self, do, comments=(), state=None):
        calls = []

        def call(method, path, body=None, params=None):
            if method != "GET":
                calls.append((method, path.split("/pullrequests/")[1], body))
            return {"uuid": "me"} if path == "/user" else {"values": list(comments)} if path.endswith("/comments") else {
                "participants": [{"user": {"uuid": "me"}, "state": state}]}
        with mock.patch.object(bitbucket, "_call", call):
            do(bitbucket.Host("git@bitbucket.org:team/app.git"))
        return calls

    def test_a_comment_on_a_line_and_a_general_one(self):
        self.assertEqual(self.sent(lambda h: h.comment(7, "x", "a.py", 3)),
                         [("POST", "7/comments", {"content": {"raw": "x"}, "inline": {"path": "a.py", "to": 3}})])
        self.assertEqual(self.sent(lambda h: h.comment(7, "x")), [("POST", "7/comments", {"content": {"raw": "x"}})])

    def test_the_same_words_in_the_same_place_are_not_posted_again(self):
        mine = {"user": {"uuid": "me"}, "content": {"raw": "x"}, "inline": {"path": "a.py", "to": 3}}
        self.assertEqual(self.sent(lambda h: h.comment(7, "x", "a.py", 3), [mine]), [])
        for other in ({**mine, "user": {"uuid": "them"}}, {**mine, "inline": {"path": "a.py", "to": 4}}, {**mine, "deleted": True}):
            self.assertEqual(len(self.sent(lambda h: h.comment(7, "x", "a.py", 3), [other])), 1)

    def test_a_verdict_is_given_once(self):
        self.assertEqual(self.sent(lambda h: h.judge(7, "changes")), [("POST", "7/request-changes", None)])
        self.assertEqual(self.sent(lambda h: h.judge(7, "approve")), [("POST", "7/approve", None)])
        self.assertEqual(self.sent(lambda h: h.judge(7, "approve"), state="approved"), [])
