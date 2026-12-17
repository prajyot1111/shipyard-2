"""The Dashboard's server: who may talk to it, what it serves, and that it approves only what was read."""

import http.client
import json
import threading
import unittest
from unittest import mock

from core import config, publish, session, store
from core.config import Refused
from dashboard import server
from tests import test_card


class DashboardTest(unittest.TestCase):
    started = test_card.CardTest.started

    def setUp(self):
        test_card.CardTest.setUp(self)
        self.web = server.make(0)
        threading.Thread(target=self.web.serve_forever, daemon=True).start()
        self.addCleanup(self.web.server_close)
        self.addCleanup(self.web.shutdown)

    def call(self, method, path, body=None, **headers):
        link = http.client.HTTPConnection("127.0.0.1", self.web.server_port, timeout=20)
        if method == "POST":
            headers = {"Content_Type": "application/json", "X_Shipyard": "1", **headers}
        link.request(method, path, json.dumps(body) if body is not None else None,
                     {k.replace("_", "-"): v for k, v in headers.items()})
        answer = link.getresponse()
        raw = answer.read()
        link.close()
        is_json = "json" in (answer.headers["Content-Type"] or "")
        return answer.status, json.loads(raw) if is_json else raw.decode()

    def plan_waiting(self):
        card_id = self.started(autonomy="attended")
        publish.submit_plan(card_id)
        return card_id

    def test_only_its_own_pages_may_talk_to_it(self):
        path = f"/api/card/{self.plan_waiting()}/note"
        self.assertEqual(self.call("GET", "/api/state", Host="evil.example")[0], 403)
        self.assertEqual(self.call("POST", path, {"words": "x"}, Origin="http://evil.example")[0], 403)
        self.assertEqual(self.call("POST", path, {"words": "x"}, Content_Type="text/plain")[0], 403)
        self.assertEqual(self.call("POST", path, {"words": "x"})[0], 200)

    def test_a_plan_that_changed_after_it_was_opened_is_not_approved(self):
        card_id = self.plan_waiting()
        page, approve = f"/api/card/{card_id}", f"/api/card/{card_id}/approve-plan"
        read = self.call("GET", page)[1]["plan"]["ref"]
        (config.card_dir(card_id) / "plan.md").write_text("# Another plan\n")
        self.assertEqual(self.call("POST", approve, {"ref": read})[0], 409)
        self.assertEqual(self.asked, [])
        now = self.call("GET", page)[1]["plan"]["ref"]
        self.assertEqual(self.call("POST", approve, {"ref": now, "picks": {"a": "b: B"}})[0], 200)
        self.assertEqual(len(self.asked), 1)
        self.assertEqual(store.approval(card_id, "plan")["data"]["picks"], {"a": "b: B"})

    def test_a_refused_press_approves_nothing(self):
        card_id = self.plan_waiting()
        ref = self.call("GET", f"/api/card/{card_id}")[1]["plan"]["ref"]
        with mock.patch.object(publish, "by_person", side_effect=Refused("A session cannot")):
            self.assertEqual(self.call("POST", f"/api/card/{card_id}/approve-plan", {"ref": ref})[0], 409)
        self.assertEqual(store.get(card_id)["state"], "plan_ready")
        self.assertIsNone(store.approval(card_id, "plan"))

    def test_replies_ship_as_they_stand_on_the_page(self):
        card_id = self.plan_waiting()
        ship, path = f"/api/card/{card_id}/ship", config.card_dir(card_id) / "replies.json"
        drafted = [{"comment": 1, "text": "one"}, {"comment": 2, "text": "two"}]
        path.write_text(json.dumps(drafted))
        shipped = []
        with mock.patch.object(publish, "ship", lambda *a, **k: shipped.append(json.loads(path.read_text()))):
            self.assertEqual(self.call("POST", ship, {"drafted": drafted[:1], "replies": drafted})[0], 409)
            self.assertEqual(shipped, [])
            edited = [{"comment": 1, "text": ""}, {"comment": 2, "text": "two, better"}]
            self.assertEqual(self.call("POST", ship, {"drafted": drafted, "replies": edited})[0], 200)
        self.assertEqual(shipped, [[{"comment": 2, "text": "two, better"}]])

    def test_only_evidence_is_served_from_a_card_folder(self):
        card_id = self.plan_waiting()
        folder = config.card_dir(card_id)
        (folder / "evidence").mkdir(exist_ok=True)
        (folder / "evidence" / "log.txt").write_text("fine")
        (folder / "evidence" / "page.html").write_text("<script>")
        (folder / "evidence" / "out.txt").symlink_to(self.tmp / "config.toml")
        self.assertEqual(self.call("GET", f"/api/card/{card_id}/file/evidence/log.txt")[0], 200)
        for name in ("plan.md", "evidence/../plan.md", "evidence/%2e%2e/plan.md", "evidence/page.html",
                     "evidence/out.txt", "../../shipyard.db"):
            self.assertEqual(self.call("GET", f"/api/card/{card_id}/file/{name}")[0], 404, name)

    def test_looking_at_a_lock_does_not_stop_the_one_who_needs_it(self):
        path = config.DATA / "a.lock"
        path.parent.mkdir(parents=True, exist_ok=True)
        self.assertFalse(session.held(path))
        mine = session.take(path)
        self.assertTrue(session.held(path))
        threading.Timer(0.2, mine.close).start()
        kept = session.take(path, patience=2)
        self.assertIsNotNone(kept)
        kept.close()

    def test_an_old_design_note_shows_in_a_result_that_has_none(self):
        folder = config.card_dir(self.plan_waiting())
        (folder / "design.md").write_text("# Note\n\nWhy.\n")
        (folder / "result.md").write_text("# Done\n\n## Tests\nAll.\n")
        page = f"/api/card/{folder.name}"
        before = self.call("GET", page)[1]["result"]
        self.assertEqual(before["note"], "# Note\n\nWhy.\n")
        (folder / "result.md").write_text("# Done\n\n## How it works\nSo.\n")
        self.assertNotIn("note", self.call("GET", page)[1]["result"])

    def test_the_form_can_turn_a_teams_default_off(self):
        with open(config.CONFIG, "a") as f:
            f.write('[spaces.work.defaults]\nautonomy = "attended"\n')
        for sent, kept in (({"attended": False}, "autonomous"), ({"attended": True}, "attended"), ({}, "attended")):
            made = self.call("POST", "/api/file", {"words": "x", "space": "work", "repo": "app", **sent})[1]["id"]
            self.assertEqual(store.get(made)["options"]["autonomy"], kept)
