"""Handing over, approving and shipping.

`submit` is the session's: it checks the evidence and hands the card to the person.
`approve` and `ship` are the person's, pressed on the Dashboard or typed in their own terminal. Nothing more
is asked; a Claude session is refused. They record exactly what was approved, and only then touch the pull request. Their steps look at what is
already true first, so running one again after a failure finishes it and repeats nothing.
"""

import hashlib
import json
import os
import re
import subprocess
from contextvars import ContextVar

from . import checks, config, flow, parts, remarks, session, store
from .config import Refused
from .work import alone, git, host, named, within


# Where the press came from, for the record. The Dashboard sets it for each request.
approved_from: ContextVar = ContextVar("approved_from", default="the command line")


def by_person(what, liaison=False, instead=None):
    """Refuse a Claude session. Every one has CLAUDECODE in the environment of what it runs.
    `liaison` lets that one session through, for what it may do when they ask it to."""
    if liaison and os.environ.get("SHIPYARD_ACTOR") == "liaison" and not os.environ.get("SHIPYARD_CARD"):
        return
    if any(os.environ.get(name) for name in ("CLAUDECODE", "SHIPYARD_CARD", "SHIPYARD_ACTOR")):
        raise Refused(f"A session cannot {what}. {instead or config.person(True) + ' does that on the Dashboard.'}")


# --- the session's side ---

def submit_plan(card_id, change=None):
    with alone(card_id):
        card = store.get(card_id)
        ref = store.plan_hash(card_id)
        if card["state"] == "plan_ready":
            return card
        if card["state"] == "planning":
            _knows(card, change, ref)
            checks.readable(card_id, "plan")
        # Decided as it moves, so an approval switched on at the last moment still counts.
        card = store.move(card_id, lambda now: "plan_ready" if now["options"]["autonomy"] == "attended" else "building", "session",
                          "plan written", expect="planning", plan=ref)
        session.settled(card_id, "change")
        return card


def submit_result(card_id, no_code=None, elsewhere=None, change=None):
    with alone(card_id):
        _knows(store.get(card_id), change)
        card = _submit_result(card_id, no_code, elsewhere)
        session.settled(card_id, "change")
        return card


def _knows(card, change, plan=None):
    """Refuse what was made for the card as it was before an edit. A message waits for the end of the session's turn, so the session
    may not know of it: only the number of the newest change shows that it does, and this refusal tells it."""
    news = store.unheard(card["id"]) if card["state"] in store.WORKING else []
    if not news:
        return
    n, what = news[-1]["data"]["n"], "plan" if card["state"] == "planning" else "result"
    again = f"shipyard submit {card['id']} {what} --change {n}"
    if change != n:
        store.note(card["id"], "shipyard", "not_taken", f"The {what} was made before change {n}. The session has been told now", plan=plan)
        raise Refused(f"The card was changed while you worked, so this was not taken. {told(news)}\n\nBring your {what} in line with that. Then: {again}")
    old = {e["data"].get("plan") for e in [*news, *store.events(card["id"], "not_taken")] if e["id"] >= news[0]["id"]}
    if plan and plan in old and any("ask" in e["data"]["was"] for e in news):
        raise Refused(f"plan.md is still the one written for the earlier request. Work the new one in, or say at its top that it changes nothing. Then: {again}")


def told(news) -> str:
    """What changed, for the session."""
    return "What changed:\n\n" + "\n\n".join(f"- {line}" for e in news for line in e["data"]["lines"])


def _submit_result(card_id, no_code=None, elsewhere=None):
    card = _notice(card_id)
    checks.none_stranded(card)
    if card["state"] == "shipping":
        return _submit_replies(card)
    if card["state"] != "building":
        raise Refused(f"{card_id} is at {card['state']}; a result is handed over from building.")
    if card["options"]["kind"] in store.NO_CODE and not no_code:
        raise Refused(f"A {card['options']['kind']} card has no pull request. Use --no-code \"<one line>\".")
    if no_code or elsewhere:
        if not (config.card_dir(card_id) / "result.md").exists():
            raise Refused("Write result.md first.")
        checks.readable(card_id, "result")
        return store.move(card_id, "result_ready", "session", no_code or f"The change is at {elsewhere}",
                          finish="no_code" if no_code else "elsewhere", link=elsewhere, **(remarks.check(card) if remarks.offers(card) else {}))
    if checks.merged_there(card):  # it merged while it was back here, and nothing came after: there is nothing to check or send
        checks.readable(card_id, "result")
        return store.move(card_id, "result_ready", "session", "result handed over", head=checks.ref(card))
    checks.result_ok(card)
    checks.readable(card_id, "result")
    for one in checks.going(card):
        _push(one)
        if flow.has_drafts(config.repo(one["space"], one["repo"])):
            _draft(one)
    _link(card_id)
    return store.move(card_id, "result_ready", "session", "result handed over", head=checks.ref(card))


