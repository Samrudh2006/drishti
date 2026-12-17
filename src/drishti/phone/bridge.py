"""The phone server: a page, a pairing code, and the brain's own control channel.

What it is not: a second brain, a second way to act, or anything reachable from
outside the network it starts on. Every request the page makes ends up as one
control call on the session the person's own client is already attached to, so
the safety gate, the mode and the confirmation path are the ones that were there
before the phone existed.

The pairing code is printed on the PC and lives as long as this process. Nothing
on the network is served to a request without the cookie that answering the code
sets, and the code is the only thing that can set it.
"""

from __future__ import annotations

import importlib

import asyncio
import hmac
import json
import secrets
import socket
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

from drishti.phone import control
from drishti.phone.page import PAGE

COOKIE = "drishti_phone"
MAX_TASKS = 8
# A six-digit code is small enough to guess, so a wrong answer is limited rather
# than free: this many misses inside the window and the door is shut for a while.
MISS_LIMIT = 8
MISS_WINDOW_S = 300.0
LOCKOUT_S = 60.0
MAX_BODY = 8 << 10


class Pairing:
    """The code, the cookie it buys, and how many misses are allowed."""

    def __init__(self, code: str | None = None) -> None:
        self.code = code or f"{secrets.randbelow(1_000_000):06d}"
        self.token = secrets.token_urlsafe(24)
        self._misses: list[float] = []
        self._locked_until = 0.0
        self._lock = threading.Lock()

    def try_pair(self, code: str) -> bool:
        now = time.monotonic()
        with self._lock:
            if now < self._locked_until:
                return False
            if hmac.compare_digest(code.strip(), self.code):
                self._misses.clear()
                return True
            self._misses = [t for t in self._misses if now - t < MISS_WINDOW_S] + [now]
            if len(self._misses) >= MISS_LIMIT:
                self._locked_until = now + LOCKOUT_S
                self._misses.clear()
            return False

    def locked(self) -> bool:
        return time.monotonic() < self._locked_until


def _tasks(value: Any) -> list[dict[str, Any]]:
    out = []
    for t in value or []:
        if not isinstance(t, dict):
            continue
        notes = t.get("notes") or []
        out.append(
            {
                "title": str(t.get("title", "")),
                "state": str(t.get("state", "")),
                "notes": [str(n) for n in notes][-2:],
            }
        )
    return out[-MAX_TASKS:]


def _asks(value: Any) -> list[dict[str, Any]]:
    """The confirmations the PC is waiting on, as the page shows them."""
    out = []
    for ask in value or []:
        if not isinstance(ask, dict):
            continue
        summary = str(ask.get("summary", "")).strip()
        if not summary:
            continue
        out.append({"confirm_id": str(ask.get("confirm_id", "")), "summary": summary})
    return out


class Bridge:
    """Holds the pairing and turns page requests into control calls."""

    def __init__(self, brain_port: int, pairing: Pairing) -> None:
        self.brain_port = brain_port
        self.pairing = pairing

    def call(self, op: str, **args: Any) -> Any:
        return asyncio.run(control.call(self.brain_port, op, **args))

    # ------------------------------------------------------------- the surface
    def state(self) -> dict[str, Any]:
        seen = self.call("observe")
        if not isinstance(seen, dict):
            raise control.ControlError("the brain sent no state")
        return {
            "label": str(seen.get("label", "")),
            "mode": str(seen.get("mode", "")),
            "seq": int(seen.get("seq") or 0),
            "tasks": _tasks(seen.get("tasks")),
            "asks": _asks(seen.get("confirms")),
        }
    def screen(self) -> bytes:
        import base64

        seen = self.call("observe")
        b64 = str((seen or {}).get("jpeg") or "")
        if not b64:
            raise control.ControlError("no screen frame yet")
        return base64.b64decode(b64)

    def say(self, text: str) -> Any:
        return self.call("run_task", text=text)

    def answer(self, confirm_id: str, approved: bool) -> Any:
        return self.call("confirm.reply", confirm_id=confirm_id, approved=approved)


