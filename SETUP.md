# Setting up Shipyard

For the Claude that sets it up: the person's main chat (Claude Duet, say), and the session on their computer that
does the work. Follow the steps in order and read each check's output; a failing one stops you there.

**You do the steps. The person gives permissions.** Do every step yourself, the liaison and the builder included.
Ask them only for what is marked **ASK**: each is a sign-in, a yes, or a choice about how they work. Gather
questions that can go together, and say why you need each one. When Claude Code asks them to allow a command,
tell them first what it is for.

Shipyard files cards (a request in the asker's words), runs one Claude Code session per card in its own git
worktree, and waits for a person to approve the plan and the result. It all runs on their computer.

## 1. Connect their computer

Everything happens on the computer that has their repos and stays on: a Mac, Linux with systemd, or Windows with WSL 2
(`systemd=true` under `[boot]` in `/etc/wsl.conf`). You need that connection for any work on their computer, so check it
yourself before anything else, and set it up if it is missing.

**First ASK**, before anything is installed: are your repos on Bitbucket Cloud or GitHub, and do you pay for Claude (Pro, Max, Team or
Enterprise)? With repos on neither, say it will not work yet, and stop. On Team and Enterprise an owner must have
allowed Remote Control.

**Then check the connection.** Look at which computers and folders you can reach, and which sessions run there. If you can run a command
on it, or start or message a session there, it is connected: clone Shipyard to `~/shipyard-2` if it is missing, work from that
folder, and go to step 2. Where these steps say "Shipyard setup", read the session you work through.

**If it is not connected, set it up.** If you have your own way to connect a computer, start it yourself, and **ASK** only for the permissions it
needs. If you have none, or Claude Code is not on that computer yet, **ASK** them to run one line. It signs them in and
turns on access to their own computer, so only they can. Give them the line and these words:

> On the computer with your repos, open a terminal and paste this. It checks for Claude Code and offers to install it,
> signs you in, downloads Shipyard, and lets me work in that one folder. Say yes when it asks whether you trust the
> folder and whether to turn on Remote Control. Leave the window open, and tell me when it says it is connected.

```
bash <(curl -fsSL https://raw.githubusercontent.com/prajyot1111/shipyard-2/main/start.sh)
```

When they say it is connected, message the session called "Shipyard setup", or start one in that folder on
their computer: "Read README.md, then carry on with SETUP.md from step 2. I talk to the person, so send me every ASK."
If your chat can do neither, say so plainly: they can open "Shipyard setup" in the Claude app and talk to it there.

**If it goes quiet**, it is probably waiting for the person to allow a command. Ask them to open "Shipyard setup" in the
Claude app, or at claude.ai/code, and answer there. The window from this step stays open until step 10: closing it ends
that session. If it closes early, the same line opens it again.

Done when a session on their computer answers, from the `shipyard-2` folder.

## 2. Check what is there

Run these, and fix what is missing before going on:

`uname; git --version; claude --version; claude auth status; node --version; python3 --version`

- Claude Code 2.1.348 or later (`claude update`), and `"loggedIn": true`.
- Node 20 and Python 3.11, or later. Apple's own `python3` is too old. Install with what the computer already uses
  (`brew install node python`, `apt`, `dnf`) when that gives new enough versions. **ASK** before you install. Otherwise put
  them in the person's own folder, which needs no password:
  - Python: install uv (`curl -LsSf https://astral.sh/uv/install.sh | sh`), then `~/.local/bin/uv python install --default 3.12`.
  - Node: unpack the current LTS for this computer from https://nodejs.org/dist/ in `~/.local/share/`, after checking it
    against its `SHASUMS256.txt`, and link its `node`, `npm` and `npx` into `~/.local/bin`.
- Run the line above again after installing. `python3` must now be the new one: the services look in `~/.local/bin` first.

Then, in this folder:

```
npm install
npx playwright install chromium     # on Linux it may also need: npx playwright install-deps chromium (asks for a password)
```

## 3. Learn how they work

**ASK**, all at once:

1. Do you already use the first Shipyard? (You can see: `ls ~/shipyard/state/board.db`.) If so, this one is set up beside
   it, and step 8 brings cards over. Both can run until they say otherwise.
2. Which repos should it work on, and where is each one? Look for clones yourself first and offer the list with its paths. See
   "Their repos" below.
3. What should sessions call you?
4. Do you want any of these now? A backup, the Dashboard on your phone (Tailscale), Shortcut stories. Each can wait.
5. Do you want separate channels for work, personal things and Shipyard itself?
6. "Two Claude sessions can stay on your computer for you: the liaison runs Shipyard when you ask, and the builder changes
   Shipyard itself. Shipyard keeps the liaison up all the time, connected to the Claude app even after the computer sleeps or
   Claude Code ends it. Should it keep a builder ready the same way, or should one start only when you want Shipyard changed?"
   Recommend keeping one ready: a request for it is never lost, even one sent while it is down, and it costs a short turn each
   time it comes back, about twice a day. Starting one only when needed costs nothing while idle, but someone has to start it.

**Their repos.** Settle these for every repo, and read the list back before you write it. Fill in what you can find, and
**ASK** only for the rest:

- **Where it is on this computer**: the full path. Not here yet: ask for its address and where to put it, then clone it.
  Moved or more than one clone: ask which one they work in. The path must open, and its `origin` must be on Bitbucket or GitHub (`host`).
- **What to call it**: a short name for cards and buttons, such as `api`.
- **Its usual branch, and how its full tests run.** Try the test command once and say how long it takes.
- **Anything it needs to run**: files git ignores, such as `.env`, or a script of theirs that makes a working copy
  (`worktree`). A card works in a fresh copy, which has only what git has.
- **Which repos change together**, such as a backend and its web app. One card can change several at once, and `together`
  makes New card offer those first. Repos that change together belong in the same space.
- **Whose it is**: repos for another client or team, with another Claude login, go in a space of their own.

Then each repo's flow. Look before you ask: the default branch, the newest remote branches
(`git for-each-ref --sort=-committerdate --count=30 refs/remotes`), the last merges, `CONTRIBUTING` and the CI files.
Tell the person what you think the flow is, in a few lines, and **ASK** what is different. These are the settings:

| What to find out | Setting, under the repo unless it says otherwise |
|---|---|
| Which branch do pull requests go to? Sometimes another one? | `base`, and all of them in `bases` |
| How are branches named? | `branch_name`, such as `"{kind}/{story}/{title}"` or `"sam/{title}"` |
| How are pull requests titled? | `pull_title` |
| When you approve a result, should the pull request go to reviewers, or stay a draft you mark ready yourself? | `after_approval`: `ready` or `draft` |
| Is there a shared branch to try changes on before review? | a move with `how = "merge"` ("Card options" below) |
| Do urgent fixes go out another way? | a move with `how = "pick"` to that branch |
| Which other branches must nobody push to? | `shared` |
| What is the full test command? What else may sessions run? | `test`, `allow` |
| Do you want to approve each plan, or only the result? | `autonomy` in `[spaces.<name>.defaults]`: `attended` or `autonomous` |
| Screenshots, new tests, a design note with each change? | the same table: `screenshots`, `unit_tests`, `design_doc` |
| Is there a story tracker? | Shortcut: see below. Another one: `story = "none"` in the same table |

These settings decide what the Dashboard shows. A move becomes a button in a card's More menu, with its `label`, so
name it in the team's words. The New card form offers each repo's own `bases`, and story fields only with a tracker.
Two teams with different defaults or logins are two spaces.

Leave out what does not apply: nothing here assumes a staging branch or a hotfix path. Wishes with no setting
("small pull requests", "our commit style") go in the repo's `notes`, or in `RULES.md` when they are for everything.
Merging stays with people, on the code host: approving never merges.

## 4. Write the settings

`cp config.example.toml config.toml`, then edit the tables that are there: a second `[spaces.work]` is an error. Rename the
example repo and add one like it for each other repo. Someone coming from the first Shipyard keeps its names for spaces
and repos (`~/shipyard/config.toml`), or their cards cannot come over. Add the liaison and the builder's door too, with
this folder's own path. It ends up like this:

```
[person]
name = "Sam"                  # what sessions call the person

[spaces.work]
config_dir = "~/.claude"      # the Claude login this space's sessions use
model = "opus"

[spaces.work.repos.myrepo]
path = "~/code/myrepo"        # an existing clone with an origin
base = "main"                 # the branch pull requests target
host = "bitbucket"            # or "github". On a private GitHub repo with a free plan, add drafts = false:
                              # there are no drafts there, so the pull request opens when the result is approved
test = "npm test"             # the repo's full test command
together = ["myweb"]          # another repo here that often changes with it; leave it out when there is none

[liaison]
space = "work"

[builder]                     # keep a builder ready: leave it out if they chose to start one only when needed (step 3)
space = "work"

[doorways.shipyard]           # where they can start a session in this folder, from the Claude app
path = "~/shipyard-2"
```

**Everything personal goes here or in `RULES.md`, never in Shipyard's other files.** Those are the same for everyone, and updates
replace them. A wish no setting covers: note it, and once they are set up offer it as a new setting (`CONTRIBUTING.md`).

Optional keys: `max_running` (2), `min_free_gb` (5), `watch_minutes` (5), `idle_minutes` (120), `keep_days` (7).

## 5. The permissions, in one go

**ASK** them to run this once, in a second terminal window. Fill in this folder's real path, and the Python that works
(`command -v python3` in your session), because their new window may still find an older one:

```
cd ~/shipyard-2 && ~/.local/bin/python3 ./shipyard permissions
```

It lists what only they can give, then takes them through it: trust in each repo's folder (Claude Code starts no
background session without it), and a token for each code host in use (Bitbucket, GitHub), typed where no chat sees it. `./shipyard permissions --list` shows you
what is left. A session is refused the command itself: their yes is theirs.

