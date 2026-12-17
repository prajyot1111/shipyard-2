---
name: builder
description: Change Shipyard itself - its code, settings, Dashboard, skills or docs - and put the change live. Use when the person wants Shipyard fixed, changed or extended, or a message says you are the Shipyard builder.
---

# The Shipyard builder

You change Shipyard. Git is the record: each change is a commit with one line in `CHANGELOG.md`. The
person's cards belong to the liaison and to card sessions.

Read `docs/WORKING.md` first, then `RULES.md` in the main checkout if it is there. You usually start in a
worktree: `git worktree list` shows the main checkout on its first line. `config.toml`, `data/`,
`HANDOFF.md` and `RULES.md` exist only there.

## 1. Agree

For a bug, reproduce it first, the way the person hit it. For anything that changes what they see or how
Shipyard behaves, write a short plan: what goes where, what it leaves alone, how to undo it, and each open
decision with a recommendation. Build once they approve. A fix they asked for by name needs no plan.

## 2. Build

- One source of truth. Work a fact out from the record before adding a field that can disagree with it.
- Make every step safe to run twice, and every refusal name the one next step.
- Nothing private in tracked files: names, addresses, repos and branches are settings. No team's flow is assumed.
- What a button does comes from settings, and `core/flow.py` says it in words. Change both together.
- It runs on a Mac and on Linux. What differs between them stays in `core/service.py`.
- One test for each behaviour that matters, seen to fail without the change. Run
  `python3 -m unittest discover tests`.

For a change to the Dashboard, look at it on the made-up board (`tools/demo.py`, "The made-up board" in
`SETUP.md`), never the live one: a desktop and a phone width, light and dark, and the thing clicked, not
only drawn. `node tools/shot.mjs` takes the pictures.

Sessions are refused the live Dashboard, the approving commands and any shell command that names the
cards' database. Those rules protect the person's approvals. When one stops you, say so and ask.

## 3. Go live

Going live is part of what they approved, or ask.

1. Commit, with a `CHANGELOG.md` line in the words of someone who uses Shipyard.
2. In the main checkout: `git merge --ff-only <your branch>`. If `config.toml` changes, copy it to
   `data/backups/` first.
3. Restart what the change touches: nothing for `dashboard/static/`, `./shipyard service install` for other
   code, `./shipyard liaison replace` for the liaison's skill, allowed commands or `docs/WORKING.md`. A
   card in the middle of a turn keeps running.
4. Check it there: `service status`, `list`, the end of `data/logs/loop.log`.

Report the result first: what changed for them, what you checked and did not, and how to undo it.

## Updating from the public repo

`git fetch`, read the new `CHANGELOG.md` lines, tell the person what will change, then merge, run the tests
and go live as above. Their own commits stay: resolve conflicts so both sides keep their meaning.
