"""Notes and questions on one part of a plan or result: where they go, and what they must not do."""

import unittest

from core import parts, publish, store
from core.config import Refused
from tests import test_dashboard


class PartsTest(unittest.TestCase):
    started = test_dashboard.DashboardTest.started
    setUp = test_dashboard.DashboardTest.setUp
    call = test_dashboard.DashboardTest.call
    plan_waiting = test_dashboard.DashboardTest.plan_waiting

    def on(self, card_id, action, words, **more):
        ref = self.call("GET", f"/api/card/{card_id}")[1]["plan"]["ref"]
        return self.call("POST", f"/api/card/{card_id}/{action}", {
            "what": "plan", "ref": ref, "section": "How", "near": "The agent builds", "quote": "", "words": words, **more})

    def messages(self, card_id):
        return [e["text"] for e in store.events(card_id, "message")]

    def test_notes_wait_and_go_when_the_plan_is_sent_back(self):
        card_id = self.plan_waiting()
        before = len(self.messages(card_id))
        self.assertEqual(self.on(card_id, "part-note", "Make it five", quote="every 60 seconds")[0], 200)
        self.assertEqual(self.on(card_id, "part-note", "Never mind")[0], 200)
        gone = parts.notes(card_id, "plan")[1]["n"]
        self.assertEqual(self.call("POST", f"/api/card/{card_id}/part-drop", {"what": "plan", "n": gone})[0], 200)
        self.assertEqual(len(self.messages(card_id)), before)
        self.assertEqual(self.call("POST", f"/api/card/{card_id}/send-back", {"words": ""})[0], 200)
        said = self.messages(card_id)[-1]
        self.assertIn('1. In "How", at "The agent builds", on the words "every 60 seconds":\nMake it five', said)
        self.assertNotIn("Never mind", said)
        self.assertEqual(parts.notes(card_id, "plan"), [])
        self.assertEqual(store.get(card_id)["state"], "planning")

    def test_notes_go_with_an_approved_plan(self):
        card_id = self.plan_waiting()
        self.on(card_id, "part-note", "Name it well")
        publish.approve_plan(card_id)
        self.assertIn("Name it well", self.messages(card_id)[-1])

    def test_a_question_is_answered_beside_its_part_and_moves_nothing(self):
        card_id = self.plan_waiting()
        self.assertEqual(self.on(card_id, "part-ask", "Why 60?")[0], 200)
        asked = parts.questions(card_id, "plan")[0]
        self.assertIn(f"answer {card_id} {asked['n']} ", self.messages(card_id)[-1])
        self.assertEqual(store.get(card_id)["state"], "plan_ready")
        parts.answer(card_id, asked["n"], "It matches the poll.", "session")
        page = self.call("GET", f"/api/card/{card_id}")[1]
        self.assertEqual(page["parts"]["plan"]["questions"][0]["answer"]["text"], "It matches the poll.")
        # The side pane writes `to` as words, and went blank when an answer's number came through as one.
        self.assertTrue(all(e["to"] is None or isinstance(e["to"], str) for e in page["events"]))
        with self.assertRaises(Refused):
            parts.answer(card_id, asked["n"] + 100, "x", "session")

    def test_nothing_is_pinned_to_a_page_that_changed(self):
        card_id = self.plan_waiting()
        self.assertEqual(self.on(card_id, "part-note", "x", ref="old")[0], 409)
        self.assertEqual(self.call("POST", f"/api/card/{card_id}/part-note", {"what": "../x", "ref": "", "words": "x"})[0], 409)

    def test_a_result_with_notes_is_not_approved(self):
        card_id = self.plan_waiting()
        with store.db() as con:
            con.execute("UPDATE cards SET state='result_ready' WHERE id=?", (card_id,))
        parts.note(card_id, "result", {"near": "x"}, "Fix this", "r", "person")
        with self.assertRaisesRegex(Refused, "notes on this result"):
            publish.approve_result(card_id)


if __name__ == "__main__":
    unittest.main()
