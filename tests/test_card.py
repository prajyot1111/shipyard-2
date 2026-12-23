"""One test per behaviour that matters. Run: python3 -m unittest discover tests

Real git repos in a temporary folder, the pretend code host, and a stand-in for the session
and for the check that a person is asking. Nothing leaves this computer.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import checks, cloud_guard, config, flow, publish, session, store, watch, work  # noqa: E402
from core.config import Refused  # noqa: E402

CONFIG = """
min_free_gb = 0
[spaces.work]
[spaces.work.repos.app]
path = "{repo}"
base = "trunk"
host = "file"
test = "true"
"""


def sh(where, *args):
    subprocess.run(args, cwd=where, check=True, capture_output=True)


class CardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        origin, repo = self.tmp / "origin.git", self.tmp / "app"
        sh(self.tmp, "git", "init", "-q", "--bare", "-b", "trunk", str(origin))
        sh(self.tmp, "git", "clone", "-q", str(origin), str(repo))
        env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
        self.woken, self.asked = [], []
        for patch in (mock.patch.dict(os.environ, env),
                      mock.patch.object(config, "DATA", self.tmp / "data"),
                      mock.patch.object(config, "CONFIG", self.tmp / "config.toml"),
                      mock.patch.object(session, "ensure", self.woken.append),
                      mock.patch.object(publish, "by_person", self.asked.append)):
            patch.start()
            self.addCleanup(patch.stop)
        (self.tmp / "config.toml").write_text(CONFIG.format(repo=repo))
        (repo / "a.txt").write_text("one\n")
        sh(repo, "git", "add", ".")
        sh(repo, "git", "commit", "-qm", "first")
        sh(repo, "git", "push", "-q", "origin", "HEAD:trunk")
        self.repo = repo

    # --- helpers that play the session's part ---

    def started(self, **options):
        card = store.create("work", "Fix the thing", "please fix it", "app", options)
        work.start(card["id"])
        (config.card_dir(card["id"]) / "plan.md").write_text("# Plan\n")
        return card["id"]

    def commit(self, card_id, text="two\n"):
        tree = Path(store.get(card_id)["worktree"])
        (tree / "a.txt").write_text(text)
        sh(tree, "git", "commit", "-qam", "change")

    def reviewed(self, card_id, findings=(), verdicts=None, answers=None):
        folder = checks.prepare_review(card_id)
        (folder / "findings.json").write_text(json.dumps(list(findings)))
        (folder / "verdicts.json").write_text(json.dumps(verdicts or {}))
        (folder / "answers.json").write_text(json.dumps(answers or {}))
        return folder

    def handed_over(self):
        card_id = self.started()
        publish.submit_plan(card_id)
        self.commit(card_id)
        self.reviewed(card_id)
        checks.run_tests(card_id, "true")
        (config.card_dir(card_id) / "result.md").write_text("# Done\n\nBody one.\n\n## Risk\nlow\n")
        publish.submit_result(card_id)
        return card_id

    def pr(self):
        return json.loads((config.DATA / "filehost.json").read_text())["1"]

    def set_pr(self, **fields):
        path = config.DATA / "filehost.json"
        prs = json.loads(path.read_text())
        prs["1"].update(fields)
        path.write_text(json.dumps(prs))

    # --- tests ---

    def test_attended_card_cannot_build_until_its_exact_plan_is_approved(self):
        card_id = self.started(autonomy="attended")
        publish.submit_plan(card_id)
        self.assertEqual(store.get(card_id)["state"], "plan_ready")
        with self.assertRaises(Refused):
            store.move(card_id, "building", "session")
        store.note(card_id, "person", "approved", "", what="plan", ref="an older plan")
        with self.assertRaises(Refused):
            store.move(card_id, "building", "session")
        publish.approve_plan(card_id, {"layer": "app"}, "go")
        self.assertEqual(store.get(card_id)["state"], "building")
        self.assertIn("layer = app", session.pending(card_id)[-1]["text"])

    def test_a_refused_press_approves_nothing(self):
        card_id = self.handed_over()
        with mock.patch.object(publish, "by_person", side_effect=Refused("no")), self.assertRaises(Refused):
            publish.approve_result(card_id)
        self.assertEqual(store.get(card_id)["state"], "result_ready")
        self.assertTrue(self.pr()["draft"])

    def test_pull_request_stays_a_draft_until_this_commit_is_approved(self):
        card_id = self.handed_over()
        with self.assertRaisesRegex(Refused, "no recorded approval"):
            publish.mark_ready(card_id)
        self.assertTrue(self.pr()["draft"])
        publish.approve_result(card_id)
        self.assertFalse(self.pr()["draft"])
        self.assertEqual(store.get(card_id)["state"], "shipping")

    def test_a_change_after_handover_is_not_covered_by_approve(self):
        card_id = self.handed_over()
        self.commit(card_id, "sneaky\n")
        with self.assertRaisesRegex(Refused, "changed after"):
            publish.approve_result(card_id)

    def test_approve_that_fails_halfway_says_so_and_can_be_run_again(self):
        card_id = self.handed_over()
        from integrations.filehost import Host
        with mock.patch.object(Host, "ready", side_effect=Refused("host is down")), self.assertRaises(Refused):
            publish.approve_result(card_id)
        self.assertIn("mark it ready", store.get(card_id)["needs"])
        publish.approve_result(card_id)
        self.assertEqual(store.get(card_id)["state"], "shipping")
        self.assertEqual(len(self.asked), 1, "the second run finishes the first approval")

    def test_result_needs_tests_and_review_of_this_exact_change(self):
        card_id = self.started()
        publish.submit_plan(card_id)
        self.commit(card_id)
        with self.assertRaisesRegex(Refused, "no review"):
            publish.submit_result(card_id)
        self.reviewed(card_id)
        with self.assertRaisesRegex(Refused, "tests have not run"):
            publish.submit_result(card_id)
        checks.run_tests(card_id, "false")
        with self.assertRaisesRegex(Refused, "tests failed"):
            publish.submit_result(card_id)
        self.commit(card_id, "three\n")
        with self.assertRaisesRegex(Refused, "different from the one last reviewed"):
            publish.submit_result(card_id)

    def test_findings_need_answers_and_an_old_round_never_blocks_a_new_one(self):
        card_id = self.started()
        publish.submit_plan(card_id)
        self.commit(card_id)
        finding = {"id": "F1", "severity": "high", "file": "a.txt", "line": 1, "claim": "x", "failure": "y"}
        self.reviewed(card_id, [finding], {"F1": {"verdict": "confirmed"}})
        with self.assertRaisesRegex(Refused, "Answer F1"):
            checks.review_state(store.get(card_id))
        self.reviewed(card_id, [finding], {"F1": {"verdict": "confirmed"}}, {"F1": {"did": "no_code", "why": "z"}})
        checks.review_state(store.get(card_id))

    def test_a_clean_rebase_keeps_the_evidence(self):
        card_id = self.started()
        self.commit(card_id)
        self.reviewed(card_id)
        (self.repo / "b.txt").write_text("other\n")
        sh(self.repo, "git", "add", ".")
        sh(self.repo, "git", "commit", "-qm", "other")
        sh(self.repo, "git", "push", "-q", "origin", "HEAD:trunk")
        tree = store.get(card_id)["worktree"]
        sh(tree, "git", "fetch", "-q")
        sh(tree, "git", "rebase", "-q", "origin/trunk")
        checks.review_state(store.get(card_id))

    def test_send_back_resumes_the_session_and_cancels_the_approval(self):
        card_id = self.handed_over()
        store.note(card_id, "person", "approved", "", what="result", ref=checks.head(store.get(card_id)))
        publish.send_back(card_id, "rename it", "duet")
        self.assertEqual(store.get(card_id)["state"], "building")
        self.assertIn("rename it", session.pending(card_id)[-1]["text"])
        self.assertEqual(store.events(card_id, "sent_back")[-1]["actor"], "duet", "never credited to the person")
        self.assertIsNone(store.approval(card_id, "result"))

    def test_watcher_wakes_only_for_something_new(self):
        card_id = self.handed_over()
        publish.approve_result(card_id)
        self.woken.clear()
        comment = {"id": 7, "by": "Ann", "text": "why?", "updated": "1", "path": None, "line": None}
        self.set_pr(comments=[comment])
        watch.once()
        watch.once()
        self.assertEqual(self.woken, [card_id])
        self.set_pr(comments=[{**comment, "updated": "2"}])
        watch.once()
        self.set_pr(ci={"state": "failed", "name": "unit"})
        watch.once()
        watch.once()
        self.assertEqual(len(self.woken), 3)
        self.set_pr(state="merged")
        watch.once()
        self.assertEqual(store.get(card_id)["state"], "done")

    def test_approving_after_the_pull_request_merged_finishes_the_card_and_sends_nothing(self):
        card_id = self.handed_over()
        branch = store.get(card_id)["branch"]
        sh(self.repo, "git", "push", "-q", "origin", "--delete", branch)  # as a code host does when it merges
        self.set_pr(state="merged", body="as it merged")
        card = publish.approve_result(card_id)
        self.assertEqual((card["state"], work.merged(card), len(self.asked)), ("done", True, 1))
        self.assertEqual(work.git(self.repo, "ls-remote", "--heads", "origin", branch), "", "the merged branch is not pushed back")
        self.assertEqual((self.pr()["body"], self.pr()["draft"]), ("as it merged", True), "a merged pull request is left as it is")

    def test_commits_that_missed_the_merged_pull_request_are_never_lost_in_silence(self):
        card_id = self.handed_over()
        self.set_pr(state="merged")
        watch.once()
        self.assertIn("has merged, so the card is done", flow.approve_result(store.get(card_id)))
        self.commit(card_id, "a late fix\n")
        with self.assertRaisesRegex(Refused, "Pull request #1 has merged, so the commits after"):
            publish.approve_result(card_id)
        watch.once()
        card = store.get(card_id)
        self.assertEqual((card["state"], self.asked), ("result_ready", []))
        self.assertIn("before the last fix", card["needs"])
        self.assertEqual(publish._remote_head(card), card["pr"]["pushed"])

    def test_a_fix_made_after_the_merge_is_not_pushed_by_ship_and_the_card_does_not_end(self):
        card_id = self.handed_over()
        publish.approve_result(card_id)
        self.commit(card_id, "a late fix\n")
        self.set_pr(state="merged")
        with self.assertRaisesRegex(Refused, "Pull request #1 has merged, so the commits after"):
            publish.ship(card_id)
        watch.once()
        card = store.get(card_id)
        self.assertEqual((card["state"], publish._remote_head(card)), ("shipping", card["pr"]["pushed"]))
        self.assertIn("before the last fix", card["needs"])
        sh(card["worktree"], "git", "reset", "-q", "--keep", card["pr"]["pushed"])
        watch.once()
        self.assertEqual(store.get(card_id)["state"], "done")

    def test_sent_back_and_merged_before_anything_new_it_finishes_as_merged(self):
        card_id = self.handed_over()
        publish.send_back(card_id, "word it better", "person")
        card = store.get(card_id)
        sh(card["worktree"], "git", "push", "-q", "origin", f"{card['branch']}:trunk")  # merged on the code host: the base has it now
        self.set_pr(state="merged")
        self.commit(card_id, "a fix after the merge\n")
        with self.assertRaisesRegex(Refused, "Pull request #1 has merged, so the commits after"):
            publish.submit_result(card_id)  # still refused, as before
        card = store.get(card_id)
        sh(card["worktree"], "git", "reset", "-q", "--keep", card["pr"]["pushed"])
        publish.submit_result(card_id)  # no commits since the merge: nothing to ship, and not "no code" either
        card = store.get(card_id)
        self.assertEqual((card["state"], card["needs"]), ("result_ready", None))
        self.assertIn("has merged, so the card is done", flow.approve_result(card))
        card = publish.approve_result(card_id)
        self.assertEqual((card["state"], work.merged(card)), ("done", True))
        above = store.create("work", "Next", "next", "app", {"after": card_id, "stack": True})["id"]
        work.start(above)  # a card stacked on it is not told that it closed without merging
        self.assertEqual(store.get(above)["base"], "trunk")

    def test_replies_wait_for_ship_and_go_out_once(self):
        card_id = self.handed_over()
        publish.approve_result(card_id)
        (config.card_dir(card_id) / "replies.json").write_text('[{"comment": 7, "text": "Because."}]')
        publish.submit_result(card_id)
        self.assertEqual(self.pr()["replies"], [])
        self.assertIn("1 reply", store.get(card_id)["needs"])
        publish.ship(card_id)
        self.assertEqual(self.pr()["replies"], [[7, "Because."]])
        self.assertIsNone(store.get(card_id)["needs"])

    def test_replies_drafted_before_approval_are_announced_not_sent(self):
        card_id = self.handed_over()
        (config.card_dir(card_id) / "replies.json").write_text('[{"comment": 7, "text": "Because."}]')
        publish.approve_result(card_id)
        self.assertEqual(self.pr()["replies"], [])
        self.assertIn("1 reply", store.get(card_id)["needs"])

    def test_a_description_edited_while_shipping_is_sent(self):
        card_id = self.handed_over()
        (config.card_dir(card_id) / "result.md").write_text("# Done\n\nBody two.\n\n## Risk\nlow\n")
        publish.approve_result(card_id)
        self.assertEqual(self.pr()["body"], "Body two.")

    def test_a_watcher_that_keeps_failing_says_so_on_the_card(self):
        card_id = self.handed_over()
        publish.approve_result(card_id)
        with mock.patch.object(work, "host", side_effect=Refused("no login")):
            for _ in range(watch.TROUBLE_AFTER):
                watch.once()
        self.assertIn("cannot be checked", store.get(card_id)["needs"])

    def test_a_card_can_finish_without_code(self):
        card_id = self.started()
        publish.submit_plan(card_id)
        (config.card_dir(card_id) / "result.md").write_text("Nothing to change.")
        publish.submit_result(card_id, no_code="already fixed")
        publish.approve_result(card_id)
        self.assertEqual(store.get(card_id)["state"], "done")

    def test_cloud_is_read_only_unless_the_approved_plan_names_a_change(self):
        for command in ("gcloud storage buckets list --project=x", "cd a && gsutil ls gs://b | head",
                        "gcloud projects get-iam-policy x", "kubectl get pods", "grep -rn gcloud ."):
            self.assertIsNone(cloud_guard.refusal(command), command)
        for command in ("gcloud storage buckets create gs://b", "ls; gsutil rm gs://b/x", "X=1 gcloud run deploy",
                        "kubectl set env deployment/x A=b", "bash -c 'gcloud storage rm gs://b'"):
            self.assertIsNotNone(cloud_guard.refusal(command), command)
        self.assertIsNotNone(cloud_guard.refusal("kubectl get secret x", changes_approved=True))
        card_id = self.started(autonomy="attended")
        (config.card_dir(card_id) / "plan.md").write_text("# Plan\nCloud changes: one test bucket\n")
        publish.submit_plan(card_id)
        self.assertFalse(session.cloud_changes_approved(store.get(card_id)))
        publish.approve_plan(card_id)
        self.assertTrue(session.cloud_changes_approved(store.get(card_id)))

    def test_no_spelling_of_gh_lets_a_card_session_act_on_a_pull_request(self):
        for command in ("gh pr merge 5", "gh pr -R o/r merge 5 --squash", "gh -R o/r pr merge 5", "gh --repo=o/r pr ready 5", "gh pr --repo o/r review 5 --approve",
                        "gh  pr   close 5", "cd x && /opt/homebrew/bin/gh pr -R o/r comment 5 -b hi", "X=1 gh pr \\\n  merge 5", "env gh pr edit 5", "gh api -X PUT repos/o/r/pulls/5/merge",
                        "gh -R o/r api x", 'bash -c "gh pr -R o/r merge 5"', "gh pr reopen 5", "gh pr update-branch 5"):
            self.assertIn("gh was refused", cloud_guard.refusal(command) or "", command)
            self.assertIsNotNone(cloud_guard.refusal(command, changes_approved=True), command)
        for command in ("gh pr view 5 --json reviews,comments", "gh pr -R o/r diff 5", "gh -R o/r pr list --search merge", "gh pr checks 5", "gh run view 7 --log", "git log --grep 'high pr merge'"):
            self.assertIsNone(cloud_guard.refusal(command), command)

    def test_undelivered_message_survives_a_session_error(self):
        card_id = self.started()
        with mock.patch.object(session, "turn", return_value={"is_error": True, "result": "Please log in"}):
            session.run(card_id)
        self.assertIn("Please log in", store.get(card_id)["needs"])
        self.assertEqual(len(session.pending(card_id)), 1)


if __name__ == "__main__":
    unittest.main()