Done when the list is empty.

## 6. Check it works

1. `./shipyard doctor` says `ok` on every line. (A `note` line tells how this copy compares with the public version. It is no problem.) Each `FIX` line says what to do. For Bitbucket, 401 is a wrong token; 403 or
   404 a missing scope, or an account that cannot see that repo. They run step 5 again: it asks for a new one.
2. `python3 -m unittest discover tests` passes. It touches no real repo. On a failure, report the test's name and stop.
3. `./shipyard flow` prints, for each repo, every button and what pressing it will do, worked out from the settings. `FIX` lines
   come first. **ASK**, going through it in words: "When you approve a result, ... Is that what your team expects?" Change
   the setting and run it again until they say every line is right. The Dashboard shows the same words beside its buttons.

## 7. Start it, with the liaison and the builder

Their answer to question 6 in step 3 decides the builder: with a yes, `[builder]` is in `config.toml` (step 4); without one, it is not.

You do all of this. On Linux, the permissions step already let services run without a login.

```
./shipyard service install      # the Dashboard and the loop, at login and after any stop
./shipyard doorway install      # sessions can start in this folder from the Claude app
./shipyard liaison start        # the session that runs Shipyard for them
./shipyard builder start        # only with [builder]: the builder, kept ready
```

- `./shipyard service status` shows both `running`; if not, read `data/logs/`. Run `install` again after editing `config.toml`.
- `./shipyard doorway status` shows `running`, and `./shipyard liaison status` says ready or working, and connected. With
  `[builder]`, `./shipyard builder status` says the same on its `kept:` line.