def _notice(card_id) -> dict:
    """The card, with any of its pull requests that merged meanwhile marked so: nothing is pushed to those again."""
    card = store.get(card_id)
    for one in store.each(card) if card["state"] in ("building", "result_ready", "shipping") else []:
        if one["pr"].get("number") and not store.over(one) and (look := host(one).look(one["pr"]["number"]))["state"] == "merged":
            store.put(one, pr={"merged": look["head"] or one["pr"].get("pushed") or "?"})
    return store.get(card_id)


def replies(card) -> list[dict]:
    path = config.card_dir(card["id"]) / "replies.json"
    return json.loads(path.read_text()) if path.exists() else []


def _submit_replies(card):
    """Review comments or CI were handled while shipping: hold the fixes and replies for Ship."""
    waiting = replies(card)
    for one in waiting:
        if not one.get("text") or "comment" not in one:
            raise Refused('Each entry in replies.json needs "comment" (its id) and "text".')
        has = [c["repo"] for c in store.each(card) if c["pr"].get("number")]
        if card["more"] and one.get("repo") not in has:
            raise Refused(f'Each entry in replies.json needs "repo", the one its pull request is in: {" or ".join(has)}.')
    commits = _unpushed(card)
    if commits:
        checks.result_ok(card)
        checks.readable(card["id"], "result")
    if not waiting and not commits:
        store.note(card["id"], "session", "handled", "nothing to send")
        return card
    parts = [f"{n} {word}{'' if n == 1 else 's' if word == 'commit' else ''}"
             for n, word in ((commits, "commit"),) if n]
    if waiting:
        parts.append(f"{len(waiting)} {'reply' if len(waiting) == 1 else 'replies'}")
    return store.update(card["id"], needs=f"Ready to send: {' and '.join(parts)}. Ship sends them.")


def _remote_head(card):
    out = git(card["worktree"], "ls-remote", "origin", f"refs/heads/{card['branch']}")
    return out.split()[0] if out else None


def _unpushed(card) -> int:
    return sum(_waiting(one) for one in checks.going(card))


def _waiting(card) -> int:
    """Commits in one repo that its remote branch does not have."""
    there = _remote_head(card)
    if there == checks.head(card):
        return 0
    return int(git(card["worktree"], "rev-list", "--count", f"{there or checks.base_ref(card)}..HEAD", ok=False) or 1)


def _push(card):
    """Push only this card's branch. A rewritten branch is forced only over the commit
    Shipyard itself last pushed, so nobody else's push is ever lost."""
    branch, here, there = card["branch"], checks.head(card), _remote_head(card)
    if branch in flow.shared(config.repo(card["space"], card["repo"]), card["base"]):
        raise Refused(f"{within(card)}{branch} is a shared branch. Shipyard never pushes to it.")
    if there == here:
        return
    args = []
    if there:
        known = subprocess.run(["git", "-C", card["worktree"], "merge-base", "--is-ancestor", there, "HEAD"],
                               capture_output=True).returncode == 0
        if not known:
            if there != card["pr"].get("pushed"):
                raise Refused(f"{within(card)}Someone else pushed to {branch}. Bring their commits in first.")
            args = [f"--force-with-lease=refs/heads/{branch}:{there}"]
    git(card["worktree"], "push", "--quiet", *args, "origin", f"HEAD:refs/heads/{branch}")
    store.put(card, pr={"pushed": here})
    store.note(card["id"], "shipyard", "pushed", f"{within(card)}{here[:10]}")


def pr_body(card) -> str:
    """The `## Pull request` section of result.md, else its opening paragraph. With several repos, the section for
    this one (`## Pull request: <repo>`) when there is one, and links to the others."""
    text = (config.card_dir(card["id"]) / "result.md").read_text()
    heads = [rf"Pull request: *{re.escape(card['repo'])}", "Pull request"] if card["more"] else ["Pull request"]
    match = next(filter(None, (re.search(rf"^## {h}\s*\n(.*?)(?=^## |\Z)", text, re.M | re.S) for h in heads)), None)
    body = (match.group(1).strip() if match else text.split("\n## ")[0].split("\n", 1)[-1].strip()) or store.first_title(card)
    others = [f"- {one['repo']}: {one['pr']['url']}" for one in store.each(card) if one["pr"].get("url") and one["repo"] != card["repo"]]
    return body + ("\n\nThis change also has a part in:\n" + "\n".join(others) if others else "")


