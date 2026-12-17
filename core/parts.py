"""Notes and questions on one part of a plan or result.

A note waits on the card and goes to the session when the document is sent back, or with the approval
of a plan. A question goes at once: the session answers it beside the part and changes nothing. Both
are events on the card, so they are the same on every device and survive a new version of the page.
"""

from . import config, session, store
from .config import Refused

READY = {"plan": "plan_ready", "result": "result_ready"}


def _add(card_id, kind, what, where, words, ref, actor):
    if store.get(card_id)["state"] != READY.get(what):
        raise Refused(f"{card_id} has no {what} waiting for you, so nothing can be added to it now.")
    if not words.strip():
        raise Refused("Write something first.")
    where = {k: " ".join(str(where.get(k) or "").split())[:300] for k in ("section", "near", "quote")}
    store.note(card_id, actor, kind, words.strip(), what=what, ref=ref, **where)


def note(card_id, what, where, words, ref, actor):
    _add(card_id, "part_note", what, where, words, ref, actor)


def drop(card_id, what, number, actor):
    if number not in [n["n"] for n in notes(card_id, what)]:
        raise Refused("That note is gone already.")
    store.note(card_id, actor, "part_drop", "", to=number)


def ask(card_id, what, where, words, ref, actor):
    _add(card_id, "part_question", what, where, words, ref, actor)
    asked = questions(card_id, what)[-1]
    session.wake(card_id, f"{config.person(True)} has a question about your {what}. {_place(asked)}\n\n{asked['text']}\n\n"
                          f"Look it up if you are not sure, then answer it in plain words, for the page: "
                          f"{config.ROOT / 'shipyard'} answer {card_id} {asked['n']} \"<your answer>\"\n"
                          f"Do not change the {what}, and do not hand it over again: it still waits for a decision. If "
                          f"the question shows the {what} is wrong, say so in the answer. Then end your turn.", actor)


def answer(card_id, number, words, actor):
    if number not in [q["n"] for what in READY for q in questions(card_id, what)]:
        raise Refused(f"{card_id} has no question {number}.")
    if not words.strip():
        raise Refused("The answer is empty.")
    store.note(card_id, actor, "part_answer", words.strip(), to=number)


def _read(event) -> dict:
    return {"n": event["id"], "at": event["at"], "text": event["text"],
            **{k: event["data"].get(k, "") for k in ("section", "near", "quote")}}


def notes(card_id, what, events=None) -> list[dict]:
    """Notes not sent yet: those since this document was last sent back or approved."""
    events, out = events if events is not None else store.events(card_id), []
    for e in events:
        if e["kind"] in ("sent_back", "approved") and e["data"].get("what") == what:
            out = []
        elif e["kind"] == "part_note" and e["data"]["what"] == what:
            out.append(_read(e))
        elif e["kind"] == "part_drop":
            out = [n for n in out if n["n"] != e["data"]["to"]]
    return out


def questions(card_id, what, events=None) -> list[dict]:
    """Every question asked about this document, with its latest answer."""
    events = events if events is not None else store.events(card_id)
    said = {e["data"]["to"]: {"text": e["text"], "at": e["at"]} for e in events if e["kind"] == "part_answer"}
    return [{**_read(e), "answer": said.get(e["id"])} for e in events
            if e["kind"] == "part_question" and e["data"]["what"] == what]


def _place(n) -> str:
    at = f'In "{n["section"]}", at' if n["section"] else "At"
    return f'{at} "{n["near"]}"' + (f', on the words "{n["quote"]}":' if n["quote"] else ":")


def written(card_id, what) -> str:
    """The notes not sent yet, as the session reads them."""
    waiting = notes(card_id, what)
    return f"Notes on parts of the {what}:\n\n" + "\n\n".join(
        f"{i}. {_place(n)}\n{n['text']}" for i, n in enumerate(waiting, 1)) if waiting else ""
