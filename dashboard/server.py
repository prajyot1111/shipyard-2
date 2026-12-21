"""The Dashboard's web server. It listens on this computer only. `tailscale serve` can stand in front of
it for the person's other devices: such a request must come from their own Tailscale login.

Reading never changes anything. Every change is a POST that another website cannot send. Being at
this computer, or signed in to the tailnet as them, is all an approval needs.
"""

import json
import mimetypes
import re
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from core import checks, config, edit, later, moves, parts, publish, remarks, session, store, watch, work
from core.config import Refused

from . import view

STATIC = Path(__file__).resolve().parent / "static"
PAGE_RULES = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
              "connect-src 'self'; frame-src 'self'; font-src 'self' data:; base-uri 'none'; form-action 'none'; "
              "frame-ancestors 'self'")
# A session's own drawing: it can run script, but has no address of its own and cannot reach anything.
FRAME_RULES = ("sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
               "img-src data:; frame-ancestors 'self'")
WHO = "person"
CARD = re.compile(r"/api/card/(s-\d+)(?:/(.+))?$")

_reviews = {"at": 0.0, "got": None}
_busy: set[str] = set()
_guard = threading.Lock()


def same_document(card_id, what, body):
    """Approve only what was on the page: not a newer version that arrived behind it."""
    now = view.document(card_id, what)
    if not now or now["ref"] != body.get("ref"):
        raise Refused(f"The {what} changed since you opened it. Read the new one, then approve.")


def approve_plan(card_id, body):
    same_document(card_id, "plan", body)
    publish.approve_plan(card_id, {str(k): str(v) for k, v in (body.get("picks") or {}).items()},
                         str(body.get("words") or ""))


def approve_result(card_id, body):
    same_document(card_id, "result", body)
    publish.approve_result(card_id, str(body.get("words") or ""))


def post_review(card_id, body):
    same_document(card_id, "result", body)
    remarks.post(card_id, [k for k in body.get("kept") or [] if isinstance(k, dict)], str(body.get("verdict")),
                 body.get("comments"), body.get("seen"), str(body.get("words") or ""))


def on_part(do):
    """A note or a question on one part, for the version of the document that is on the page."""
    def act_on(card_id, body):
        what = str(body.get("what"))
        now = view.document(card_id, what) if what in parts.READY else None
        if not now or now["ref"] != body.get("ref"):
            raise Refused("This page changed since you opened it. Read the new one, then try again.")
        do(card_id, what, body, said(body), now["ref"], WHO)
    return act_on


def ship(card_id, body):
    """Send the replies as they stand on the page, edited or dropped there."""
    if session.running(card_id):
        raise Refused("Its session is working right now. Wait for it to finish, then ship.")
    if "replies" in body:
        path = config.card_dir(card_id) / "replies.json"
        drafted = publish.replies(store.get(card_id))
        known = {(r.get("repo"), r["comment"]) for r in drafted}
        if body.get("drafted") != drafted or any((r.get("repo"), r.get("comment")) not in known for r in body["replies"]):
            raise Refused("The drafted replies changed since you opened this page. Read them again, then ship.")
        was = path.read_text() if path.exists() else "[]"
        kept = [{**({"repo": r["repo"]} if r.get("repo") else {}), "comment": r["comment"], "text": str(r["text"]).strip()} for r in body["replies"]
                if str(r.get("text") or "").strip()]
        edited = kept != drafted
        if edited:
            path.write_text(json.dumps(kept, indent=2))
        try:
            if kept or not drafted or publish._unpushed(store.get(card_id)):
                publish.ship(card_id)
            else:
                store.update(card_id, needs=None)  # every reply dropped and no commit: all settled
        finally:
            if edited and (not path.exists() or path.read_text() != was):
                store.note(card_id, WHO, "replies_edited", f"{len(kept)} of {len(drafted)} kept", was=drafted)
        return
    publish.ship(card_id)


def resume(card_id, body):
    card = store.get(card_id)
    if card["state"] in ("inbox", "assigned"):
        work.start(card_id, WHO)
    elif card["state"] == "result_ready":
        raise Refused("Its result is waiting. Approve it again, or send it back.")
    elif session.pending(card_id):
        store.update(card_id, needs=None)
        session.ensure(card_id)
    else:
        session.wake(card_id, "Carry on from where you stopped.", WHO)


