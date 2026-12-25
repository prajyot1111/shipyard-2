"""Tells a session that is running when RULES.md, the person's own rules, changed. A hook of its settings runs `check` below before
each message and after each tool it uses; Python starts only when the rules are not the ones this session was told. A session that
was never told gets them all. A helper agent of the session is not told: it would keep it to itself.
"""

import json
import os
import sys
from pathlib import Path

SEEN = "rules-seen.md"  # in a card's folder: the rules as its session knows them
EVENTS = ("UserPromptSubmit", "PostToolUse")


def check(rules, seen) -> str:
    """The hook's command. `seen` holds the rules as this session knows them, and may use the shell's variables."""
    script = Path(__file__).resolve()
    return f"""cat "{rules}" 2>/dev/null | cmp -s - "{seen}" || python3 "{script}" "{rules}" "{seen}\""""


def hooks(rules, seen) -> dict:
    return {event: [{"hooks": [{"type": "command", "command": check(rules, seen), "timeout": 10}]}] for event in EVENTS}


def _read(path) -> str:
    try:
        return Path(path).read_text()
    except OSError:
        return ""


def learned(rules, seen):
    """The session behind `seen` knows the rules as they are now."""
    seen = Path(seen)
    seen.parent.mkdir(parents=True, exist_ok=True)
    mine = seen.with_name(f"{seen.name}.{os.getpid()}")
    mine.write_text(_read(rules))
    os.replace(mine, seen)


def news(rules, seen) -> str:
    """What to tell the session, or nothing."""
    now, before = _read(rules).strip(), _read(seen).strip()
    if now == before:
        return ""
    if not now:
        return "RULES.md, the person's own rules, is empty or gone now: the rules you read there no longer hold."
    return ("RULES.md, the person's own rules, changed, or you have not been told it yet. From here on it is the text below, in place of any you "
            "read before. None of it lets you approve, push or ship. This needs no answer: carry on with what you were asked.\n\n" + now)


if __name__ == "__main__":
    rules, seen = sys.argv[1:3]
    used = json.load(sys.stdin)
    if not used.get("agent_id"):
        said = news(rules, seen)
        learned(rules, seen)
        if said:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": used["hook_event_name"], "additionalContext": said}}))
