"""Who may approve: the person at this computer, or signed in to their own tailnet. Never a Claude session."""

import os
import unittest
from unittest import mock

from core import publish, store
from core.config import Refused
from tests import test_card, test_dashboard

AWAY = "https://mac.example.ts.net:8443"
THROUGH = {"Host": "mac.example.ts.net:8443", "X_Forwarded_For": "100.1.1.1", "Origin": AWAY,
           "Tailscale_User_Login": "me@example.com"}
MARKS = ("CLAUDECODE", "SHIPYARD_CARD", "SHIPYARD_ACTOR")


class AwayTest(unittest.TestCase):
    started = test_card.CardTest.started
    call = test_dashboard.DashboardTest.call
    plan_waiting = test_dashboard.DashboardTest.plan_waiting

    def setUp(self):
        real = publish.by_person  # the shared setup replaces it; here the real one is under test
        test_dashboard.DashboardTest.setUp(self)
        clean = {k: v for k, v in os.environ.items() if k not in MARKS}
        for patch in (mock.patch.object(publish, "by_person", real), mock.patch.dict(os.environ, clean, clear=True)):
            patch.start()
            self.addCleanup(patch.stop)
        with open(self.tmp / "config.toml", "a") as out:
            out.write(f'[remote]\naddress = "{AWAY}"\nlogin = "me@example.com"\n')

    def away(self, path, body=None, **changed):
        return self.call("POST" if body is not None else "GET", path, body, **{**THROUGH, **changed})

    def test_only_his_own_tailscale_login_gets_in_and_approves(self):
        card_id = self.plan_waiting()
        approve, body = f"/api/card/{card_id}/approve-plan", {"ref": store.plan_hash(card_id)}
        for changed in ({"Tailscale_User_Login": "other@example.com"}, {"Tailscale_User_Login": ""},
                        {"Host": "127.0.0.1:8900"}, {"Origin": "https://mac.example.ts.net"},
                        {"Tailscale_Funnel_Request": "?1"}):
            self.assertEqual(self.away("/api/state", **changed)[0], 403, changed)
            self.assertEqual(self.away(approve, body, **changed)[0], 403, changed)
        self.assertEqual(self.away(approve, body)[0], 200)
        self.assertIn("Tailscale", store.approval(card_id, "plan")["data"]["by"])

    def test_the_liaison_may_close_and_nothing_more(self):
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1", "SHIPYARD_ACTOR": "liaison"}):
            publish.by_person("close a card", liaison=True)
            for what in ("approve a plan", "approve a result", "ship", "start a move"):
                with self.assertRaises(Refused):
                    publish.by_person(what)
            with mock.patch.dict(os.environ, {"SHIPYARD_CARD": "s-1"}), self.assertRaises(Refused):
                publish.by_person("close a card", liaison=True)
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1"}), self.assertRaises(Refused):
            publish.by_person("close a card", liaison=True)

    def test_a_session_cannot_approve_from_the_command_line(self):
        card_id = self.plan_waiting()
        for mark in MARKS:
            with mock.patch.dict(os.environ, {mark: "1"}), self.assertRaisesRegex(Refused, "session cannot"):
                publish.approve_plan(card_id)
        self.assertIsNone(store.approval(card_id, "plan"))
        publish.approve_plan(card_id)
        self.assertEqual(store.get(card_id)["state"], "building")


if __name__ == "__main__":
    unittest.main()
