# Sending a fix to everyone

Shipyard is changed by its users, mostly through their Claude. When yours finds something wrong in Shipyard itself, it
can fix it for you, then offer the fix here as a pull request. The owner reviews it and decides whether to merge.

This page is for the Claude that does it (the builder) and for anyone who does it by hand.

## Is it Shipyard's, or only yours?

| Send it | Keep it at home |
|---|---|
| Something breaks, or does not do what the Dashboard or the guides say | How your team works: branches, names, moves, tests. That is `config.toml` |
| A step in `SETUP.md` that failed or was not clear | How you want Claude to work or write. That is `RULES.md` |
| Something that fails on your kind of computer | A change that only makes sense for you |
| A missing piece others would want, such as another code host | |
| **A wish that no setting covers**: offer a new setting, so the code stays the same for everyone | |

Not sure, or a big change? Open an issue first and ask. Look through the open issues and pull requests too: it may be there.

## Make it

1. Start from the public version, not from your own copy, which may hold changes of yours. In the Shipyard folder:
   `git fetch origin && git worktree add -b fix/<short-name> ../shipyard-fix origin/main`, and work there.
   Turn on the check that reads every push first, once: `cp tools/pre-push "$(git rev-parse --git-common-dir)/hooks/pre-push"`.
2. Change only what the fix needs. Reproduce a bug first. Add a test that fails without the fix.
3. `python3 -m unittest discover tests` passes. For the Dashboard, look at it on the made-up board (`tools/demo.py`).
4. Leave `CHANGELOG.md` alone: the owner adds the line.

## Keep private things out

**This repo is public, and a pull request stays readable even after it is closed.** Before anything leaves the computer:

- Read the whole diff, the commit messages and the text of the pull request. No company, client, colleague, repo, branch or
  story names, no addresses or paths with a user name, no card text, logs or pictures of a real board. Use made-up names.
- Commit with your GitHub no-reply address (GitHub, Settings, Emails), not your work one:
  `git -c user.name="<name>" -c user.email="<id>+<login>@users.noreply.github.com" commit`.
- List those private words in `work/private-words.txt` in the main Shipyard folder (git ignores it), one a line. Then
  `python3 tools/outgoing.py --text <file with the title and text>` passes. It reads every commit, message and address, and looks for
  secrets with gitleaks (github.com/gitleaks/gitleaks). It finds only what it knows, so it does not replace your reading.

**Then ask the person.** Show them the diff and the exact title and text, say it will be public under their GitHub name,
and open it only after their yes. If the fix came out of work for an employer, ask whether they may share it.

## Open it

It needs a free GitHub account, even when your own repos are on Bitbucket, and the `gh` tool. **Only the person signs in**, once, in
their own terminal: `gh auth login`. No access to your repos elsewhere is used.

```
gh repo fork --remote --remote-name fork
git push -u fork fix/<short-name>
gh pr create --repo prajyot1111/shipyard-2 --base main --head <login>:fix/<short-name>
```

Say what was wrong, how you saw it, what changed, what you tested and on which system. No GitHub account? Keep the fix at home, and the
person can pass it on another way.

Until it is merged you can use the fix in your own copy: `git merge fix/<short-name>` in the main folder. `./shipyard doctor` names
it as changed here until then. Once it is merged, `./shipyard update` takes the public one, and nothing is left to look after.

What you send is under the [Apache 2.0](LICENSE) licence, like the rest.