def tell(card_id, body):
    card, words = store.get(card_id), said(body)
    if not card["session"]:
        raise Refused("This card has no session yet. Start it, or write a note.")
    session.wake(card_id, f"A message from {config.person()}: {words}", WHO)


def said(body) -> str:
    words = str(body.get("words") or "").strip()
    if not words:
        raise Refused("Write something first.")
    return words


def close(card_id, body):
    card, why = store.get(card_id), said(body)
    store.move(card_id, "done", WHO, why, closed=True)


ACTIONS = {
    "start": lambda i, b: work.start(i, WHO), "approve-plan": approve_plan, "approve-result": approve_result, "post-review": post_review,
    "send-back": lambda i, b: publish.send_back(i, str(b.get("words") or ""), WHO), "tell": tell, "resume": resume, "ship": ship,
    "note": lambda i, b: store.note(i, WHO, "note", said(b)), "close": close,
    "edit": lambda i, b: edit.change(i, b.get("fields") or {}, WHO, b.get("seen")),
    "move": lambda i, b: moves.start(i, str(b.get("key"))),
    "part-note": on_part(parts.note), "part-ask": on_part(parts.ask),
    "part-drop": lambda i, b: parts.drop(i, str(b.get("what")), b.get("n"), WHO),
    "check": lambda i, b: watch.check(store.get(i)),
    "later-tick": lambda i, b: later.tick(i, str(b.get("key") or ""), bool(b.get("done")), WHO),
    "later-answer": lambda i, b: later.answer(i, bool(b.get("follow")), WHO),
}


def file_card(body):
    ask = said(body)
    title = str(body.get("title") or "").strip() or re.split(r"(?<=[.?!])\s|\n", ask)[0][:90]
    options = {"autonomy": "attended" if body["attended"] else "autonomous"} if "attended" in body else {}
    options |= {k: str(body[k]).strip() for k in ("kind", "story", "review_pr", "after", "pair", "guidance", "short")
                if str(body.get(k) or "").strip()}
    options |= {k: bool(body[k]) for k in ("stack", "unit_tests", "screenshots", "design_doc", "rich_story", "test_doc") if k in body}
    others = [(str(r.get("repo")), str(r.get("base") or "").strip() or None) for r in body.get("others") or []]
    card = store.create(str(body.get("space")), title, ask, body.get("repo") or None, options,
                        body.get("model") or None, str(body.get("base") or "").strip() or None, actor=WHO, others=others)
    work.write_brief(card["id"])
    return {"id": card["id"]}


def act(card_id, name, body):
    """One action on a card at a time, so a double press never runs anything twice."""
    if name not in ACTIONS:
        raise Refused(f"There is no action called {name}.")
    with _guard:
        if card_id in _busy:
            raise Refused("Something is already in progress on this card.")
        _busy.add(card_id)
    try:
        out = ACTIONS[name](card_id, body)
        return {"ok": True, "said": out if name == "edit" else [out] if name == "move" else []}
    finally:
        with _guard:
            _busy.discard(card_id)