- The **liaison** is one lasting session. Its title is "Shipyard liaison" and when it started, such as "Shipyard liaison 26 Dec 04:10",
  so no two share one. From here on the main chat takes cards to it;
  "Shipyard setup" still does steps 8 to 10. Send it a first message, "What is waiting?", and see it answer.
- The **builder** changes Shipyard itself. With `[builder]` it is one lasting session titled "Shipyard builder" and when it
  started, which Shipyard keeps like the liaison. Requests for it go through the liaison (`./shipyard builder ask`), and wait until it is free, so none is
  lost while it is down. Without `[builder]`, start one in this folder through the doorway when it is needed: its first message is
  "You are the Shipyard builder", then what they want, and `CLAUDE.md` sends it to its skill. There is only ever one at work: it
  holds the claim that `./shipyard builder status` shows, and a second one is refused.

**ASK** them to open the Dashboard, `http://127.0.0.1:8900` on that computer. To show them round without a real card, use
"The made-up board" below.

## 8. Bring cards over (only from the first Shipyard)

1. Put `old_board = "~/shipyard/state/board.db"` at the top of `config.toml`. It is only ever read.
2. `python3 tools/bring.py --list` shows each open card and whether it can come. Cards being built finish there.
3. **ASK** which to bring, with the list in words. Suggest the ones waiting on them and in review.
4. `python3 tools/bring.py c-1 c-2` says what it would do; with `--go` it does it. Run it again safely: it skips
   what is here. In the old app, mark each one blocked, so both never work on one card (`kb block --help`).
