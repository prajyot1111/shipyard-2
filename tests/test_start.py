"""A new person's first minutes: the one line that connects a computer, and the one command for their permissions.

`claude` is a stand-in that writes down what it was asked. Both are run in a pretend terminal, as a person would.
"""

import json
import os
import pty
import select
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from core import config, permissions
from tests import test_card

CLAUDE = """#!/bin/sh
echo "$PWD|$*" >> "$HOME/asked"
case "$1 $2" in
  "--version ") echo "2.1.400 (Claude Code)" ;;
  "auth status") [ -e "$HOME/signed-in" ] && echo '{"loggedIn": true}' || echo '{"loggedIn": false}' ;;
  "auth login") touch "$HOME/signed-in" ;;
esac
"""


def terminal(command, env, answers=(), seconds=30) -> tuple:
    """Run it as a person does: at a terminal, typing each answer once its question shows. Answers are (question, reply)."""
    ours, theirs = pty.openpty()
    run = subprocess.Popen(command, stdin=theirs, stdout=theirs, stderr=theirs, env=env, start_new_session=True)
    os.close(theirs)
    said, end, left, seen = b"", time.monotonic() + seconds, list(answers), 0
    while time.monotonic() < end:
        if select.select([ours], [], [], 0.2)[0]:
            try:
                got = os.read(ours, 65536)
            except OSError:
                break
            if not got:
                break
            said += got
            if left and (at := said.find(left[0][0].encode(), seen)) >= 0:
                seen = at + len(left[0][0])
                time.sleep(0.1)  # a hidden question drops what was typed before it
                os.write(ours, left.pop(0)[1].encode() + b"\n")
        elif run.poll() is not None:
            break
    run.kill() if run.poll() is None else None
    os.close(ours)
    return run.wait(), said.decode(errors="replace")


class StartTest(unittest.TestCase):
    def setUp(self):
        test_card.CardTest.setUp(self)
        self.home = Path(tempfile.mkdtemp(dir=self.tmp))
        tool = self.home / ".local" / "bin" / "claude"
        tool.parent.mkdir(parents=True)
        tool.write_text(CLAUDE)
        tool.chmod(0o755)
        self.env = {"HOME": str(self.home), "PATH": f"{tool.parent}:{os.environ['PATH']}", "TERM": "dumb",
                    "SHIPYARD_FROM": str(self.repo), "GIT_CONFIG_GLOBAL": "/dev/null"}

    def calls(self):
        return (self.home / "asked").read_text().splitlines()

    def test_one_line_connects_a_computer(self):
        start = ["bash", str(config.ROOT / "start.sh")]
        code, said = terminal(start, self.env)
        folder = self.home / "shipyard-2"
        self.assertEqual(code, 0, said)
        self.assertTrue((folder / ".git").exists())
        self.assertIn("My computer is connected", said)
        self.assertTrue(any(line.endswith("|auth login") for line in self.calls()))
        self.assertEqual(self.calls()[-1].split("|")[1], "remote-control --name Shipyard setup")
        self.assertEqual(Path(self.calls()[-1].split("|")[0]).resolve(), folder.resolve())
        before = len(self.calls())
        code, said = terminal(start, self.env)  # again, after a restart say
        self.assertIn("already", said)
        self.assertFalse(any(line.endswith("|auth login") for line in self.calls()[before:]))

    def test_it_says_how_when_there_is_no_terminal(self):
        done = subprocess.run(["bash", str(config.ROOT / "start.sh")], stdin=subprocess.DEVNULL, capture_output=True, text=True, env=self.env)
        self.assertEqual(done.returncode, 1)
        self.assertIn("Run it as: bash <(curl", done.stdout)

    def test_permissions_are_asked_for_together_and_only_of_the_person(self):
        (self.home / "signed-in").touch()
        config.CONFIG.write_text(config.CONFIG.read_text().replace('host = "file"', 'host = "bitbucket"'))
        env = {**self.env, "SHIPYARD_DATA": str(config.DATA), "SHIPYARD_CONFIG": str(config.CONFIG)}
        command = [sys.executable, str(config.ROOT / "shipyard"), "permissions"]
        listed = subprocess.run([*command, "--list"], env={**env, "CLAUDECODE": "1"}, capture_output=True, text=True)
        self.assertEqual((listed.returncode, f"trust {self.repo}" in listed.stdout, "a Bitbucket token" in listed.stdout), (1, True, True))
        code, said = terminal(command, {**env, "CLAUDECODE": "1"})
        self.assertIn("A session cannot give permissions", said)
        code, said = terminal(command, env, [("Press Enter", ""), ("email: ", "sam@example.com"), ("not shown): ", "hunter2")])
        self.assertEqual(code, 0, said)
        opened = [Path(line[:-1]).resolve() for line in self.calls() if line.endswith("|")]
        self.assertEqual(opened, [self.repo.resolve()])
        added = next(line for line in self.calls() if "mcp add" in line)
        self.assertIn("--scope user bitbucket -e ATLASSIAN_USER_EMAIL=sam@example.com -e ATLASSIAN_API_TOKEN=hunter2 -- npx", added)
        self.assertNotIn("hunter2", said)

    def test_a_login_set_up_another_way_is_left_alone(self):
        (self.home / ".claude.json").write_text(json.dumps({"mcpServers": {"bitbucket": {"url": "https://example.com"}}}))
        with mock.patch.object(Path, "home", return_value=self.home), mock.patch.object(permissions.subprocess, "run") as ran, \
                mock.patch("builtins.print"):
            permissions._token("bitbucket")
        ran.assert_not_called()

    def test_a_token_bitbucket_does_not_take_is_asked_for_again(self):
        config.CONFIG.write_text(config.CONFIG.read_text().replace('host = "file"', 'host = "bitbucket"'))
        keys = dict.fromkeys(permissions.TOKENS["bitbucket"]["keys"], "x")
        (self.home / ".claude.json").write_text(json.dumps({"mcpServers": {"bitbucket": {
            "args": ["-y", permissions.TOKENS["bitbucket"]["server"]], "env": keys}}}))
        for says, asked in (("Bitbucket said 401 to GET /x: no", True), ("Bitbucket could not be reached for GET /x: no", False)):
            place = mock.Mock(**{"find.side_effect": config.Refused(says)})
            with mock.patch.object(Path, "home", return_value=self.home), mock.patch.object(permissions.work, "host", return_value=place), \
                    mock.patch.object(permissions.shutil, "which", return_value="claude"), \
                    mock.patch.object(permissions.subprocess, "run", return_value=mock.Mock(stdout="", returncode=1)):
                self.assertEqual(any("token that works" in words for _, _, words in permissions.missing()), asked)
                self.assertTrue(permissions._ours("bitbucket"))