def reviews(fresh):
    if fresh or time.time() - _reviews["at"] > 300 or _reviews["got"] is None:
        _reviews.update(got=view.reviews(), at=time.time())
    return {**_reviews["got"], "age": int(time.time() - _reviews["at"])}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    writes = True

    def log_message(self, *args):
        pass

    def _send(self, code, body, kind="application/json", rules=PAGE_RULES):
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        for name, value in (("Content-Type", kind), ("Content-Length", str(len(raw))), ("Cache-Control", "no-store"),
                            ("Content-Security-Policy", rules), ("X-Content-Type-Options", "nosniff"),
                            ("Referrer-Policy", "no-referrer")):
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(raw)

    def _remote(self):
        """The address of the request, when it came through Tailscale; None when from this computer.
        Tailscale sets these headers itself and drops any a device sent."""
        if any(name.lower().startswith(("x-forwarded-", "tailscale-")) for name in self.headers):
            return config.load().get("remote", {}).get("address") or "nowhere"
        return None

    def _at_home(self) -> bool:
        """Only pages served from this address may talk to it, under its own name."""
        away = self._remote()
        if away:
            login = config.load().get("remote", {}).get("login")
            return bool(login and self.headers.get("Tailscale-User-Login") == login
                        and not self.headers.get("Tailscale-Funnel-Request")
                        and self.headers.get("Host") == urlsplit(away).netloc
                        and self.headers.get("Origin") in (None, away))
        port = self.server.server_port
        homes = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origin = self.headers.get("Origin")
        return (self.headers.get("Host") in homes
                and (origin is None or urlsplit(origin).netloc in homes and origin.startswith("http://")))

    def _answer(self, make):
        try:
            self._send(200, make())
        except Refused as error:
            self._send(409, {"error": str(error)})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as error:  # said on the page; the server carries on
            self._send(500, {"error": f"{type(error).__name__}: {error}"})

    def do_GET(self):
        if not self._at_home():
            return self._send(403, {"error": "Not from here."})
        url = urlsplit(self.path)
        path = unquote(url.path)
        if path == "/api/state":
            return self._answer(lambda: {**view.state(), "away": bool(self._remote())})
        if path == "/api/reviews":
            return self._answer(lambda: reviews("fresh" in url.query))
        if path == "/api/ops":
            return self._answer(lambda: {"rows": store.runs()})
        if path == "/api/archive":
            return self._answer(view.archive)
        match = CARD.match(path)
        if match:
            return self._card(*match.groups())
        if path.startswith("/api/"):
            return self._send(404, {"error": "Nothing here."})
        if path.startswith("/static/"):
            return self._file(STATIC, path[len("/static/"):], {".js", ".css", ".svg"})
        self._send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")

    def _card(self, card_id, rest):
        try:
            store.get(card_id)
        except Refused as error:
            return self._send(404, {"error": str(error)})
        if rest is None:
            return self._answer(lambda: view.card(card_id))
        if rest in ("files", "pull", "target"):
            return self._answer(lambda: getattr(view, rest)(card_id))
        if form := re.fullmatch(r"edit(?:/([^/]+))?", rest):
            return self._answer(lambda: edit.look(card_id, form.group(1)))
        frame = re.fullmatch(r"frame/(plan|result)/(\d+)", rest)
        if frame:
            return self._frame(card_id, frame.group(1), int(frame.group(2)))
        if rest.startswith("file/"):
            return self._file(config.card_dir(card_id), rest[5:], checks.SHOWN | checks.TEXT, only=("evidence", "reviews"))
        self._send(404, {"error": "Nothing here."})

    def _frame(self, card_id, what, n):
        doc = view.document(card_id, what)
        blocks = re.findall(r"^```html[^\n]*\n(.*?)^```", doc["text"], re.M | re.S) if doc else []
        if n >= len(blocks):
            return self._send(404, {"error": "Nothing here."})
        head = (STATIC / "frame.html").read_text()
        self._send(200, (head + blocks[n]).encode(), "text/html; charset=utf-8", FRAME_RULES)

    def _file(self, root, name, kinds, only=()):
        path, root = (root / name).resolve(), root.resolve()
        inside = path.is_relative_to(root) and path.is_file() and path.suffix.lower() in kinds
        if not inside or (only and path.relative_to(root).parts[0] not in only):
            return self._send(404, {"error": "No such file."})
        kind = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if only and path.suffix.lower() in checks.TEXT:
            kind = "text/plain; charset=utf-8"
        self._send(200, path.read_bytes(), kind)

    def do_POST(self):
        size = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(min(size, 1_000_000))
        if not (self._at_home() and self.headers.get("Content-Type") == "application/json"
                and self.headers.get("X-Shipyard") == "1" and size <= 1_000_000):
            return self._send(403, {"error": "Not from here."})
        if not self.writes:
            return self._send(403, {"error": "This is a preview; nothing can be changed from it."})
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            return self._send(400, {"error": "That was not readable."})
        if self.path == "/api/file":
            return self._answer(lambda: file_card(body))
        match = CARD.match(self.path)
        if not match or not match.group(2):
            return self._send(404, {"error": "Nothing here."})
        # Each request has its own thread, so this never reaches another one.
        publish.approved_from.set("the Dashboard, through Tailscale" if self._remote() else "the Dashboard on the computer")
        self._answer(lambda: act(match.group(1), match.group(2), body))


def make(port, writes=True) -> ThreadingHTTPServer:
    handler = type("Here", (Handler,), {"writes": writes})
    server = type("Server", (ThreadingHTTPServer,), {"request_queue_size": 128, "daemon_threads": True})(
        ("127.0.0.1", port), handler)
    return server