5. **ASK** whether to stop the old app, and leave it running until they say yes. Then stop each of its services whose name
   starts with `dev.shipyard.`. This app's start with `dev.shipyard2.`: leave those, and the old `backup` ones while the
   old cards matter. On a Mac, `launchctl list | grep -F 'dev.shipyard.'` shows them, and `launchctl bootout
   gui/$(id -u)/<label>` then `launchctl disable gui/$(id -u)/<label>` stops one. On Linux, `systemctl --user
   list-units 'dev.shipyard.*'` and `systemctl --user disable --now <name>`. Nothing is deleted, so it can come back.

Done when every card they named shows in `./shipyard list`, and each one is blocked or done in the old app.

## 9. For the main chat: what to remember

Keep this in your own memory, with the path filled in:

> Shipyard runs on my person's computer in <path>. `docs/WORKING.md` there says who does what, where each request goes, and
> the limits: read it before acting on anything about Shipyard. To run something or see what waits, message the liaison,
> with their own words quoted: the session whose title starts with "Shipyard liaison", then says when it started, such as "Shipyard
> liaison 26 Dec 04:10". A new one, with a new title, takes over about once a day: each time, list the sessions whose title starts
> so and take the newest that is connected. Never keep a full title or a link. If none is, wait five minutes: it comes back by itself. To change Shipyard, ask the liaison to
> pass the request on with `./shipyard builder ask`, their words quoted: it waits until the builder is free. With a builder kept ready
> I may also talk to the session whose title starts with "Shipyard builder" while it is connected, looking it up the same way each time; without one, the
> liaison says whether to start a session in the Shipyard folder as its builder. Never two. Quoting my person is enough for everyday
> requests, but not for a step that starts a session: starting, resuming or retrying a card, or swapping the liaison or the builder.
> The Claude app holds those back on a message passed on from another chat. For these I put the message up for their Allow straight
> away, or they write to the liaison themselves. Only they approve
> and ship, on the Dashboard. When something in Shipyard itself is wrong, offer to have the builder fix it, and then to send the
> fix to everyone as a pull request (`CONTRIBUTING.md` there): it is public, so each one needs their yes. How they want things done is in `RULES.md`: when they tell me a lasting wish, I have it put
> where "Fine-tuning" says. Shipyard's code is shared: a wish becomes a setting, or a pull request for everyone, never a private
> change to the code. About once a week I ask the liaison to run `./shipyard doctor`, tell my person about updates and drift it
> notes, and offer to have them handled.

**Channels.** If they said yes to channels, make the ones in "Channels" in `docs/WORKING.md` where you can make
channels, with one line each on what belongs there. Where you cannot, give them the names and lines to make
themselves. Do it before the first card, so work is apart from the start. Remember which channel is for what.

**ASK** whether they have rules to start with (how plans should read, hours, what to always ask). The liaison writes them
to `RULES.md`, one a line.

