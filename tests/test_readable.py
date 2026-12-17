"""A plan or result never sends the person to a file they cannot open."""

import unittest

from core import checks, config, publish, store
from core.config import Refused
from tests import test_card


class ReadableTest(unittest.TestCase):
    started = test_card.CardTest.started

    def setUp(self):
        test_card.CardTest.setUp(self)

    def test_a_page_that_names_a_loose_file_is_refused(self):
        folder = config.card_dir(store.create("work", "a", "a", "app")["id"])
        (folder / "design.md").write_text("how")
        (folder / "evidence").mkdir()
        (folder / "evidence" / "log.txt").write_text("x")
        (folder / "evidence" / "page.html").write_text("x")

        def ok(text):
            (folder / "result.md").write_text(text)
            try:
                checks.readable(folder.name, "result")
                return True
            except Refused:
                return False
        for text in ("The steps are in `design.md`.", "See design.md.", "Open ./design.md", f"It is at {folder}/design.md",
                     "[log](evidence/gone.txt)", "![x](evidence/page.html)", "## After this ships\n\nChange it.\n"):
            self.assertFalse(ok(text), text)
        for text in ("I updated `docs/design.md` in the repo.", "The system-design.md page", "[log](evidence/log.txt)",
                     "Tests are in `settings.json`.", "## After this ships\n\n### Change it\n"):
            self.assertTrue(ok(text), text)

    def test_a_plan_is_checked_before_it_is_handed_over(self):
        card_id = self.started(autonomy="attended")
        folder = config.card_dir(card_id)
        (folder / "story.md").write_text("x")
        (folder / "plan.md").write_text("# Plan\n\nThe text is in `story.md`.\n")
        with self.assertRaises(Refused):
            publish.submit_plan(card_id)
        self.assertEqual(store.get(card_id)["state"], "planning")
        (folder / "plan.md").write_text("# Plan\n\nThe text is here.\n")
        self.assertEqual(publish.submit_plan(card_id)["state"], "plan_ready")