def _link(card_id):
    """Each pull request of one change names the others. They are only known once all are open."""
    card = store.get(card_id)
    for one in [c for c in checks.going(card) if c["pr"].get("number")] if card["more"] else []:
        host(one).set_body(one["pr"]["number"], pr_body(one))


def _draft(card):
    """Open the draft, or find the one already open and refresh its text."""
    place = host(card)
    found = place.find(card["branch"])
    if found:
        place.set_body(found["number"], pr_body(card))
        place.retarget(found["number"], card["base"])  # it may have been opened for another base
    else:
        title = named(card, config.repo(card["space"], card["repo"]), "pull_title", store.first_title(card))
        wait = flow.has_drafts(config.repo(card["space"], card["repo"]))
        if not wait and not store.approval(card["id"], "result", checks.ref(store.get(card["id"]))) and store.get(card["id"])["state"] != "shipping":
            raise Refused(f"{within(card)}This repo has no draft pull requests, so its pull request opens only once the result is approved.")
        found = place.open_draft(title, card["branch"], card["base"], pr_body(card), draft=wait)
        store.note(card["id"], "shipyard", "draft_opened" if wait else "pull_opened", found["url"])
    return store.put(card, pr=found)


# --- the person's side ---

def approve_plan(card_id, picks=None, said=""):
    card = store.get(card_id)
    if card["state"] != "plan_ready":
        raise Refused(f"{card_id} has no plan waiting (it is at {card['state']}).")
    said = "\n\n".join(filter(None, [said, parts.written(card_id, "plan")]))
    ref = store.plan_hash(card_id)
    by_person("approve a plan")
    store.note(card_id, "person", "approved", said, what="plan", ref=ref, picks=picks or {}, by=approved_from.get())
    store.move(card_id, "building", "person", "plan approved", expect="plan_ready")
    words = [f"{config.person(True)} approved the plan. Build it."]
    if picks:
        words.append("Picks: " + "; ".join(f"{k} = {v}" for k, v in picks.items()) + ".")
    words.append("Any decision not picked takes your recommendation.")
    if said:
        words.append(f"{config.person(True)} also said: {said}")
    session.wake(card_id, " ".join(words), "person")


def approve_result(card_id, said=""):
    """Approve, then publish. Also finishes an approved publish that stopped halfway."""
    card = _notice(card_id)
    if card["state"] != "result_ready":
        raise Refused(f"{card_id} has no result waiting (it is at {card['state']}).")
    if parts.notes(card_id, "result"):
        raise Refused("You left notes on this result. Send it back with them, or remove them, then approve.")
    if remarks.read(card):
        raise Refused("This review has comments to post. Choose which on its result page, on the Dashboard.")
    handed = [e for e in store.events(card_id, "state") if e["data"]["to"] == "result_ready"][-1]["data"]
    finish = handed.get("finish")
    ref = finish or checks.ref(card)
    checks.none_stranded(card)
    if not finish and handed.get("head") != ref:
        raise Refused(f"{card_id} changed after it was handed over. Send it back so it is checked again.")
    if not store.approval(card_id, "result", ref):
        by_person("approve a result")
        store.note(card_id, "person", "approved", said, what="result", ref=ref, by=approved_from.get())
    if finish:
        return store.move(card_id, "done", "person", handed.get("link") or "done, no code")
    if checks.merged_there(card):
        return store.move(card_id, "done", "person", "merged")  # it merged on the code host first: nothing is left to push or to edit there
    _publish(card_id, ref)
    card = store.move(card_id, "shipping", "person", "result approved")
    return _submit_replies(card) if replies(card) else card  # drafted while it was still a draft