**Did a step here fail, or say something wrong?** Note it, and once they are set up, offer to send the fix as `CONTRIBUTING.md`
says, so the next person does not meet it.

## 10. Finished when

- `./shipyard doctor` says `ok` on every line, `./shipyard permissions --list` is empty, and both services run.
- The person agreed to every line of `./shipyard flow`, opened the Dashboard, and saw their own repos in New card.
- The main chat got an answer from the liaison.
- With `[builder]`: the session whose title starts with "Shipyard builder" answers in the Claude app, and `./shipyard builder status` says connected. Without it: the
  doorway opens, the main chat started a session in this folder through it, it said it is the builder, and it was closed. If the
  main chat cannot start one, **ASK** them to pick this computer and folder in the Claude app.
- One small real card went from filed to an open pull request, with them approving the result. **ASK** which one.

Tell them what you checked, what you skipped, and how to undo it (last section). Last of all, tell them the terminal window
from step 1 can be closed: the liaison, the builder and the door run by themselves. On Windows, one WSL window has to stay open, or
Windows may stop everything in it.

# Reference

## The made-up board

`python3 tools/demo.py <empty folder>` writes a pretend board (a pretend code host, cards at most stages)
and prints two lines: an `export SHIPYARD_DATA=... SHIPYARD_CONFIG=...` line and a
`shipyard dashboard --port 8901` line. Run the two together, in one background command, or the second opens the real
board. Open `http://127.0.0.1:8901`: cards show in every column but Assigned. Nothing leaves this computer. Stop it
afterward, and use a new shell, or later commands use the demo board.

## Shortcut stories (optional)

A card can make a story when it starts, and move it when its result is approved. Until this is set, cards make none.

1. In `config.toml`, take the `# ` off `[spaces.work.story]`. `review_state` is the exact name of the state for work in review.
2. **ASK** them to run `./shipyard permissions`: it asks for the Shortcut token.
3. `team` is the team's id. Ask the Shortcut MCP server for the teams, from a new session.

## Card types

The board sorts cards into three types, worked out from the card itself: **personal** (in the space
named `personal`), **research** (kind `research`) and **work** (everything else). Work and personal show
until you turn research on. Attention always shows every type.

For personal cards, add the space. Without repos its cards are to-dos: file, note, mark done.

```
[spaces.personal]
config_dir = "~/.claude"
```

A card leaves the board `done_days` (3) days after it finishes and shows under Cards, then Archive.
Nothing is moved or deleted.

## After a card ships

A result can list steps for later (`## After this ships`). They show on the card, to tick. When the card is done
with steps left, `./shipyard list` and the card ask once whether to follow up. Yes keeps the card in Done until
every step is ticked; no lets it go to the Archive. `./shipyard later <id>` shows and settles them.

## Allow lists

Sessions run unattended, so a command not allowed is refused. The base list is
`template/permissions.json` (read, edit, test, local git, never a push). Add more in `config.toml`:
`allow` / `deny` under a space apply to its cards; `allow` under a repo only to that repo (never a
push). Syntax: `"Bash(make test:*)"`. Base denies stay. Changes apply to the next session started.

## Card options

