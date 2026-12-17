"""Any computer and any team's flow: services on Linux, names for branches and pull requests, and what the doorway forbids."""

import subprocess
import unittest
from pathlib import Path
from unittest import mock

from core import config, doorway, publish, service, store, work
from core.config import Refused
from tests import test_card


class AnywhereTest(unittest.TestCase):
    started, commit = test_card.CardTest.started, test_card.CardTest.commit

    def setUp(self):
        test_card.CardTest.setUp(self)

    def add(self, text):
        with open(config.CONFIG, "a") as f:
            f.write(text)

    def test_a_service_on_linux(self):
        asked, on = [], []

        def systemctl(*args):
            asked.append(args)
            on[:] = [1] if args[0] == "enable" else [] if args[0] == "disable" else on
            return subprocess.CompletedProcess(args, 0, "active\n" if on else "inactive\n", "")
        spec = {"Label": "dev.shipyard2.loop", "ProgramArguments": ["/usr/bin/python3", "/a b/shipyard", "50%$x"],
                "WorkingDirectory": "/a b", "EnvironmentVariables": {"PATH": "/x:/y"}, "ThrottleInterval": 10,
                "AbandonProcessGroup": True, "StandardOutPath": "/a b/log"}
        with (mock.patch.object(service, "MAC", False), mock.patch.object(service, "AGENTS", self.tmp / "units"),
              mock.patch.object(service, "_systemctl", systemctl)):
            self.assertIsNone(service.state(spec["Label"]))
            self.assertEqual(service.load(spec["Label"], spec), "on")
            text = (self.tmp / "units" / "dev.shipyard2.loop.service").read_text()
            self.assertIn('ExecStart="/usr/bin/python3" "/a b/shipyard" "50%%$$x"\n', text)
            self.assertIn('WorkingDirectory=/a b\nEnvironment="PATH=/x:/y"\nRestart=always\nRestartSec=10\nKillMode=process\n', text)
            self.assertEqual(service.state(spec["Label"]), "running")
            self.assertEqual(service.load(spec["Label"], spec, restart=False), "already on")
            self.assertEqual(service.unload(spec["Label"]), "off")
            self.assertIsNone(service.state(spec["Label"]))

    def test_branches_and_pull_requests_get_the_teams_names(self):
        card, repo = {"id": "s-7", "story": "sc-12", "options": {"kind": "bug"}}, {}
        self.assertEqual(work.named(card, repo, "branch_name", "fix-it"), "bug/sc-12/fix-it")
        self.assertEqual(work.named(card, repo, "pull_title", "Fix it"), "bug: Fix it [sc-12]")
        card["story"] = None
        self.assertEqual(work.named(card, repo, "branch_name", "fix-it"), "bug/s-7/fix-it")
        self.assertEqual(work.named(card, repo, "pull_title", "Fix it"), "bug: Fix it")
        with self.assertRaises(Refused):
            work.named(card, {"branch_name": "{who}/{title}"}, "branch_name", "x")
        with self.assertRaises(Refused):
            work.named(card, {"branch_name": "a..b {title}"}, "branch_name", "x")
        text = config.CONFIG.read_text().replace('test = "true"\n', 'test = "true"\nbranch_name = "sam/{title}"\npull_title = "{title} ({id})"\n')
        config.CONFIG.write_text(text)
        card_id = self.started()
        self.assertEqual(store.get(card_id)["branch"], "sam/fix-the-thing")
        self.commit(card_id)
        publish._push(store.get(card_id))
        (config.card_dir(card_id) / "result.md").write_text("# Done\n\nIt works.\n")
        with mock.patch("integrations.filehost.Host.open_draft", return_value={"number": 1, "url": "u"}) as made:
            publish._draft(store.get(card_id))
        self.assertEqual(made.call_args.args[0], f"Fix the thing ({card_id})")

    def test_only_shipyards_own_folder_leaves_close_to_the_command(self):
        rule = "Bash(*shipyard close*)"
        self.assertIn(rule, doorway.deny(Path(self.tmp)))
        own = doorway.deny(config.ROOT)
        self.assertNotIn(rule, own)
        self.assertEqual(set(doorway.deny()) - set(own), {rule})
