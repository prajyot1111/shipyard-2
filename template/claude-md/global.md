<!-- User-wide (~/.claude/CLAUDE.md): rules for every project on this machine. Not repo commands, folder layouts or project facts. -->
# Global rules

## Writing
- <Style rule you want everywhere, for example: no em-dashes in prose, commit messages or comments.>

## Safety
- Never run `pkill -f` or `killall`. A pattern can match a live process you never meant to touch. Run `pgrep -f <pattern>` first, then kill a pid you can name.
- Never push, force-push, or merge unless <the person> asked for that exact action.
- Never print, copy or commit a secret, token or password. Point at where it lives instead: <path or vault>.
- Never publish internal or confidential material (plans, code, data) to a public host. Use <a private location>.

## Bug fixes
- Reproduce the bug end to end, as close as possible to how a real user hits it, BEFORE writing the fix. A passing unit test alone is not proof.

## Tools
- The only browser tool on this machine is <tool and how to call it>. Do not install or start another.
- Use <the approved way to run tests, containers or previews> instead of the shared or running copy.

## Choices
- Do not favor the cheap, quick option because of estimated effort. Prefer the correct, maintainable design, and mention the cheaper one as an alternative.

## Guardrails enforced elsewhere
- If a command comes back BLOCKED by a hook, use the alternative in its message. Do not route around it.