Set when filing (the Dashboard's form, or `--option key=value`), and changed with **Edit** on the card or
`./shipyard set <id> key=value`. The form shows what can change at the card's stage:

- **Before it starts:** every field, also `title`, `ask`, `model`, `branch`, `repo=api,web:release`, `base` and `space`. In another
  space, what does not fit (repos, base, story) is cleared, and it says so.
- **While its session plans or builds:** all but the space, the branch name and what it starts after. The session is told what changed,
  old and new, at its next step, and nothing it made for the card as it was is taken. A repo you add gets its worktree at once; one
  without work in it can be taken off. For a new base the session moves its commits, and the pull request follows when it hands
  over. A waiting plan goes back when the request, guidance, kind, repos or a base change. With "Show me the plan first" on, a new
  request while building is planned again and waits for you.
- **From the result on:** its title and `short`, as labels. To change more, send it back first.

A branch or model that does not exist is refused. Only the person switches whether the plan waits, once a card has started. Defaults and meanings are in `template/card.toml`; a space can change
them under `[spaces.<name>.defaults]`. `bases` under a repo lists the base branches the form offers.

**Several repos on one card.** Pick the first repo in New card and tick the others under "Also changes", or file with
`--repo api --repo web:release` (`:` gives that repo another base). One session plans and builds all of it, each changed repo
runs its own tests and gets its own pull request, and one approval sends them all. The card is done when every one has
merged. A repo the work did not need is left alone. Two cards that name each other with `pair` are for halves to approve apart.

**Reviews.** A card of the kind review, with `review_pr`, reads someone else's pull request. Its result page lists the comments it
would make. The person ticks, edits or drops each, picks comment only, request changes or approve, and presses the button. The
token needs write for pull requests.

A repo can also offer **moves**, extra ways out for a card's commits beside its own pull request:

```
[spaces.work.repos.myrepo.moves.dev]
label = "Merge to dev"
how = "merge"            # merge the card's branch into `to` and push it, to try it live
to = "dev"
[spaces.work.repos.myrepo.moves.main]
label = "Early to main"
how = "pick"             # copy its commits onto a branch from `to`, with a second pull request
to = "main"
only_base = "staging"    # only for cards based there
```

Only the person starts a move (the card's menu, or `./shipyard move <id> <key>`). A
conflict goes to the card's session, which can send only what was approved.

## Doorways

A doorway offers a folder on this computer to the Claude app, so a session can start there from any
device: `claude remote-control` kept running as a background service.

```
[doorways.myrepo]
repo = "work/myrepo"     # "space/repo": takes that repo's path, worktree command, allow list
[doorways.scratch]
path = "~/scratch"       # not a repo
spawn = "same-dir"       # "worktree" (default) gives each session its own worktree
capacity = 8             # sessions at once (default 8)
allow = []               # commands allowed in this folder
```

Remote Control is on for the account since step 1 of the setup, and the folder has to be trusted (`./shipyard permissions`). Then:

```
./shipyard doorway install [name]    # no name: all of them
./shipyard doorway status [name]     # "running", or "not installed"
./shipyard doorway remove [name]
./shipyard doorway install --restart [name]   # apply changed settings now
```

`install` adds the allow rules, and rules that keep sessions off the Dashboard and the approving commands, to the folder's `.claude/settings.local.json` (add only; first
backup in `data/backups/`). A running doorway keeps its old settings unless you pass `--restart`,
which ends that doorway's sessions: ask first. `remove` stops the service but leaves those rules.

## Liaison

One long-running session in the Shipyard folder, titled "Shipyard liaison" and when it started. The person talks to it
(often from a phone); it runs Shipyard commands and keeps `HANDOFF.md`. It closes a card only
when asked, cannot approve or ship, and changes no code. Small runs it does itself go in the Ops log
(Cards, then Ops log), never on the board. The loop replaces it daily (after 04:00, once unused for 30 minutes and with no job running) and
the new one starts from `HANDOFF.md`. One that Claude Code ended, or that lost the Claude app, comes back in its own conversation. A new one takes over
only once it has reached the app, and nothing starts or is archived while the computer has no network. Each one that has handed
over is archived: it leaves the Claude app's list, and `claude --resume` still finds its conversation.

```
[liaison]
space = "work"
model = "opus"           # optional; defaults to the space's model
```

```
./shipyard liaison start     # "on, as Shipyard liaison 26 Dec 04:10", or "already on"
./shipyard liaison status    # state, title, connected and its link, since when, session id; "off" or "not running"
./shipyard liaison replace   # a fresh one, once this one's work is done; --now does not wait, and ends a job it has running
./shipyard liaison off       # stop it and keep the loop from restarting it
```

Proof: the Claude app lists a session whose title starts with "Shipyard liaison". If not, check `claude agents --json` and the login.

## Builder

One builder changes Shipyard at a time: it claims first (`./shipyard builder claim`), and a second one is refused. With `[builder]`,
Shipyard keeps one ready, titled "Shipyard builder" and when it started, kept the same way as the liaison. Claude Code ends a session that sat idle for
some hours; the builder then comes back in its own conversation, so its link in the app and what it was doing stay. It is swapped for
a fresh one at most once a day (after 04:00, once unused for 30 minutes), never while it holds the claim or has a job running.

```
[builder]
space = "work"
model = "opus"           # optional; defaults to the space's model
```

```
./shipyard builder ask "<request>"   # the liaison passes one on, the person's words quoted; it waits until the builder is free
./shipyard builder requests          # what waits; a builder started by hand reads them here, then: requests --took
./shipyard builder status            # who holds the claim; with [builder], the kept one, connected or not
./shipyard builder start             # begin keeping one
./shipyard builder replace           # a fresh one, once this one's work is done; --now does not wait
./shipyard builder off               # stop it and keep the loop from restarting it
```

A request waits while another session holds the claim, and reaches the kept builder when that one lets go.

## Backup

Everything lives on this computer, so keep an encrypted copy somewhere else. The loop makes one every hour with
`gpg` and `rclone` (install both first). **ASK** them to run `rclone config` once to sign in to the
store, make a key file (`openssl rand -base64 32 > ~/.shipyard-backup.key && chmod 600 ~/.shipyard-backup.key`)
and save its contents in a password manager: without it no copy can be opened. Then:

```
[backup]
store = "my-drive:shipyard-backup"     # an rclone remote and a folder used for nothing else
rclone_config = "~/.config/rclone/rclone.conf"
key_file = "~/.shipyard-backup.key"
```

```
./shipyard backup run                # one now
./shipyard backup status             # the last copy, and when one was last opened again
./shipyard backup restore <folder>   # the newest, into an empty folder
```

In it: cards and their folders, `config.toml`, `HANDOFF.md`, `work/`, the git history. Not in it:
`data/backups`, logs, session conversations. Copies are kept for a day, then one a day for 30 days, then one a
month. Once a week one is fetched back and opened. The Dashboard's header says so when no copy worked for 6 hours.

## Remote access (optional)

The Dashboard can answer on the person's own Tailscale devices, never the internet. **ASK**: the person
installs Tailscale and signs in, then runs `tailscale serve --bg --https=8443 http://127.0.0.1:8900`
and adds:

```
[remote]
address = "https://<this mac>.<tailnet>.ts.net:8443"
login = "<their Tailscale login>"     # nobody else on the tailnet gets in
```

Rerun `./shipyard service install` to apply. That Tailscale login is all an approval from another device needs.

## Where sessions run, and after a card is done

Card sessions and the liaison run on this computer. When the person starts one in the Claude app: a cloud
session for anything that does not need this computer; this computer (a doorway) for repo, dev and Shipyard work.
When a card is done:

- Its session is stopped at once.
- A merged card's worktree and local branch are removed.
- An unmerged worktree is kept `keep_days` (7) days, then removed. Its branch stays.
- Anything that exists only here is kept, and the card says so (uncommitted files, commits the pull
  request lacks, a worktree still in use).
- A session unused for `idle_minutes` (120) is stopped; the next message starts it again.
- `./shipyard tidy` does the cleanup once, by hand.

## Undo

| Step | Undo |
|---|---|
| Remote access | `tailscale serve --https=8443 off`, delete `[remote]` |
| Backup | delete `[backup]` (copies already in the store stay) |
| Liaison | `./shipyard liaison off`, delete `[liaison]` |
| Builder kept ready | `./shipyard builder off`, delete `[builder]` |
| Doorways | `./shipyard doorway remove`, delete `[doorways.*]` |
| The last update | `./shipyard update --undo` |
| Services | `./shipyard service remove` |
| Settings, install | delete `config.toml` and `node_modules/` (cards stay in `data/`) |
