"""Tells a session in the middle of a turn that its card was changed. A hook of the session's settings runs this after each tool
it uses, but only while there is something to tell. A helper agent of the session is not told: it would keep it to itself."""

import json
import os
import sys

if __name__ == "__main__":
    path, used = sys.argv[1], json.load(sys.stdin)
    if not used.get("agent_id"):
        mine = f"{path}.{os.getpid()}"
        try:
            os.rename(path, mine)  # tools can end at the same moment: only one of them tells it
        except FileNotFoundError:
            sys.exit(0)
        with open(mine) as f:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": f.read()}}))
        os.remove(mine)