def ship(card_id):
    """Send what the session prepared while the pull request was in review."""
    card = _notice(card_id)
    if card["state"] != "shipping":
        raise Refused(f"{card_id} is at {card['state']}; Ship is for a card whose pull request is open.")
    checks.none_stranded(card)
    ref, waiting = checks.ref(card), replies(card)
    if not waiting and not _unpushed(card):
        raise Refused(f"{card_id} has nothing to send.")
    if _unpushed(card):
        checks.result_ok(card)
    words = hashlib.sha256(json.dumps(waiting, sort_keys=True).encode()).hexdigest()
    if not store.approval(card_id, "ship", [ref, words]):
        by_person("ship")
        store.note(card_id, "person", "approved", "", what="ship", ref=[ref, words], by=approved_from.get())
    _publish(card_id, ref, waiting)
    if waiting:
        path = config.card_dir(card_id) / "replies.json"
        path.rename(path.with_name(f"replies-sent-{words[:8]}.json"))
    return store.update(card_id, needs=None)


def mark_ready(card_id):
    """The one place a draft becomes a real pull request. Refuses without a recorded
    approval of exactly the commit that is on the branch now."""
    card = store.get(card_id)
    ref = checks.ref(card)
    if card["state"] != "shipping" and not store.approval(card_id, "result", ref):
        raise Refused(f"{card_id} has no recorded approval for commit {ref if card['more'] else ref[:10]}, so its pull request stays a draft.")
    for one in checks.going(card):
        if not one["pr"].get("number"):
            raise Refused(f"{within(one)}{card_id} has no pull request.")
        if not flow.keeps_draft(config.repo(one["space"], one["repo"])):
            host(one).ready(one["pr"]["number"])


def _publish(card_id, ref, waiting=()):
    card = store.get(card_id)
    repos = checks.going(card)
    by_repo = {one["repo"]: one for one in store.each(card)}
    settings = config.space(card["space"]).get("story")

    def story():
        if card["story"] and settings and not any(
                e["text"] == "moved to review" for e in store.events(card_id, "story")):
            from integrations import shortcut
            shortcut.to_review(settings, card["story"])
            store.note(card_id, "shipyard", "story", "moved to review")

    def describe(one):
        now = store.each(store.get(card_id))[one.get("at", 0)]
        host(now).set_body(now["pr"]["number"], pr_body(now))

    def answer(r):
        one = by_repo[r.get("repo") or card["repo"]]
        host(one).reply(one["pr"]["number"], r["comment"], r["text"])

    steps = [(f"push the commits{within(one, ' to ', '')}", lambda one=one: _push(one)) for one in repos]
    steps += [(f"open the pull request in {one['repo']}", lambda one=one: _draft(one)) for one in repos  # a repo first changed by a fix
              if not one["pr"].get("number")]
    steps += [(f"update the description{within(one, ' in ', '')}", lambda one=one: describe(one)) for one in repos]
    if not all(flow.keeps_draft(config.repo(one["space"], one["repo"])) for one in repos):
        steps += [("mark it ready", lambda: mark_ready(card_id)), ("move the story", story)]
    steps += [(f"reply to comment {r['comment']}", lambda r=r: answer(r)) for r in waiting]
    for name, step in steps:
        try:
            step()
        except Refused as error:
            again = "ship" if card["state"] == "shipping" else "approve"
            store.note(card_id, "shipyard", "step_failed", f"{name}: {error}")
            store.update(card_id, needs=f"Approved, but it stopped at \"{name}\": {error} Run "
                                        f"{again} again: finished steps are not repeated.")
            raise
        store.note(card_id, "shipyard", "step", name, ref=ref)


# --- either side ---

def send_back(card_id, words, actor):
    """Write the feedback on the card and resume its session with it. `actor` is whoever really
    sent it: the Dashboard's button says person, the command line says duet."""
    card = store.get(card_id)
    what = {"plan_ready": "plan", "planning": "plan", "building": "result", "result_ready": "result",
            "shipping": "ship"}.get(card["state"])
    if not what:
        raise Refused(f"{card_id} is at {card['state']}; there is nothing to send back.")
    words = "\n\n".join(filter(None, [words.strip(), what in parts.READY and parts.written(card_id, what)]))
    if not words:
        raise Refused("Say what should change.")
    store.note(card_id, actor, "sent_back", words, what=what)
    if card["state"] == "plan_ready":
        store.move(card_id, "planning", actor, "plan sent back")
    elif card["state"] == "result_ready":
        store.move(card_id, "building", actor, "result sent back")
    session.wake(card_id, f"Your {what if what != 'ship' else 'work'} was sent back by {config.person() if actor == 'person' else actor} with this "
                          f"feedback. Address every point, then hand it over again:\n\n{words}", actor)
