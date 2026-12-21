"""Card sessions may look at Google Cloud, not change it, and may read pull requests with `gh`, not act on them.

Claude Code runs this before every shell command in a card session. A cloud command passes only
when it is a known read, so an unfamiliar one is refused. `--changes-approved` is added by
session.settings when the person approved a plan with a "Cloud changes:" line.

It reads shell commands. A program that calls Google's libraries itself is not seen here: the
card skill forbids that, and Claude Code's own auto mode checks it.
"""

import json
import re
import sys

CLOUD = re.compile(r"(?:^|[;&|(`\n\"']|\bxargs\s)\s*(?:\w+=\S+\s+)*(?:\S*/)?(gcloud|gsutil|bq|kubectl)\b([^;&|\n`)]*)")
READS = {
    "gcloud": re.compile(r"^(list|describe|get-iam-policy|get-value|read|info|version|--version|--help)$"),
    "gsutil": re.compile(r"^(ls|stat|du|version)$"),
    "bq": re.compile(r"^(ls|show|head|version)$"),
    "kubectl": re.compile(r"^(get|describe|logs|top|version)$"),
}
NEVER = re.compile(r"\b(secrets?|print-access-token|print-identity-token)\b")


GH = re.compile(r"(?<![\w.-])gh\s+([^;&|\n`)]*)")
ACTS = {"create", "edit", "ready", "merge", "review", "comment", "close", "reopen", "lock", "unlock", "update-branch", "revert"}
READS_PR = {"view", "list", "diff", "checks", "status", "checkout"}


def on_pull_requests(command: str) -> str | None:
    """`gh` acting on a pull request, wherever its flags stand: `gh pr -R owner/repo merge` and `gh -R owner/repo pr merge` both work."""
    for rest in GH.findall(command.replace("\\\n", " ")):
        words = [w.strip("\"'") for w in rest.split()]
        plain = [w for w in words if not w.startswith("-")]  # a flag's value, such as owner/repo, stays among them
        after = plain[plain.index("pr") + 1:][:2] if "pr" in plain[:2] else []
        acts = after and after[0] not in READS_PR and ACTS & set(after)
        if acts or "api" in plain[:2]:
            return ("gh was refused: card sessions only read pull requests with it. Handing over opens and updates yours, and the person "
                    "does the rest. Do not look for another way to do it.")
    return None


def refusal(command: str, changes_approved=False) -> str | None:
    if why := on_pull_requests(command):
        return why
    for tool, rest in CLOUD.findall(command):
        words = [w.strip("\"'") for w in rest.split()]
        if NEVER.search(rest):
            return f"{tool} was refused: card sessions do not read secrets or tokens."
        # gcloud's verb comes last, after its groups; the other tools' verb comes first
        plain = [w for w in words if not w.startswith("-") or w in ("--version", "--help")]
        verbs = plain if tool == "gcloud" else plain[:1]
        if any(READS[tool].match(w) for w in verbs) or changes_approved:
            continue
        return (f"{tool} was refused: card sessions only read Google Cloud. A change has to be in an approved "
                "plan, on a line starting \"Cloud changes:\". Do not look for another way to do it.")
    return None


if __name__ == "__main__":
    why = refusal(json.load(sys.stdin).get("tool_input", {}).get("command", ""),
                  "--changes-approved" in sys.argv)
    if why:
        print(why, file=sys.stderr)
        sys.exit(2)
