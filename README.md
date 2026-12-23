# Shipyard

Shipyard turns a request into a pull request, with you deciding twice.

You write what you want on a **card**. A Claude Code session plans it, builds it in its own git worktree,
has it reviewed by a second session, and runs your tests. You read the plan and the result as pages on a
**Dashboard**, on your computer or your phone, and approve or send back. Until
you approve, your colleagues see a draft pull request at most, and Claude cannot approve for you.

```
Inbox → Assigned → Planning → Building → Review → Shipping → Done
                      ↑ you approve      ↑ you approve    ↑ merged
                      the plan (optional)  the result
```

## Set it up

Paste this to your Claude Duet, or to any Claude you talk to:

> Set up Shipyard for me from https://github.com/prajyot1111/shipyard-2. Read its README.md and SETUP.md and do the
> steps yourself, the liaison and the builder included. Ask me only for permissions, sign-ins and how my team works.

**Your Claude first checks that it can reach your computer**, and sets that up if not, asking you for the permissions. If it
cannot do that itself, it asks you to paste this line in a terminal on the computer that has your repos, and to leave the
window open until it says you can close it.

```
bash <(curl -fsSL https://raw.githubusercontent.com/prajyot1111/shipyard-2/main/start.sh)
```

[start.sh](start.sh) checks for Claude Code and offers to install it, signs you in, downloads Shipyard, and lets your
Claude work in that folder. After that your Claude does the setup, and you:

1. say which repos to use and where they are, and how your team works: branches, pull requests, what you want to approve;
2. run one line your Claude gives you (`./shipyard permissions`), which asks for everything only you can give;
3. allow the commands it asks about, in "Shipyard setup" in the Claude app, and approve your first result.

If you use the first Shipyard, it asks which cards to bring over.

**You need** a Mac or Linux computer that stays on while cards run (Windows through WSL, with a WSL window left open), a Claude subscription, and repos whose
pull requests are on **Bitbucket Cloud** or **GitHub**. On a Team or Enterprise plan, an
owner has to have allowed Remote Control. Claude checks for the rest (git, Claude Code, Node, Python) and asks before it installs anything.

## Who you talk to

- **Your main chat**, Claude Duet or any Claude: talk as you always do. It knows what becomes a card.
- **The liaison**, one long-running session on your computer, runs Shipyard for you, from your phone too.
- **The builder** changes Shipyard itself when you want it to work differently. Setup asks whether to keep one ready, as the
  liaison is, so a request for it is never lost; or one starts only when you need it.

[docs/WORKING.md](docs/WORKING.md) has the split, where each kind of request goes, and the values they all
follow. To change how it works for you, tell your main chat. Your own rules live in `RULES.md`, which
updates never touch.

## Look around first

```
git clone https://github.com/prajyot1111/shipyard-2 && cd shipyard-2
python3 tools/demo.py ~/shipyard-demo
```

It makes a pretend board in that folder and prints two lines to run. Nothing leaves your computer.

## Good to know

- Everything runs on your computer. Your cards, settings and logs stay there, in files git ignores. Claude Code
  sends what it reads to Anthropic, as in any session.
- Card sessions run by themselves, with an allow list of commands and no way to push. Read
  [template/permissions.json](template/permissions.json) before you trust it with a repo.
- The optional backup is encrypted on your computer before it leaves.
- One card can change several repos: one plan and one approval, with tests and a linked pull request in each.
- A review card reads someone else's pull request. You choose which of its comments are posted, edit them, and give the verdict.
- Not built: one review card for pull requests in two repos, sessions for personal cards, Windows without WSL.

## Make it yours, and stay up to date

**The code is the same for everyone. What is yours is in files git ignores:** `config.toml` (repos, branches, buttons, how your team
works), `RULES.md` (how you want Claude to work) and `data/` (your cards). So an update never touches your setup.

- `./shipyard update` brings the newest version: it tries the tests first, keeps your settings, and can go back (`--undo`).
- `./shipyard doctor` says how far behind you are, and which shared files were changed on your computer.
- Want something no setting covers? Your Claude offers it here as a new setting, rather than changing only your copy.

## Found a problem? Send the fix

When your Claude sees something wrong in Shipyard itself, it can fix it and, after your yes, open a pull request here, so
everyone gets it. [CONTRIBUTING.md](CONTRIBUTING.md) tells it how, and what to keep out. It needs a free GitHub account.

## Licence

[Apache 2.0](LICENSE). It includes [marked](dashboard/static/vendor/marked.LICENSE) and
[mermaid](dashboard/static/vendor/mermaid.LICENSE), both MIT.
