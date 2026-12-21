# Changelog

One line for each change to Shipyard, newest first. Git has the detail.

- 2026-12-21: The liaison does any long job that only reads, such as a review or finding out why something happened, in a background subagent, one for each job, so it can always answer you.
- 2026-12-21: Repos on GitHub work: `host = "github"`, with a token that `./shipyard permissions` asks for. Where a repo has no draft pull requests, `drafts = false` opens the pull request only when you approve the result.
- 2026-12-21: With several types of card on the board, a personal or research card wears its type as a badge.
- 2026-12-21: Edit, on every card, shows what can change at its stage. Before it starts: every field, its space too, and it says what did not fit there. While its session plans or builds: most of them, such as the request, repos, a base, the story, the kind and the model. The session hears at its next step what changed, old and new, and no plan or result made for the card as it was is taken. From the result on: its title, as a label. A base or model that does not exist is refused, also in `shipyard set`.
- 2026-12-21: A pull request that was opened for one base is aimed at the new one when the card's base changes, and commits of the old base can no longer go along.
- 2026-12-21: When one button moves several repos and one of them conflicts, the card's session is told by itself, with the files, and sends all of them once it is resolved. The Dashboard says so too, where it only said "Done".
- 2026-12-20: A card in several repos shows Merge to dev (and any other move) only for the repos it changed, plus one button for all of them that sends nothing unless none conflicts.
- 2026-12-20: A finished card's sessions come off Claude Code's list once its worktree is gone, so the app stops showing them as offline. Their conversations are kept.
- 2026-12-20: One builder at a time. A builder claims before changing Shipyard and checks before going live, a second one is refused, and the liaison passes requests to the builder at work instead of starting another.
- 2026-12-20: A liaison that has handed over is archived, so the Claude app lists only the one at work. Its conversation is kept.
- 2026-12-18: Reviews shows that it is reading your code host, says so when it cannot, and no longer asks again while the first answer is on its way.
- 2026-12-18: A card's panel opens the moment you click, with what the board knows, and fills in as the rest arrives. It no longer waits for the whole board to be read again.
- 2026-12-18: A new New card form: your words first, repos as chips you pick as many of as you need, each with its own base branch, and a line that says what will happen.
- 2026-12-17: Scrollbars match the theme.
- 2026-12-17: `shipyard update` brings the newest version, tested first, with your settings and cards left alone. `shipyard doctor` says how far this copy is behind, and which shared files were changed on it.
- 2026-12-17: Your Claude can send a fix for Shipyard itself to everyone, as a pull request on the public repo, after your yes (`CONTRIBUTING.md`). `tools/outgoing.py` reads what would go out first, and can guard every push.
- 2026-12-17: The board on Reviews no longer touches the search bar.
- 2026-12-17: Reviews shows a pull request as Assigned only once its card has started. A card still in the Inbox is named beside it as not started.
- 2026-12-17: A review card's comments can be posted on the pull request from its result page: you post, edit or drop each one and give the verdict. Nothing goes out before you press, and nothing twice.
- 2026-12-17: One card can change several repos. Each gets its own worktree, tests and pull request, linked to each other, and one approval sends them all. `together` in a repo's settings says which ones New card offers first.
- 2026-12-17: The liaison files, starts, sends back and messages cards when the main chat quotes the person's words. Closing still needs their own message.
- 2026-12-17: The result page folds its long parts (How it works, Tests, later steps), has text to copy, and shows a card's old design note in place.
- 2026-12-17: Setup starts with Claude checking that it can reach the computer and connecting it, with one line to paste when it cannot (`start.sh`), and `shipyard permissions` asks for everything only the person can give, in one go. Claude does the rest.
- 2026-12-17: The Dashboard says what approving will do, from each repo's settings, and New card offers only what fits the repo. `shipyard flow` prints it all. Approving can leave a pull request a draft (`after_approval`).
- 2026-12-17: Runs on Linux as well as a Mac. Setup asks how each repo's team works, with branch and pull request names as settings, and offers channels.
- 2026-12-17: The liaison can close cards again from Shipyard's own folder.
- 2026-12-17: Ready to share: a README, a setup guide for agents, a builder skill, one page on who does what, and `RULES.md` for your own rules. Names and team branches are settings.
- 2026-12-17: Sessions write everything for the person into the plan or the result, and a page that names a file nobody can open is refused.
- 2026-12-17: Steps for after a card ships are listed on the card and ticked there. When it is done, `shipyard list` and the card ask once whether to follow up.
- 2026-12-17: Menus on the Dashboard open whole and on screen. A card's More menu was cut off by its panel.
- 2026-12-17: An encrypted copy of the cards, settings and code goes to a store off this computer every hour (`shipyard backup`).
- 2026-12-17: A card starts once even when the loop and a person start it together.
- 2026-12-17: The "cannot be checked" alarm ends with the next good check, and never hides what else waits on you.
- 2026-12-16: Done shows the last 3 days (`done_days`); older cards are in the Archive, which the board's search also counts.
- 2026-12-16: The Ops log: `shipyard ops` records a small run the liaison did, straight to Done and off the board.
- 2026-12-16: Cards have a type (work, personal, research) worked out from what they already say, with a filter on the board in place of the space switch. Personal cards without a repo work as to-dos.
