"""Editing a card after it was filed: what can change when, what another space clears, and that no edit slips past a start or a handover."""

import json
import os
import subprocess
import sys
import threading
import unittest
from unittest import mock

from core import config, edit, publish, session, store, work
from core.config import Refused
from tests import test_card, test_dashboard

MORE = """
[spaces.work.repos.api]
path = "{api}"
base = "trunk"
host = "file"
test = "true"
[spaces.work.story]
kind = "shortcut"
team = "one"
[spaces.client]
model = "sonnet"
[spaces.client.defaults]
autonomy = "attended"
screenshots = false
story = "none"
[spaces.client.repos.app]
path = "{repo}"
base = "release"
host = "file"
[spaces.personal]
"""
CLAUDE = """#!/bin/sh
case "$*" in *nonsense*) echo '[claude-code:unrecognized_model] {"model":"nonsense"}' ;; esac
echo "$*" >> "%s"
case "$1" in agents) echo "[]" ;; *) echo "Not logged in" ;; esac
"""


class EditTest(unittest.TestCase):
    started = test_card.CardTest.started
    call = test_dashboard.DashboardTest.call

    def setUp(self):
        test_dashboard.DashboardTest.setUp(self)
        with open(config.CONFIG, "a") as f:
            f.write(MORE.format(repo=self.repo, api=self.tmp / "api"))
        test_card.sh(self.tmp, "git", "clone", "-q", "--bare", str(self.tmp / "origin.git"), str(self.tmp / "api.git"))
        test_card.sh(self.tmp, "git", "clone", "-q", str(self.tmp / "api.git"), str(self.tmp / "api"))
        test_card.sh(self.tmp / "api", "git", "push", "-q", "origin", "HEAD:next")
        for branch in ("release", "next"):
            test_card.sh(self.repo, "git", "push", "-q", "origin", f"HEAD:{branch}")
        tool = self.tmp / "bin" / "claude"
        tool.parent.mkdir()
        tool.write_text(CLAUDE % (self.tmp / "asked"))
        tool.chmod(0o755)
        self.stories = []
        made = mock.patch("integrations.shortcut.create", side_effect=lambda *a: self.stories.append(a) or f"sc-{6 + len(self.stories)}")
        sent = mock.patch("integrations.shortcut._call", side_effect=AssertionError("no test talks to a real story tracker"))
        path = mock.patch.dict(os.environ, {"PATH": f"{tool.parent}:{os.environ['PATH']}"})
        for patch in (made, sent, path):
            patch.start()
            self.addCleanup(patch.stop)

    def filed(self, repo="app", others=(), **options):
        return store.create("work", "Fix the thing", "please fix it", repo, options, others=others)["id"]

    def change(self, card_id, seen=None, **given):
        return edit.change(card_id, given, "person", seen)

    def refused(self, words, card_id, **given):
        before = store.get(card_id)
        with self.assertRaisesRegex(Refused, words):
            self.change(card_id, **given)
        # When it was last touched can move: a repo that could not join was tried first.
        self.assertEqual({**store.get(card_id), "updated": ""}, {**before, "updated": ""}, "a refused edit changes nothing")

    # --- before it starts ---

    def test_every_field_changes_from_the_form_and_the_brief_follows(self):
        card_id = self.filed()
        page = f"/api/card/{card_id}/edit"
        got = self.call("GET", page)[1]
        fields = {**got["fields"], "title": "Another", "ask": "do this", "model": "haiku", "kind": "bug", "guidance": "small", "short": "two words",
                  "repos": [{"repo": "api", "base": "next"}, {"repo": "app", "base": ""}], "branch": "mine/one", "screenshots": False, "story": "sc-12"}
        self.assertEqual(self.call("POST", page, {"seen": got["seen"], "fields": fields})[0], 200)
        card = store.get(card_id)
        self.assertEqual((card["title"], card["ask"], card["model"], card["repo"], card["base"], card["branch"]), ("Another", "do this", "haiku", "api", "next", "mine/one"))
        self.assertEqual([(m["repo"], m["base"]) for m in card["more"]], [("app", "trunk")])
        self.assertEqual((card["options"]["kind"], card["options"]["story"], card["options"]["screenshots"]), ("bug", "sc-12", False))
        self.assertIn("> do this", (config.card_dir(card_id) / "brief.md").read_text())
        self.assertEqual(store.events(card_id, "set")[0]["data"]["was"]["ask"], "please fix it", "the first words are kept")
        self.assertEqual(self.call("POST", page, {"seen": got["seen"], "fields": fields})[0], 409, "a form opened before that edit is stale")

    def test_what_does_not_exist_is_refused(self):
        card_id = self.filed()
        self.refused("no model nonsense", card_id, model="nonsense")
        self.refused("no branch nope", card_id, base="nope")
        self.refused("no branch nope", card_id, repos=[{"repo": "app"}, {"repo": "api", "base": "nope"}])
        self.refused("no branch nope", self.filed(kind="review", review_pr="4"), base="nope")
        self.refused("No repo called", card_id, repos=[{"repo": "other"}])
        self.refused("no card s-99", card_id, after="s-99")
        self.refused("cannot name itself", card_id, pair=card_id)
        self.refused("shared branch", card_id, branch="trunk")
        self.refused("true or false", card_id, stack="maybe")
        self.refused("no field", card_id, state="done")
        self.refused("needs a title", card_id, title="  ")
        self.change(card_id, model="claude-something-9", base="next")
        self.assertEqual((store.get(card_id)["model"], store.get(card_id)["base"]), ("claude-something-9", "next"))
        self.assertIn("--bare", (self.tmp / "asked").read_text(), "asked without a login, so nothing is sent")

    def test_a_label_can_be_fixed_while_the_repo_cannot_be_reached(self):
        card_id = self.filed()
        test_card.sh(self.repo, "git", "remote", "set-url", "origin", str(self.tmp / "gone"))
        self.change(card_id, title="Offline")
        self.refused("could not be read", card_id, base="next")

    def test_no_card_session_can_edit_any_card(self):
        card_id = self.filed()
        env = {**os.environ, "SHIPYARD_DATA": str(config.DATA), "SHIPYARD_CONFIG": str(config.CONFIG), "SHIPYARD_CARD": "s-9"}
        done = subprocess.run([sys.executable, str(config.ROOT / "shipyard"), "set", card_id, "title=Mine"], env=env, capture_output=True, text=True)
        self.assertEqual((done.returncode, store.get(card_id)["title"]), (1, "Fix the thing"))
        self.assertIn("session cannot edit", done.stderr)
        del env["SHIPYARD_CARD"]
        done = subprocess.run([sys.executable, str(config.ROOT / "shipyard"), "set", card_id, "title=Mine", "repo=app:next,api"], env=env, capture_output=True, text=True)
        self.assertEqual((done.returncode, store.get(card_id)["title"], store.get(card_id)["base"]), (0, "Mine", "next"), done.stderr)
        self.assertIn("Bash(*shipyard set *)", (config.ROOT / "template" / "permissions.json").read_text())

    # --- another space ---

    def test_another_space_keeps_what_fits_and_says_what_it_cleared(self):
        card_id = self.filed(others=[("api", None)], story="sc-12", stack=False)
        got = self.call("GET", f"/api/card/{card_id}/edit/client")[1]
        self.assertEqual(store.get(card_id)["space"], "work", "looking changes nothing")
        said = " ".join(self.change(card_id, space="client"))
        for words in ("api is not in client", "Story sc-12", "model is now sonnet", "now waits for approval", "client's defaults"):
            self.assertIn(words, said)
            self.assertIn(words, " ".join(got["notes"]))
        card = store.get(card_id)
        self.assertEqual((card["space"], card["repo"], card["base"], card["more"], card["model"]), ("client", "app", "release", [], "sonnet"))
        self.assertEqual({k: card["options"][k] for k in ("autonomy", "screenshots", "story")}, {"autonomy": "attended", "screenshots": False, "story": "none"})
        self.assertEqual(edit.fields(card), got["fields"], "the form showed exactly this")

    def test_a_move_never_takes_the_plan_approval_away_or_a_choice(self):
        card_id = store.create("client", "Fix", "please", "app", {"unit_tests": False}, model="haiku", base="next")["id"]
        self.change(card_id, space="work")
        card = store.get(card_id)
        self.assertEqual((card["options"]["autonomy"], card["options"]["unit_tests"], card["model"], card["base"]), ("attended", False, "haiku", "next"))
        self.assertTrue(card["options"]["screenshots"], "only client's default, so work's now")

    def test_a_queued_card_that_loses_its_repos_leaves_the_queue(self):
        card_id = self.filed()
        store.move(card_id, "assigned", "person")
        self.assertIn("back to the Inbox", " ".join(self.change(card_id, space="personal")))
        card = store.get(card_id)
        self.assertEqual((card["state"], card["repo"], card["base"], store.type_of(card)), ("inbox", None, None, "personal"))

    # --- around a start ---

    def half_started(self, **options):
        """A start that made its story and first worktree, then failed."""
        card_id = self.filed(others=[("api", None)], **options)
        real = work._worktree

        def fails(one):
            if one["repo"] == "api":
                raise Refused("disk full")
            real(one)
        with mock.patch.object(work, "_worktree", fails), self.assertRaises(Refused):
            work.start(card_id)
        return card_id

    def test_after_a_start_that_failed_halfway_what_it_made_stays(self):
        card_id = self.half_started()
        tree, branch = store.get(card_id)["worktree"], store.get(card_id)["branch"]
        self.assertEqual(edit.look(card_id)["made"], ["app"])
        self.refused("stays in work", card_id, space="client")
        self.refused("worktree in app already", card_id, base="next")
        self.refused("old branch", card_id, branch="mine")
        self.refused("has the story sc-7", card_id, story="none")
        self.assertIn("old names", " ".join(self.change(card_id, title="New words", repos=[{"repo": "app"}])))
        self.assertIsNone(store.get(card_id)["needs"], "so the loop tries it again")
        work.start(card_id, "loop")
        card = store.get(card_id)
        self.assertEqual((card["state"], card["worktree"], card["branch"], card["more"]), ("planning", tree, branch, []))

    def test_a_story_made_by_a_failed_start_is_left_behind_in_its_own_tracker(self):
        card_id = self.filed()
        with mock.patch.object(work, "_worktree", side_effect=Refused("no")), self.assertRaises(Refused):
            work.start(card_id)
        self.assertEqual(store.get(card_id)["story"], "sc-7")
        self.assertIn("sc-7 is in work's story tracker", " ".join(self.change(card_id, space="client")))
        self.assertIsNone(store.get(card_id)["story"])

    def test_a_stacked_card_whose_start_failed_can_take_another_base(self):
        below = self.started()
        for state in ("building", "result_ready"):
            store.move(below, state, "session")
        card_id = self.filed(after=below, stack=True)
        with mock.patch.object(work, "_worktree", side_effect=Refused("no")), self.assertRaises(Refused):
            work.start(card_id)
        self.assertEqual(edit.look(card_id)["fields"]["repos"], [{"repo": "app", "base": "trunk"}], "its real base")
        self.change(card_id, stack=False, base="next")
        self.assertEqual((store.get(card_id)["base"], "stack_base" in store.get(card_id)["options"]), ("next", False))

    def test_an_edit_and_a_start_never_overlap(self):
        card_id, began, go = self.filed(), threading.Event(), threading.Event()
        real = work._worktrees

        def slow(card):
            began.set()
            go.wait(10)
            real(card)
        with mock.patch.object(work, "_worktrees", slow):
            start = threading.Thread(target=work.start, args=(card_id,))
            start.start()
            began.wait(10)
            self.assertTrue(self.call("GET", f"/api/card/{card_id}")[1]["starting"])
            self.assertTrue(edit.look(card_id)["starting"])
            self.refused("starting right now", card_id, base="next")
            go.set()
            start.join()
        self.assertEqual(store.get(card_id)["base"], "trunk")
        self.refused("branch exists", card_id, branch="next")

    def test_a_start_pressed_during_an_edit_is_not_lost(self):
        card_id = self.filed()
        lock = session.take(config.card_dir(card_id) / "start.lock")
        threading.Timer(0.3, lock.close).start()
        self.assertEqual(work.start(card_id)["state"], "planning")

    def test_a_card_that_starts_while_an_edit_is_checked_is_left_alone(self):
        card_id, real = self.filed(), edit._branch_there

        def meanwhile(*args):
            work.start(card_id)
            return real(*args)
        with mock.patch.object(edit, "_branch_there", meanwhile), self.assertRaises(Refused):
            self.change(card_id, base="next")
        self.assertEqual(store.get(card_id)["base"], "trunk")

    def test_two_edits_at_once_do_not_undo_each_other(self):
        card_id, real = self.filed(), edit._branch_there

        def meanwhile(*args):
            store.amend(card_id, {"kind": "bug"})
            return real(*args)
        with mock.patch.object(edit, "_branch_there", meanwhile), self.assertRaisesRegex(Refused, "changed while"):
            self.change(card_id, base="next")
        self.assertEqual((store.get(card_id)["base"], store.get(card_id)["options"]["kind"]), ("trunk", "bug"))

    # --- the title, at any stage ---

    def test_a_later_title_is_only_a_label(self):
        card_id = self.started()
        branch = store.get(card_id)["branch"]
        self.assertIn("keep their old names", " ".join(self.change(card_id, title="A better title")))
        self.change(card_id, title="The best title")
        publish.submit_plan(card_id)
        test_card.CardTest.commit(self, card_id)
        test_card.CardTest.reviewed(self, card_id)
        test_card.checks.run_tests(card_id, "true")
        (config.card_dir(card_id) / "result.md").write_text("# Done\n\nBody.\n\n## Risk\nlow\n")
        publish.submit_result(card_id)
        card = store.get(card_id)
        pull = json.loads((config.DATA / "filehost.json").read_text())["1"]
        self.assertEqual((card["title"], card["branch"], pull["title"]), ("The best title", branch, "feature: Fix the thing [sc-7]"))
        self.assertIn("Fix the thing", session.name(card))
        with mock.patch("integrations.shortcut.to_review"):
            publish.approve_result(card_id)
        store.move(card_id, "done", "watcher", "merged")
        self.change(card_id, title="Done, and renamed")
        self.assertEqual(self.call("GET", f"/api/card/{card_id}")[1]["first_title"], "Fix the thing")

    def test_a_title_changed_before_the_start_names_everything(self):
        card_id = self.filed()
        self.assertEqual(self.change(card_id, title="Better words"), [])
        work.start(card_id)
        self.assertIn("better-words", store.get(card_id)["branch"])

    # --- while a session plans or builds ---

    def plan(self, card_id, text):
        (config.card_dir(card_id) / "plan.md").write_text(f"# Plan\n\n{text}\n")

    def news(self, card_id):
        path = config.card_dir(card_id) / "news.txt"
        return path.read_text() if path.exists() else ""

    def building(self, **options):
        card_id = self.started(**options)
        publish.submit_plan(card_id)
        if store.get(card_id)["state"] == "plan_ready":
            publish.approve_plan(card_id)
        return card_id

    def result(self, card_id, change=None):
        card = store.get(card_id)
        test_card.CardTest.reviewed(self, card_id)
        test_card.checks.test_all(card_id, "true" if not card["more"] else None)
        (config.card_dir(card_id) / "result.md").write_text("# Done\n\nBody.\n\n## Risk\nlow\n")
        return publish.submit_result(card_id, change=change)

    def pulls(self):
        return json.loads((config.DATA / "filehost.json").read_text())

    def test_the_form_offers_what_can_change_at_each_stage(self):
        card_id = self.started(autonomy="attended")
        offers = lambda: set(self.call("GET", f"/api/card/{card_id}/edit")[1]["open"])  # noqa: E731
        most = {"title", "ask", "guidance", "repos", "kind", "model", "story", "autonomy", "screenshots", "pair"}
        self.assertTrue(most <= offers() and not {"space", "branch", "after", "stack", "review_pr"} & offers())
        publish.submit_plan(card_id)
        self.assertTrue(most - {"autonomy"} <= offers() and "autonomy" not in offers())
        publish.approve_plan(card_id)
        self.assertTrue(most <= offers())
        for key, value, why in (("space", "client", "login and story"), ("branch", "mine", "branch exists"), ("after", "s-1", "started")):
            self.refused(why, card_id, **{key: value})
        test_card.CardTest.commit(self, card_id)
        self.result(card_id)
        self.assertEqual(offers(), {"title", "short"})
        self.refused("send it back first", card_id, ask="more")

    def test_a_session_in_the_middle_of_a_turn_hears_it_at_its_next_step(self):
        card_id = self.building()
        self.change(card_id, ask="the new words", guidance="small", kind="bug", screenshots=False)
        told = self.news(card_id)
        for words in ("the new words", "please fix it", "Now: small", "kind is bug now. It was feature", "screenshots is off", "--change 1"):
            self.assertIn(words, told)
        settings = json.loads(session.settings(store.get(card_id)).read_text())
        command = settings["hooks"]["PostToolUse"][0]["hooks"][0]["command"]
        hook = lambda **used: subprocess.run(["sh", "-c", command], input=json.dumps(used), capture_output=True, text=True)  # noqa: E731
        self.assertEqual(hook(agent_id="a-helper").stdout, "", "a helper agent would keep it to itself")
        said = json.loads(hook(tool_name="Bash").stdout)["hookSpecificOutput"]
        self.assertEqual((said["hookEventName"], said["additionalContext"]), ("PostToolUse", told))
        self.assertEqual((hook(tool_name="Bash").stdout, hook(tool_name="Bash").returncode), ("", 0), "once")

    def test_nothing_made_for_the_card_as_it_was_is_taken(self):
        card_id = self.building()
        test_card.CardTest.commit(self, card_id)
        self.change(card_id, guidance="keep the old name working")
        with self.assertRaisesRegex(Refused, "(?s)not taken.*keep the old name working.*submit s-1 result --change 1"):
            self.result(card_id)
        self.assertFalse((config.DATA / "filehost.json").exists(), "nothing was pushed or opened")
        self.assertEqual(self.result(card_id, change=1)["state"], "result_ready")
        self.assertEqual([e for e in session.pending(card_id) if "change" in e["data"]], [], "it knows, so no late message about it")
        publish.send_back(card_id, "shorter", "person")
        self.assertEqual(self.result(card_id)["state"], "result_ready", "the number is asked for once")

    def test_a_plan_for_the_old_request_is_never_taken(self):
        for autonomy, ends in (("attended", "plan_ready"), ("autonomous", "building")):
            with self.subTest(autonomy):
                card_id = store.create("client", "Fix", "the old words", "app", {"autonomy": autonomy})["id"]
                work.start(card_id)
                self.plan(card_id, "for the old words")
                self.change(card_id, ask="the new words")
                self.plan(card_id, "finished in that same turn, still for the old words")
                with self.assertRaisesRegex(Refused, "(?s)not taken.*the new words.*--change 1"):
                    publish.submit_plan(card_id)
                with self.assertRaisesRegex(Refused, "still the one"):
                    publish.submit_plan(card_id, 1)
                self.plan(card_id, "for the new words")
                self.assertEqual(publish.submit_plan(card_id, 1)["state"], ends)

    def test_a_plan_that_waits_goes_back_and_cannot_be_approved(self):
        card_id = self.started(autonomy="attended")
        publish.submit_plan(card_id)
        ref = self.call("GET", f"/api/card/{card_id}")[1]["plan"]["ref"]
        self.woken.clear()
        said = self.call("POST", f"/api/card/{card_id}/edit", {"fields": {"ask": "the new words"}})[1]["said"]
        self.assertIn("sent back", " ".join(said))
        self.assertEqual((store.get(card_id)["state"], self.woken), ("planning", [card_id]))
        self.assertEqual(self.call("POST", f"/api/card/{card_id}/approve-plan", {"ref": ref})[0], 409)
        brief = (config.card_dir(card_id) / "brief.md").read_text()
        self.assertTrue("> the new words" in brief and "--change 1" in brief and "please fix it" not in brief)

    def test_a_small_change_leaves_a_waiting_plan_and_goes_with_its_approval(self):
        card_id = self.started(autonomy="attended")
        publish.submit_plan(card_id)
        self.woken.clear()
        self.change(card_id, screenshots=False)
        self.assertEqual((store.get(card_id)["state"], self.woken), ("plan_ready", []))
        publish.approve_plan(card_id)
        self.assertIn("screenshots is off", " ".join(e["text"] for e in session.pending(card_id)))

    def test_a_new_request_while_building_is_planned_again_when_plans_wait(self):
        card_id = self.building(autonomy="attended")
        self.change(card_id, ask="the new words")
        self.assertEqual(store.get(card_id)["state"], "planning")
        self.assertIsNone(store.approval(card_id, "plan"), "the old yes was for something else")
        with self.assertRaisesRegex(Refused, "submit s-1 plan --change 1"):
            publish.submit_result(card_id)
        other = self.building(short="second")
        self.change(other, ask="the new words")
        self.assertEqual(store.get(other)["state"], "building")

    def test_a_new_base_moves_the_commits_and_the_open_pull_request(self):
        card_id = self.building()
        test_card.CardTest.commit(self, card_id)
        self.result(card_id)
        self.assertEqual(self.pulls()["1"]["base"], "trunk")
        publish.send_back(card_id, "it goes into next", "person")
        # trunk has something that next must not get by accident
        tree = store.get(card_id)["worktree"]
        (self.repo / "b.txt").write_text("only for trunk\n")
        test_card.sh(self.repo, "git", "add", ".")
        test_card.sh(self.repo, "git", "commit", "-qm", "only for trunk")
        test_card.sh(self.repo, "git", "push", "-q", "origin", "HEAD:trunk")
        test_card.sh(tree, "git", "fetch", "-q")
        test_card.sh(tree, "git", "rebase", "-q", "origin/trunk")
        self.change(card_id, base="next")
        command = next(part for part in self.news(card_id).split("`") if part.startswith("git rebase"))
        with self.assertRaisesRegex(Refused, "still holds commits of trunk"):
            self.result(card_id, change=1)
        test_card.sh(tree, *command.split())
        self.result(card_id, change=1)
        self.assertEqual(self.pulls()["1"]["base"], "next", "it was opened for trunk")
        self.assertEqual(work.git(tree, "diff", "--name-only", "origin/next...HEAD"), "a.txt")

    def test_a_repo_can_join_and_leave_while_it_is_built(self):
        card_id = self.building()
        self.change(card_id, repos=[{"repo": "app", "base": ""}, {"repo": "api", "base": "next"}])
        app, api = store.each(store.get(card_id))
        self.assertEqual((app["base"], api["base"], os.path.exists(api["worktree"])), ("trunk", "next", True))
        self.assertIn(api["worktree"], self.news(card_id))
        self.refused("session lives there", card_id, repos=[{"repo": "api"}])
        test_card.sh(api["worktree"], "touch", "started")
        self.refused("work in it", card_id, repos=[{"repo": "app"}])
        os.remove(f"{api['worktree']}/started")
        self.change(card_id, repos=[{"repo": "app"}])
        self.assertEqual((store.get(card_id)["more"], os.path.exists(api["worktree"])), ([], False))
        self.assertIn("api is no longer part", self.news(card_id))

    def test_a_repo_that_cannot_join_is_said_and_the_rest_is_kept(self):
        card_id = self.building()
        with mock.patch.object(work, "_worktree", side_effect=Refused("disk full")):
            self.refused("disk full", card_id, repos=[{"repo": "app"}, {"repo": "api"}])
            said = " ".join(self.change(card_id, guidance="small", repos=[{"repo": "app"}, {"repo": "api"}]))
        self.assertIn("api was not added: disk full", said)
        self.assertEqual((store.get(card_id)["more"], store.get(card_id)["options"]["guidance"]), ([], "small"))
        self.assertNotIn("api", self.news(card_id))
        self.assertNotIn("api", store.changes(card_id)[-1]["text"], "nor does the log say it was")
        waits = self.started(autonomy="attended", short="second")
        publish.submit_plan(waits)
        with mock.patch.object(work, "_worktree", side_effect=Refused("disk full")):
            self.change(waits, screenshots=False, repos=[{"repo": "app"}, {"repo": "api"}])
        self.assertEqual(store.get(waits)["state"], "plan_ready", "a plan does not go back for a repo that never came")

    def test_the_story_and_the_kind_can_change(self):
        card_id = self.building()
        self.assertEqual(store.get(card_id)["story"], "sc-7")
        self.change(card_id, story="12")
        self.assertEqual(store.get(card_id)["story"], "sc-12")
        self.refused("has the story sc-12", card_id, story="create")
        self.change(card_id, story="none")
        self.change(card_id, story="create")
        self.assertEqual((store.get(card_id)["story"], len(self.stories)), ("sc-8", 2))
        self.change(card_id, kind="research")
        self.change(card_id, kind="bug")
        self.refused("file one for the pull request", card_id, kind="review")
        test_card.CardTest.commit(self, card_id)
        self.refused("has code already", card_id, kind="research")

    def test_an_edit_waits_out_a_handover(self):
        card_id = self.started()
        with work.alone(card_id):
            self.refused("being changed right now", card_id, ask="more")
            hand = threading.Thread(target=publish.submit_plan, args=(card_id,))
            hand.start()  # and a handover waits out an edit
            self.assertEqual(store.get(card_id)["state"], "planning")
        hand.join()
        self.assertEqual(store.get(card_id)["state"], "building")

    # --- whether the plan waits ---

    def test_the_switch_holds_a_plan_that_is_being_written(self):
        card_id = self.started()
        self.assertEqual(self.call("POST", f"/api/card/{card_id}/edit", {"fields": {"autonomy": "attended"}})[0], 200)
        self.assertEqual(len(self.asked), 1, "asks that it is the person")
        self.assertIn("Attended", (config.card_dir(card_id) / "brief.md").read_text())
        self.assertEqual(publish.submit_plan(card_id)["state"], "plan_ready")
        self.refused("approve it, or send it back", card_id, autonomy="autonomous")

    def test_the_switch_can_let_a_plan_go_on(self):
        card_id = self.started(autonomy="attended")
        self.change(card_id, autonomy="autonomous")
        self.assertEqual(publish.submit_plan(card_id)["state"], "building")

    def test_only_the_person_has_the_switch(self):
        card_id = self.started()
        with mock.patch.object(publish, "by_person", test_card_by_person), mock.patch.dict(os.environ, {"SHIPYARD_ACTOR": "liaison", "CLAUDECODE": "1"}):
            self.refused("A session cannot", card_id, autonomy="attended")
            self.change(card_id, guidance="the rest is the liaison's to pass on")

    def test_an_edit_and_a_restack_keep_each_others_options(self):
        card_id = self.started()
        old = store.get(card_id)
        store.amend(card_id, {"stack_base": {"app": "trunk"}})
        self.change(card_id, short="two words")
        store.amend(card_id, {}, ("stack_base",))
        self.assertEqual(store.get(card_id)["options"], {**old["options"], "short": "two words"})


test_card_by_person = publish.by_person  # the real one, from before any test stands in for it

if __name__ == "__main__":
    unittest.main()
