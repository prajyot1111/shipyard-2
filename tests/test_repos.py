"""One card, several repos: one plan and one approval, with a worktree, tests and a pull request for each repo."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from core import checks, cleanup, config, flow, moves, publish, session, store, watch, work
from core.config import Refused
from dashboard import view
from tests import test_card
from tests.test_card import sh

WEB = '''[spaces.work.repos.web]
path = "{repo}"
base = "main"
host = "file"
test = "{test}"
allow = ["Bash(make web:*)"]
[spaces.work.repos.web.moves.lab]
label = "Try it"
how = "merge"
to = "lab"
'''


class ReposTest(unittest.TestCase):
    reviewed = test_card.CardTest.reviewed

    def setUp(self):
        test_card.CardTest.setUp(self)
        origin, self.web = self.tmp / "web.git", self.tmp / "web"
        sh(self.tmp, "git", "init", "-q", "--bare", "-b", "main", str(origin))
        sh(self.tmp, "git", "clone", "-q", str(origin), str(self.web))
        (self.web / "page.txt").write_text("one\n")
        sh(self.web, "git", "add", ".")
        sh(self.web, "git", "commit", "-qm", "first")
        sh(self.web, "git", "push", "-q", "origin", "HEAD:main", "HEAD:lab")
        self.web_tests("true")

    def web_tests(self, command):
        text = config.CONFIG.read_text().split("[spaces.work.repos.web]")[0]
        config.CONFIG.write_text(text + WEB.format(repo=self.web, test=command))

    def started(self, others=(("web", None),), **options):
        card_id = store.create("work", "Fix both", "please fix both", "app", options, others=others)["id"]
        work.start(card_id)
        (config.card_dir(card_id) / "plan.md").write_text("# Plan\n")
        publish.submit_plan(card_id)
        return card_id

    def commit(self, card_id, *repos, text="two\n"):
        for one in store.each(store.get(card_id)):
            if one["repo"] in repos:
                (Path(one["worktree"]) / ("a.txt" if one["repo"] == "app" else "page.txt")).write_text(text)
                sh(one["worktree"], "git", "commit", "-qam", f"change {one['repo']}")

    def result(self, card_id, extra=""):
        (config.card_dir(card_id) / "result.md").write_text(
            f"# Done\n\nBoth halves.\n\n## Risk\nlow\n\n## Pull request\nThe shared words.\n{extra}")

    def handed_over(self, *repos):
        card_id = self.started()
        self.commit(card_id, *(repos or ("app", "web")))
        self.reviewed(card_id)
        checks.test_all(card_id)
        self.result(card_id)
        publish.submit_result(card_id)
        return card_id

    def prs(self):
        return {("app" if pr["base"] == "trunk" else "web"): {**pr, "number": n}
                for n, pr in json.loads((config.DATA / "filehost.json").read_text()).items()}

    def set_pr(self, repo, **fields):
        path = config.DATA / "filehost.json"
        prs = json.loads(path.read_text())
        prs[self.prs()[repo]["number"]].update(fields)
        path.write_text(json.dumps(prs))

    def test_it_starts_with_a_worktree_in_each_repo_from_that_repos_own_base(self):
        card_id = self.started()
        app, web = store.each(store.get(card_id))
        self.assertEqual((app["base"], web["base"], web["repo"]), ("trunk", "main", "web"))
        self.assertTrue((Path(app["worktree"]) / "a.txt").exists() and (Path(web["worktree"]) / "page.txt").exists())
        brief = (config.card_dir(card_id) / "brief.md").read_text()
        for part in (app["worktree"], web["worktree"], "Repo: web, targeting `main`", "More than one repo"):
            self.assertIn(part, brief)
        self.assertIn("Bash(make web:*)", json.loads(session.settings(app).read_text())["permissions"]["allow"])

    def test_one_approval_sends_a_linked_pull_request_in_each_repo(self):
        card_id = self.handed_over()
        prs = self.prs()
        self.assertEqual({k: p["draft"] for k, p in prs.items()}, {"app": True, "web": True})
        self.assertIn(f"web: file-pr/{prs['web']['number']}", prs["app"]["body"])
        self.assertIn(f"app: file-pr/{prs['app']['number']}", prs["web"]["body"])
        self.assertIn("into trunk (app) and main (web) ready", view.card(card_id)["does"]["result"])
        publish.approve_result(card_id)
        self.assertEqual({k: p["draft"] for k, p in self.prs().items()}, {"app": False, "web": False})
        self.assertEqual(store.get(card_id)["state"], "shipping")

    def test_a_repo_left_as_it_was_gets_no_pull_request(self):
        card_id = self.handed_over("web")
        self.assertEqual(list(self.prs()), ["web"])
        self.assertNotIn("also has a part", self.prs()["web"]["body"])
        publish.approve_result(card_id)
        self.set_pr("web", state="merged")
        watch.once()
        self.assertEqual(store.get(card_id)["state"], "done")

    def test_the_result_waits_for_the_tests_of_every_changed_repo(self):
        self.web_tests("false")
        card_id = self.started()
        self.commit(card_id, "app", "web")
        self.reviewed(card_id)
        self.assertEqual(checks.test_all(card_id)["exit"], 1)
        self.result(card_id)
        with self.assertRaisesRegex(Refused, "web: The tests failed.*--repo web --accept-failures"):
            publish.submit_result(card_id)
        self.web_tests("true")
        checks.test_all(card_id, only="web")
        publish.submit_result(card_id)
        self.assertEqual(view.evidence(card_id)["tests"]["exit"], 0)

    def test_the_review_is_one_diff_and_a_change_in_either_repo_needs_a_new_look(self):
        card_id = self.started()
        self.commit(card_id, "app", "web")
        diff = (self.reviewed(card_id) / "diff.patch").read_text()
        self.assertIn("b/app/a.txt", diff)
        self.assertIn("b/web/page.txt", diff)
        self.assertEqual([f["path"] for f in view.files(card_id)["files"]], ["app/a.txt", "web/page.txt"])
        checks.test_all(card_id)
        self.result(card_id)
        self.commit(card_id, "web", text="three\n")
        with self.assertRaisesRegex(Refused, "different from the one last reviewed"):
            publish.submit_result(card_id)
        folder = checks.prepare_review(card_id, fixes=True)
        self.assertNotIn("app/a.txt", (folder / "diff.patch").read_text())
        (folder / "verdicts.json").write_text('{"ok": true, "problems": []}')
        with self.assertRaisesRegex(Refused, "web: The full tests have not run"):
            publish.submit_result(card_id)

    def test_a_change_in_the_second_repo_after_handover_is_not_covered_by_approve(self):
        card_id = self.handed_over()
        self.commit(card_id, "web", text="sneaky\n")
        with self.assertRaisesRegex(Refused, "changed after"):
            publish.approve_result(card_id)

    def test_approve_that_fails_in_the_second_repo_can_be_run_again(self):
        card_id = self.handed_over()
        from integrations.filehost import Host
        real, calls = Host.ready, []

        def once(place, number):
            calls.append(number)
            if len(calls) == 2:
                raise Refused("host is down")
            real(place, number)
        with mock.patch.object(Host, "ready", once), self.assertRaises(Refused):
            publish.approve_result(card_id)
        self.assertIn("mark it ready", store.get(card_id)["needs"])
        publish.approve_result(card_id)
        self.assertEqual({p["draft"] for p in self.prs().values()}, {False})
        self.assertEqual(len(self.prs()), 2)
        self.assertEqual(len(self.asked), 1, "the second run finishes the first approval")

    def test_it_is_done_when_every_pull_request_has_merged(self):
        card_id = self.handed_over()
        publish.approve_result(card_id)
        self.set_pr("app", state="merged")
        watch.once()
        self.assertEqual(store.get(card_id)["state"], "shipping")
        self.assertIn("Merged in app", view.card(card_id)["does"]["shipping"])
        self.set_pr("web", state="declined")
        watch.once()
        self.assertIn("in web was declined", store.get(card_id)["needs"])
        self.set_pr("web", state="merged")
        watch.once()
        self.assertEqual(store.get(card_id)["state"], "done")

    def test_a_comment_in_the_second_repo_is_answered_there(self):
        card_id = self.handed_over()
        publish.approve_result(card_id)
        self.set_pr("app", state="merged")
        self.set_pr("web", comments=[{"id": 7, "by": "Mira", "text": "why?", "updated": "1"}])
        self.woken.clear()
        watch.once()
        watch.once()
        self.assertEqual(self.woken, [card_id], "once, for one comment")
        news = json.loads((config.card_dir(card_id) / "review-inbox.json").read_text())
        self.assertEqual([(n["repo"], n["id"]) for n in news], [("web", 7)])
        replies = config.card_dir(card_id) / "replies.json"
        replies.write_text('[{"comment": 7, "text": "because"}]')
        with self.assertRaisesRegex(Refused, 'needs "repo"'):
            publish.submit_result(card_id)
        replies.write_text('[{"repo": "web", "comment": 7, "text": "because"}]')
        publish.submit_result(card_id)
        publish.ship(card_id)
        self.assertEqual((self.prs()["web"]["replies"], self.prs()["app"]["replies"]), ([[7, "because"]], []))

    def test_a_fix_that_first_reaches_a_repo_after_approval_opens_its_pull_request_on_ship(self):
        card_id = self.handed_over("app")
        publish.approve_result(card_id)
        self.commit(card_id, "web")
        self.set_pr("app", state="merged")
        watch.once()
        self.assertEqual(store.get(card_id)["state"], "shipping", "the other half still has to go out")
        self.reviewed(card_id)
        checks.test_all(card_id)
        publish.submit_result(card_id)
        self.assertNotIn("web", self.prs())
        publish.ship(card_id)
        self.assertFalse(self.prs()["web"]["draft"])

    def test_a_move_belongs_to_one_repo(self):
        card_id = self.handed_over()
        self.assertEqual(list(moves.offered(store.get(card_id))), ["web/lab"])
        shown = view.card(card_id)["moves"][0]
        self.assertEqual((shown["key"], shown["label"]), ("web/lab", "Try it (web)"))
        self.assertIn("merged", moves.start(card_id, "web/lab"))
        sh(self.web, "git", "fetch", "-q")
        self.assertEqual(work.git(self.web, "show", "origin/lab:page.txt"), "two")

    def lab_in_both(self):
        text = config.CONFIG.read_text().replace("[spaces.work.repos.web]", '[spaces.work.repos.app.moves.lab]\nlabel = "Try it"\nhow = "merge"\nto = "lab"\n[spaces.work.repos.web]', 1)
        config.CONFIG.write_text(text)
        sh(self.repo, "git", "push", "-q", "origin", "HEAD:lab")

    def theirs_on_web(self):
        """Somebody else's change to the same line, on web's lab."""
        sh(self.web, "git", "checkout", "-q", "--detach", "origin/lab")
        (self.web / "page.txt").write_text("theirs\n")
        sh(self.web, "git", "commit", "-qam", "theirs")
        sh(self.web, "git", "push", "-q", "origin", "HEAD:lab")

    def test_a_move_is_offered_only_for_a_repo_the_card_changed(self):
        self.lab_in_both()
        card_id = self.handed_over("web")
        self.assertEqual(list(moves.offered(store.get(card_id))), ["web/lab"])

    def test_one_button_moves_both_and_only_when_neither_conflicts(self):
        self.lab_in_both()
        card_id = self.handed_over()
        offered = moves.offered(store.get(card_id))
        self.assertEqual(list(offered), ["app/lab", "web/lab", "*/lab"])
        self.assertEqual(offered["*/lab"]["label"], "Try it (both)")
        self.assertIn("only when none of them conflicts", view.card(card_id)["moves"][2]["does"])
        # Someone else changed the same line on web's lab: nothing goes to either.
        self.theirs_on_web()
        said = moves.start(card_id, "*/lab")
        self.assertIn("nothing was sent yet, because web conflicts", said)
        sh(self.repo, "git", "fetch", "-q")
        self.assertEqual(work.git(self.repo, "show", "origin/lab:a.txt"), "one", "app was not sent either")
        with self.assertRaisesRegex(Refused, "no open approval"):
            moves.send(card_id, "app/lab")
        # Once web's lab no longer conflicts, the one button sends both.
        sh(self.web, "git", "reset", "-q", "--hard", "HEAD~1")
        sh(self.web, "git", "push", "-q", "-f", "origin", "HEAD:lab")
        said = moves.start(card_id, "*/lab")
        self.assertEqual(said.count("merged"), 2, said)
        sh(self.repo, "git", "fetch", "-q")
        sh(self.web, "git", "fetch", "-q")
        self.assertEqual((work.git(self.repo, "show", "origin/lab:a.txt"), work.git(self.web, "show", "origin/lab:page.txt")), ("two", "two"))

    def test_a_session_cannot_press_the_one_button(self):
        self.lab_in_both()
        card_id = self.handed_over()
        with mock.patch.object(publish, "by_person", side_effect=Refused("no")), self.assertRaises(Refused):
            moves.start(card_id, "*/lab")
        sh(self.web, "git", "fetch", "-q")
        self.assertEqual(work.git(self.web, "show", "origin/lab:page.txt"), "one")

    def test_a_conflict_under_the_one_button_goes_to_the_session_which_sends_both(self):
        self.lab_in_both()
        card_id = self.handed_over()
        self.theirs_on_web()
        labs = {repo: work.git(repo, "ls-remote", "origin", "refs/heads/lab") for repo in (self.repo, self.web)}
        self.woken.clear()
        said = moves.start(card_id, "*/lab")
        self.assertEqual(self.woken, [card_id], "the session is told by itself")
        told, tree = session.pending(card_id)[-1]["text"], config.card_dir(card_id) / "move-web-lab"
        for words in ("In web: page.txt", str(tree), f"shipyard moved {card_id} '*/lab'"):
            self.assertIn(words, told)
        self.assertIn("page.txt", said)
        self.assertIn("page.txt", store.events(card_id, "move_conflict")[-1]["text"])
        with self.assertRaisesRegex(Refused, "unfinished"):
            moves.send(card_id, "*/lab")
        with self.assertRaisesRegex(Refused, "no open approval"):
            moves.send(card_id, "app/lab")  # one alone was not what they pressed
        self.assertEqual({r: work.git(r, "ls-remote", "origin", "refs/heads/lab") for r in labs}, labs, "nothing went out yet")
        (tree / "page.txt").write_text("both\n")
        sh(tree, "git", "commit", "-qam", "merged")
        moves.send(card_id, "*/lab")
        for repo, before in labs.items():
            self.assertNotEqual(work.git(repo, "ls-remote", "origin", "refs/heads/lab"), before)
        with self.assertRaisesRegex(Refused, "no open approval"):
            moves.send(card_id, "*/lab")

    def test_a_repo_that_has_it_all_does_not_hold_up_the_other(self):
        self.lab_in_both()
        config.CONFIG.write_text(config.CONFIG.read_text().replace('how = "merge"', 'how = "pick"'))
        card_id = self.handed_over()
        web = store.each(store.get(card_id))[1]
        sh(web["worktree"], "git", "push", "-q", "origin", "HEAD:lab")
        said = moves.start(card_id, "*/lab")
        self.assertIn("web: Everything is on lab already", said)
        self.assertIn("sent 1 commits to lab", said)

    def test_a_merged_card_tidies_both_worktrees_and_keeps_one_with_lost_work(self):
        card_id = self.handed_over()
        trees = [Path(one["worktree"]) for one in store.each(store.get(card_id))]
        publish.approve_result(card_id)
        for one in store.each(store.get(card_id)):
            self.set_pr(one["repo"], state="merged", head=checks.head(one))
        watch.once()
        (trees[1] / "new.txt").write_text("not committed")
        with mock.patch.object(session, "claude", return_value="[]"):
            said = cleanup.tidy(store.get(card_id))
        self.assertEqual([t.exists() for t in trees], [False, True])
        self.assertIn("never committed", said)

    def test_stacked_on_a_card_that_shares_one_repo(self):
        below = self.handed_over("web")
        above = store.create("work", "Next", "next", "app", {"after": below, "stack": True}, others=[("web", None)])["id"]
        work.start(above)
        app, web = store.each(store.get(above))
        self.assertEqual(app["base"], "trunk")
        self.assertEqual(web["base"], store.each(store.get(below))[1]["branch"])
        self.assertEqual((Path(web["worktree"]) / "page.txt").read_text(), "two\n")
        publish.approve_result(below)
        self.set_pr("web", state="merged")
        watch.once()
        self.assertIsNotNone(work.unstack(above) or not work.stacked(store.get(above)))
        self.assertEqual(store.each(store.get(above))[1]["base"], "main")

    def run_cli(self, *words):
        """The command line, against this test's board."""
        env = {k: v for k, v in os.environ.items() if k not in ("SHIPYARD_CARD", "SHIPYARD_ACTOR")}
        return subprocess.run([sys.executable, str(config.ROOT / "shipyard"), *words], capture_output=True, text=True,
                              env={**env, "SHIPYARD_DATA": str(config.DATA), "SHIPYARD_CONFIG": str(config.CONFIG)})

    def test_a_fix_that_missed_its_merged_pull_request_is_never_lost_in_silence(self):
        card_id = self.handed_over()
        publish.approve_result(card_id)
        self.commit(card_id, "app", text="a late fix\n")
        self.set_pr("app", state="merged")
        for press in (publish.submit_result, publish.ship):
            with self.assertRaisesRegex(Refused, "app: Pull request #1 has merged"):
                press(card_id)
        self.set_pr("web", state="merged")
        watch.once()
        self.assertEqual(store.get(card_id)["state"], "shipping")
        self.assertIn("before the last fix", store.get(card_id)["needs"])
        app = store.get(card_id)
        sh(app["worktree"], "git", "branch", f"later/{card_id}")
        sh(app["worktree"], "git", "reset", "--keep", app["pr"]["pushed"])
        watch.once()
        self.assertEqual(store.get(card_id)["state"], "done")

    def test_a_merged_branch_is_not_pushed_back(self):
        card_id = self.handed_over()
        publish.approve_result(card_id)
        app = store.get(card_id)
        sh(self.repo, "git", "push", "-q", "origin", "--delete", app["branch"])
        self.set_pr("app", state="merged")  # and the watcher has not looked yet
        (config.card_dir(card_id) / "replies.json").write_text('[{"repo": "web", "comment": 7, "text": "because"}]')
        publish.submit_result(card_id)
        publish.ship(card_id)
        self.assertEqual(work.git(self.repo, "ls-remote", "--heads", "origin", app["branch"]), "")
        self.assertEqual(self.prs()["web"]["replies"], [[7, "because"]])

    def test_sent_back_and_every_pull_request_merged_before_anything_new_it_finishes_as_merged(self):
        card_id = self.handed_over()
        publish.send_back(card_id, "word it better", "person")
        for one in store.each(store.get(card_id)):
            sh(one["worktree"], "git", "push", "-q", "origin", f"{one['branch']}:{one['base']}")  # merged there: each base has it now
        self.set_pr("app", state="merged")
        self.set_pr("web", state="merged")
        publish.submit_result(card_id)
        self.assertEqual(store.get(card_id)["state"], "result_ready")
        card = publish.approve_result(card_id)
        self.assertEqual((card["state"], work.merged(card)), ("done", True))

    def test_sent_back_and_merged_in_the_one_repo_it_changed_it_finishes_as_merged(self):
        card_id = self.handed_over("app")
        publish.send_back(card_id, "word it better", "person")
        self.set_pr("app", state="merged")
        publish.submit_result(card_id)
        self.assertEqual(publish.approve_result(card_id)["state"], "done")

    def test_changing_the_repos_after_a_failed_start_never_mixes_them_up(self):
        card_id = store.create("work", "Fix", "fix", "app", others=[("web", "nope")])["id"]
        with self.assertRaisesRegex(Refused, "^web: "):
            work.start(card_id)
        self.assertIsNone(store.get(card_id)["worktree"], "a wrong base is found before any worktree is made")
        tree = self.tmp / "by-hand"
        sh(self.repo, "git", "worktree", "add", "-q", "-b", "x", str(tree), "origin/trunk")
        store.update(card_id, worktree=str(tree), branch="x")
        self.assertIn("has a worktree in app", self.run_cli("set", card_id, "repo=web").stderr)
        self.assertEqual(self.run_cli("set", card_id, "repo=web,app").returncode, 0)
        web, app = store.each(store.get(card_id))
        self.assertEqual((web["repo"], web["worktree"], app["worktree"], app["branch"]), ("web", None, str(tree), "x"))

    def test_a_declined_one_does_not_silence_the_other_and_the_card_can_go_on_without_it(self):
        card_id = self.handed_over()
        publish.approve_result(card_id)
        self.assertIn("is open", self.run_cli("drop", card_id, "app").stderr)
        self.set_pr("app", state="declined")
        self.set_pr("web", comments=[{"id": 7, "by": "Mira", "text": "why?", "updated": "1"}])
        self.woken.clear()
        watch.once()
        self.assertEqual(self.woken, [card_id])
        self.assertIn("in app was declined", store.get(card_id)["needs"])
        self.assertEqual(self.run_cli("drop", card_id, "app").returncode, 0)
        self.assertIsNone(store.get(card_id)["needs"])
        self.assertIn("last one", self.run_cli("drop", card_id, "web").stderr)
        self.set_pr("web", state="merged")
        watch.once()
        self.assertEqual(store.get(card_id)["state"], "done")

    def test_a_repo_whose_change_was_taken_out_is_not_sent(self):
        card_id = self.handed_over()
        publish.send_back(card_id, "leave web alone", "person")
        web = store.each(store.get(card_id))[1]
        sh(web["worktree"], "git", "reset", "-q", "--hard", "origin/main")
        self.reviewed(card_id)
        checks.test_all(card_id)
        with self.assertRaisesRegex(Refused, "web: Pull request #2 has nothing in it"):
            publish.submit_result(card_id)
        self.set_pr("web", state="declined")
        self.run_cli("drop", card_id, "web")
        publish.submit_result(card_id)
        publish.approve_result(card_id)
        self.assertEqual({k: p["draft"] for k, p in self.prs().items()}, {"app": False, "web": True})

    def test_unstacking_that_fails_in_one_repo_starts_over_whole(self):
        below = self.handed_over()
        above = store.create("work", "Next", "next", "app", {"after": below, "stack": True}, others=[("web", None)])["id"]
        work.start(above)
        publish.approve_result(below)
        for repo in ("app", "web"):
            self.set_pr(repo, state="merged")
        watch.check(store.get(below))
        real = work.git

        def fails(where, *args, **more):
            if args[0] == "fetch" and str(where) == str(self.web):
                raise Refused("no network")
            return real(where, *args, **more)
        with mock.patch.object(work, "git", fails), self.assertRaises(Refused):
            work.unstack(above)
        work.unstack(above)
        said = session.pending(above)[-1]["text"]
        self.assertTrue("in app: fetch" in said and "in web: fetch" in said, said)

    def test_stacked_on_a_card_that_merged_in_one_repo_only(self):
        below = self.handed_over()
        publish.approve_result(below)
        self.set_pr("app", state="merged")
        watch.once()
        new = store.create("work", "Next", "next", "app", {"after": below, "stack": True}, others=[("web", None)])["id"]
        work.start(new)
        app, web = store.each(store.get(new))
        self.assertEqual((app["base"], web["base"] != "main", work.stacked(store.get(new))), ("trunk", True, {"web": "main"}))

    def test_a_reply_needs_a_repo_with_a_pull_request(self):
        card_id = self.handed_over("app")
        publish.approve_result(card_id)
        (config.card_dir(card_id) / "replies.json").write_text('[{"repo": "web", "comment": 7, "text": "because"}]')
        with self.assertRaisesRegex(Refused, "the one its pull request is in: app"):
            publish.submit_result(card_id)

    def test_filing_says_what_cannot_be(self):
        for others, kind, why in (([("app", None)], "feature", "named twice"), ([("nope", None)], "feature", "No repo called nope"), ([("nope", "main")], "feature", "No repo called nope"),
                                  ([("web", None)], "review", "has one repo")):
            with self.assertRaisesRegex(Refused, why):
                store.create("work", "t", "a", "app", {"kind": kind}, others=others)

    def test_the_flow_says_which_repos_go_together(self):
        text = config.CONFIG.read_text()
        config.CONFIG.write_text(text.replace('base = "main"\n', 'base = "main"\ntogether = ["app"]\n'))
        self.assertIn("app first", dict(flow.lines("work", "web"))["Several repos"])
        self.assertEqual(flow.problems("work", "web"), [])
        self.assertEqual(view.state()["spaces"][0]["together"], {"app": [], "web": ["app"]})
        config.CONFIG.write_text(text.replace('base = "main"\n', 'base = "main"\ntogether = ["gone"]\n'))
        self.assertIn("together names gone", flow.problems("work", "web")[0])
