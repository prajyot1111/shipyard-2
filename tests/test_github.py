"""What is sent to GitHub. Nothing leaves this computer: the one function that calls it is replaced."""

import unittest
from unittest import mock

from core.config import Refused
from integrations import github

PR = {"number": 7, "html_url": "https://github.example/team/app/pull/7", "node_id": "N7", "state": "open", "draft": True, "merged": False,
      "user": {"login": "me"}, "head": {"sha": "abc", "ref": "feature/x"}, "base": {"ref": "main"}, "body": "old"}


class GitHubTest(unittest.TestCase):
    def sent(self, do, answers=None, pr=None):
        calls, answers = [], answers or {}

        def call(method, path, body=None, params=None):
            if method != "GET":
                calls.append((method, path, body))
            if callable(answers.get((method, path))):
                return answers[(method, path)]()
            if (method, path) in answers:
                return answers[(method, path)]
            if path == "/graphql":
                return {}
            return {"login": "me"} if path == "/user" else {**PR, **(pr or {})} if path.endswith("/pulls/7") else \
                {"statuses": []} if path.endswith("/status") else {"check_runs": []} if path.endswith("/check-runs") else []
        with mock.patch.object(github, "_call", call):
            self.got = do(github.Host("git@github.com:team/app.git"))
        return calls

    def test_it_opens_a_draft_from_the_branch(self):
        calls = self.sent(lambda h: h.open_draft("T", "feature/x", "main", "B"), {("POST", "/repos/team/app/pulls"): PR})
        self.assertEqual(calls, [("POST", "/repos/team/app/pulls", {"title": "T", "head": "feature/x", "base": "main", "body": "B", "draft": True})])
        self.assertEqual(self.got, {"number": 7, "url": PR["html_url"]})

    def test_a_repo_that_cannot_have_drafts_names_the_setting(self):
        def no():
            raise Refused('GitHub said 422 to POST /repos/team/app/pulls: {"message":"Draft pull requests are not supported in this repository."}')
        with self.assertRaisesRegex(Refused, "drafts = false"):
            self.sent(lambda h: h.open_draft("T", "feature/x", "main", "B"), {("POST", "/repos/team/app/pulls"): no})

    def test_a_draft_is_marked_ready_once(self):
        self.assertEqual(self.sent(lambda h: h.ready(7))[0][1], "/graphql")
        self.assertEqual(self.sent(lambda h: h.ready(7), pr={"draft": False}), [])

    def test_it_reads_state_other_peoples_comments_reviews_and_checks(self):
        answers = {
            ("GET", "/repos/team/app/pulls/7/comments"): [
                {"id": 1, "user": {"login": "ann"}, "body": "why?", "path": "a.py", "line": 3, "updated_at": "t1"},
                {"id": 2, "user": {"login": "me"}, "body": "mine", "path": "a.py", "line": 3, "updated_at": "t1"}],
            ("GET", "/repos/team/app/issues/7/comments"): [
                {"id": 5, "user": {"login": "ann"}, "body": "overall", "updated_at": "t2"},
                {"id": 6, "user": {"login": "ci", "type": "Bot"}, "body": "report", "updated_at": "t2"}],
            ("GET", "/repos/team/app/pulls/7/reviews"): [
                {"id": 9, "user": {"login": "ann"}, "state": "CHANGES_REQUESTED", "body": "", "submitted_at": "t3"}],
            ("GET", "/repos/team/app/commits/abc/check-runs"): {"check_runs": [
                {"name": "build", "status": "completed", "conclusion": "failure", "html_url": "u"}]}}
        self.sent(lambda h: h.look(7), answers)
        look = self.got
        self.assertEqual((look["state"], look["draft"], look["head"], look["into"]), ("open", True, "abc", "main"))
        self.assertEqual([(c["id"], c["by"], c["path"], c["line"]) for c in look["comments"]], [(1, "ann", "a.py", 3), ("i5", "ann", None, None)])
        self.assertEqual(look["reviews"], [{"by": "ann", "state": "changes_requested", "at": "t3"}])
        self.assertEqual(look["ci"], {"state": "failed", "name": "build", "url": "u"})
        self.sent(lambda h: h.look(7), pr={"state": "closed", "merged": True})
        self.assertEqual(self.got["state"], "merged")
        self.sent(lambda h: h.look(7), pr={"state": "closed"})
        self.assertEqual(self.got["state"], "declined")

    def test_a_reply_goes_under_its_comment_and_never_twice(self):
        self.assertEqual(self.sent(lambda h: h.reply(7, 1, "done")), [("POST", "/repos/team/app/pulls/7/comments/1/replies", {"body": "done"})])
        self.assertEqual(self.sent(lambda h: h.reply(7, "i5", "done")), [("POST", "/repos/team/app/issues/7/comments", {"body": "done"})])
        said = {("GET", "/repos/team/app/pulls/7/comments"): [{"id": 3, "user": {"login": "me"}, "body": "done", "in_reply_to_id": 1}]}
        self.assertEqual(self.sent(lambda h: h.reply(7, 1, "done"), said), [])

    def test_a_review_comment_and_a_verdict_are_posted_once(self):
        self.assertEqual(self.sent(lambda h: h.comment(7, "x", "a.py", 3)),
                         [("POST", "/repos/team/app/pulls/7/comments", {"body": "x", "commit_id": "abc", "path": "a.py", "line": 3, "side": "RIGHT"})])
        said = {("GET", "/repos/team/app/pulls/7/comments"): [{"id": 3, "user": {"login": "me"}, "body": "x", "path": "a.py", "line": 3}]}
        self.assertEqual(self.sent(lambda h: h.comment(7, "x", "a.py", 3), said), [])
        self.assertEqual(self.sent(lambda h: h.judge(7, "approve")), [("POST", "/repos/team/app/pulls/7/reviews", {"event": "APPROVE"})])
        stood = {("GET", "/repos/team/app/pulls/7/reviews"): [{"user": {"login": "me"}, "state": "APPROVED"}]}
        self.assertEqual(self.sent(lambda h: h.judge(7, "approve"), stood), [])

    def test_an_origin_elsewhere_is_refused(self):
        with self.assertRaisesRegex(Refused, "not a GitHub address"):
            github.Host("git@bitbucket.org:team/app.git")
