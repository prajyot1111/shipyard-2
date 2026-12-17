<!-- Folder holding related repos (<workspace>/CLAUDE.md): invariants shared by every repo in it. Not one repo's coding standards, and not machine-wide habits. -->
# Workspace rules for <folder name>

## Shared running environment (never touch what a person is using)
- Never exec into, write into, or test against the already-running shared <container, server or database>. It may serve a different branch than yours.
- Never run <the command that switches the shared environment> or edit <the pointer it uses>. Only <the person> does.
- To try a change, start your own: tests with `<test command>`, a preview with `<preview command>`, screenshots with `<screenshot command>`.
- Never drive the person's own logged-in browser.

## Worktrees
- Make worktrees with `<worktree command>`, not raw `git worktree add`: it seeds the ignored files the repo needs to run.
- Base new branches off `<base branch>`.
- Branch names look like `<type>/<ticket>/<description>`.

## Git
- Never set repo-local `git config user.name` or `user.email`: in a worktree it writes to the shared config and changes every worktree's author. Pass `git -c user.name=... -c user.email=...` to one command if needed.
- Never push to <protected branches>. Open a draft pull request instead.

## Shared data
- Never reset another real user's password or change their account or data. Use <the demo account, credentials in `<path to memory file>`>.
- Prefer <the isolated test database> for any write.

## Pointers
- Repo-specific standards: each repo's own `CLAUDE.md`. Machine-wide rules: `~/.claude/CLAUDE.md`.
