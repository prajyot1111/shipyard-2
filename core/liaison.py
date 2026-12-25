"""The liaison: one long-running session in the Shipyard folder that a person talks to. It runs
Shipyard commands when asked and keeps HANDOFF.md current. It can close a
card when asked, and cannot approve, ship or start a move.

The loop replaces it once a day, while nobody is using it and no job of it runs, so its context never fills up. The new
one starts from HANDOFF.md. One that Claude Code ended goes on in its own conversation. A liaison that has
handed over is archived: off Claude Code's list and the app, with its conversation kept. `core/standing.py` has how.
"""

from . import config, standing

NAME = "Shipyard liaison"
BEGIN = ("Use the shipyard:liaison skill. You are the Shipyard liaison from now on, taking over from the "
         "last one. Read docs/WORKING.md, RULES.md if it is there, and HANDOFF.md. Check the handoff against the cards, correct it, then say in two or three lines "
         "what is waiting.")
AGAIN = ("Claude Code stopped this session, or it lost the Claude app, and Shipyard started it again in its own conversation, so you are "
         "still the Shipyard liaison. Anything you had running in the background ended with it: see what it finished, and start it again if "
         "it is still wanted and safe to run twice. If you were in the middle of something, carry on. If not, say in one line that you are "
         "back, and end your turn.")


def _settings() -> dict:
    tool = config.ROOT / "shipyard"
    can = ("list", "show", "file", "set", "start", "resume", "retry", "tell", "sendback", "close", "note", "ops", "later", "watch", "doctor",
           "service status", "doorway status", "liaison status", "builder status", "builder ask", "builder requests")
    return {
        "permissions": {
            "allow": [f"Bash({at} {c}:*)" for c in can for at in (tool, "./shipyard")]
            + ["Read", "Edit(HANDOFF.md)", "Write(HANDOFF.md)", "Edit(RULES.md)", "Write(RULES.md)", "Bash(git log:*)", "Bash(git status:*)", "Bash(git diff:*)"],
            "deny": ["Bash(*shipyard approve*)", "Bash(*shipyard ship *)", "Bash(*shipyard _run*)", "Bash(*shipyard move *)",
                     "Bash(*shipyard.db*)", "Bash(*:8900*)", "Bash(*git push*)", "Bash(pkill*)", "Bash(killall*)"]},
        "env": {"SHIPYARD_ACTOR": "liaison"}}


class _Liaison(standing.Standing):
    def begin(self):
        return BEGIN

    def again(self, record):
        return AGAIN

    def settings(self):
        return _settings()


ONE = _Liaison("liaison", NAME, lambda: config.DATA / "liaison.json")
due = standing.due
keep, replace, start, off, status, tidy = ONE.keep, ONE.replace, ONE.start, ONE.off, ONE.status, ONE.tidy


def _archive(card):
    """Kept for callers that hold a card: archive its session."""
    if card.get("session"):
        ONE._archive(card["session"])