def handler_for(bridge: Bridge, pairing: Pairing) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "drishti-phone/1"
        protocol_version = "HTTP/1.1"

        # ---------------------------------------------------------- plumbing
        def log_message(self, fmt: str, *args: Any) -> None:
            # The phone polls once a second; a request log would be the whole file.
            return

        def _send(self, code: int, body: bytes, ctype: str, extra: dict[str, str] | None = None) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, payload: dict[str, Any], extra: dict[str, str] | None = None) -> None:
            self._send(code, json.dumps(payload).encode(), "application/json", extra)

        def _authed(self) -> bool:
            raw = self.headers.get("Cookie") or ""
            for part in raw.split(";"):
                name, _, value = part.strip().partition("=")
                if name == COOKIE and hmac.compare_digest(value, pairing.token):
                    return True
            return False

        def _body(self) -> dict[str, Any]:
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return {}
            if length <= 0 or length > MAX_BODY:
                return {}
            try:
                parsed = json.loads(self.rfile.read(length))
            except ValueError:
                return {}
            return parsed if isinstance(parsed, dict) else {}

        # ------------------------------------------------------------ routes
        def do_GET(self) -> None:  # noqa: N802 - the name http.server calls
            path = urlsplit(self.path).path
            if path in ("/", "/index.html"):
                self._send(HTTPStatus.OK, PAGE.encode(), "text/html; charset=utf-8")
                return
            if path == "/api/state":
                if not self._authed():
                    self._json(HTTPStatus.UNAUTHORIZED, {"error": "pair this phone first"})
                    return
                try:
                    payload = bridge.state()
                    payload["where"] = self.headers.get("Host", "")
                    self._json(HTTPStatus.OK, payload)
                except control.ControlError as exc:
                    self._json(HTTPStatus.OK, {"label": "", "mode": "", "seq": 0, "tasks": [], "note": str(exc), "bad": True})
                return
            if path == "/api/screen":
                if not self._authed():
                    self._json(HTTPStatus.UNAUTHORIZED, {"error": "pair this phone first"})
                    return
                try:
                    self._send(HTTPStatus.OK, bridge.screen(), "image/jpeg")
                except control.ControlError as exc:
                    self._json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": str(exc)})
                return
            self._json(HTTPStatus.NOT_FOUND, {"error": "no such page"})

        def do_POST(self) -> None:  # noqa: N802
            path = urlsplit(self.path).path
            if path == "/api/pair":
                body = self._body()
                if pairing.locked():
                    self._json(HTTPStatus.TOO_MANY_REQUESTS, {"error": "too many wrong codes; wait a minute"})
                    return
                if not pairing.try_pair(str(body.get("code", ""))):
                    self._json(HTTPStatus.FORBIDDEN, {"error": "that code is not the one on the PC"})
                    return
                cookie = f"{COOKIE}={pairing.token}; Path=/; HttpOnly; SameSite=Strict; Max-Age=43200"
                self._json(HTTPStatus.OK, {"paired": True}, {"Set-Cookie": cookie})
                return
            if not self._authed():
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "pair this phone first"})
                return
            if path == "/api/say":
                text = str(self._body().get("text", "")).strip()
                if not text:
                    self._json(HTTPStatus.BAD_REQUEST, {"error": "say what the PC should do"})
                    return
                try:
                    answer = bridge.say(text[:1000])
                except control.ControlError as exc:
                    self._json(HTTPStatus.OK, {"accepted": False, "error": str(exc)})
                    return
                self._json(HTTPStatus.OK, {"accepted": True, "task": answer})
                return
            if path == "/api/confirm":
                body = self._body()
                confirm_id = str(body.get("confirm_id", ""))
                if not confirm_id:
                    self._json(HTTPStatus.BAD_REQUEST, {"error": "which confirmation?"})
                    return
                try:
                    answer = bridge.answer(confirm_id, bool(body.get("approved")))
                except control.ControlError as exc:
                    self._json(HTTPStatus.OK, {"answered": False, "error": str(exc)})
                    return
                self._json(HTTPStatus.OK, {"answered": True, "answer": answer})
                return
            if path == "/api/stop":
                try:
                    bridge.call("stop")
                except control.ControlError as exc:
                    self._json(HTTPStatus.OK, {"stopped": False, "error": str(exc)})
                    return
                self._json(HTTPStatus.OK, {"stopped": True})
                return
            self._json(HTTPStatus.NOT_FOUND, {"error": "no such page"})

    return Handler


def lan_address() -> str:
    """The address another device on this network can use, not the loopback one."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))  # no packet is sent; this picks the route
            return str(s.getsockname()[0])
    except OSError:
        return "127.0.0.1"


def start(brain_port: int = 8765, host: str = "0.0.0.0", port: int = 8787, code: str | None = None) -> tuple[ThreadingHTTPServer, Pairing]:
    pairing = Pairing(code)
    bridge = Bridge(brain_port, pairing)
    server = ThreadingHTTPServer((host, port), handler_for(bridge, pairing))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, name="drishti-phone", daemon=True).start()
    return server, pairing


def qr_lines(text: str) -> list[str]:
    """A scannable code in the console when a QR library happens to be installed.

    Optional on purpose: the URL is printed either way, and a phone server that
    refuses to start because one nice-to-have is missing is worse than one that
    prints two lines.
    """
    try:
        # By name, so a machine without it needs no ignore comment and a machine with
        # untyped stubs needs none either: the import is optional either way.
        qrcode = importlib.import_module("qrcode")
    except Exception:
        return []
    try:
        qr = qrcode.QRCode(border=1)
        qr.add_data(text)
        qr.print_ascii(invert=True)
        return []
    except Exception:
        return []
