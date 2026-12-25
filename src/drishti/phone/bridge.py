"""The phone server: a page, a code shown on the phone, and the brain's own control channel.

What it is not: a second brain or a second way to act. The normal phone server
is for the local network; tunnel mode uses a separate authenticated listener. Every request the page makes ends up as one
control call on the session the person's own client is already attached to, so
the safety gate, the mode and the confirmation path are the ones that were there
before the phone existed.

Pairing runs in the direction that keeps the code off the network. The phone is
shown six digits; the only thing that can answer them is the consent page on
this PC, reached at 127.0.0.1, and only from the same origin. Nothing behind the
page is served without the cookie that answer buys.
"""

from __future__ import annotations

import asyncio
import importlib
import hmac
import json
import secrets
import socket
import threading
import time
from dataclasses import dataclass, field
from html import escape
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from drishti.phone import consent, control
from drishti.phone.page import CONSENT, PAGE

COOKIE = "drishti_phone"
MAX_TASKS = 8
MAX_BODY = 8 << 10


class Pairing:
    """Which phones have been let in, one cookie each, and the codes in play.

    Per phone, not per server. A single token handed to whatever device asked
    next would mean that the first phone to be let in lets in every other phone
    on the network, which is the hole the code exists to close: the answer is
    about the device that asked, so the cookie is too.
    """

    def __init__(self, code: str | None = None) -> None:
        self.desk = consent.ConsentDesk(code=code)
        self.lock = threading.RLock()
        # ask_id -> the cookie that ask was given when the PC answered it.
        self.tokens: dict[str, str] = {}
        # ask_id -> what to call that phone, for the sentence the PC shows back.
        self.admitted: dict[str, str] = {}

    @property
    def paired(self) -> bool:
        return bool(self.tokens)

    def admit(self, ask: consent.Ask) -> str:
        """A person at the PC answered this code: this phone is in, and gets its own cookie."""
        token = secrets.token_urlsafe(24)
        self.tokens[ask.ask_id] = token
        self.admitted[ask.ask_id] = ask.label
        return token

    def token_for(self, ask_id: str | None) -> str | None:
        return self.tokens.get(ask_id or "")

    def revoke(self) -> None:
        """Un-pair for real: every cookie stops working and a new code has to be answered."""
        self.tokens.clear()
        self.admitted.clear()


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
            "paused": bool(seen.get("paused")),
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


@dataclass
class RemotePairing:
    # The two servers share state, never their accepted routes. These credentials
    # are kept in memory and shown only on the laptop's pairing screen.
    password: str = field(repr=False)
    invite: str = field(repr=False)
    consent_port: int
    url: str = ""
    ready: bool = False


_BOOTSTRAP_COOKIE = "__Host-drishti_invite"


def handler_for(
    bridge: Bridge, pairing: Pairing, *, remote: RemotePairing | None = None, desktop: bool = False
) -> type[BaseHTTPRequestHandler]:
    public = remote is not None and not desktop
    phone_cookie = f"__Host-{COOKIE}" if public else COOKIE
    ask_cookie = f"__Host-{consent.ASK_COOKIE}" if public else consent.ASK_COOKIE

    class Handler(BaseHTTPRequestHandler):
        server_version = "drishti-phone/1"
        protocol_version = "HTTP/1.1"

        # The request body is read once and kept, so a route can drain it before it
        # answers and another can still parse it.
        _raw_cache: bytes | None = None

        # ---------------------------------------------------------- plumbing
        def parse_request(self) -> bool:
            if not super().parse_request():
                return False
            if remote is None:
                return True  # existing LAN listener
            self.close_connection = True
            # Match the same parsed path as the handlers. An absolute-form or
            # malformed target must not turn into a different route on dispatch.
            try:
                path = urlsplit(self.path).path if self.path.startswith("/") else ""
            except ValueError:
                path = ""
            if desktop:
                # Inspect this listener's own socket and hostname, never a
                # proxy header. The public listener cannot run these routes.
                if (
                    not consent.is_loopback(self._peer())
                    or len(self.headers.get_all("Host") or []) != 1
                    or not self._is_this_pc()
                ):
                    self._text(HTTPStatus.FORBIDDEN, "open this page on the PC itself")
                    return False
                if (self.command, path) not in {("GET", "/consent"), ("POST", "/api/consent")}:
                    self._text(HTTPStatus.NOT_FOUND, "no such page")
                    return False
                return True
            valid_host = remote.url and self.headers.get_all("Host") == [urlsplit(remote.url).netloc]
            paired = bool(valid_host and self._authed())
            page = self.command == "GET" and path in ("/", "/index.html")
            ask = self.command == "POST" and path == "/api/ask"
            invited = bool(valid_host and (page or ask) and self._invited(remote))
            if not paired and not invited:
                # This is before dispatch, including unknown methods/routes and
                # upgrade requests. Do not open a session or serve an asset.
                extra = {"WWW-Authenticate": 'Basic realm="Drishti phone"'} if page and valid_host else None
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "pair this phone first"}, extra)
                return False
            if not path or path in ("/consent", "/api/consent") or self.headers.get("Upgrade") is not None:
                self._text(HTTPStatus.NOT_FOUND, "no such page")
                return False
            if self.command not in ("GET", "POST"):
                self._text(HTTPStatus.METHOD_NOT_ALLOWED, "method not allowed")
                return False
            if self.command == "POST" and self.headers.get_all("Origin") != [remote.url]:
                self._text(HTTPStatus.FORBIDDEN, "open the phone page directly")
                return False
            return True

        def handle_expect_100(self) -> bool:
            # A public request gets no interim acceptance before the auth gate.
            # Phone browsers send their request bodies without an Expect handshake.
            return super().handle_expect_100() if remote is None else True

        def _invited(self, settings: RemotePairing) -> bool:
            import base64

            auth = self.headers.get_all("Authorization")
            expect = "Basic " + base64.b64encode(f"drishti:{settings.password}".encode()).decode("ascii")
            if auth and len(auth) == 1 and auth[0].isascii() and hmac.compare_digest(auth[0], expect):
                return True
            cookie = self._cookie(_BOOTSTRAP_COOKIE) or ""
            return cookie.isascii() and hmac.compare_digest(cookie, settings.invite)

        def _set_cookie(self, name: str, value: str) -> str:
            security = "; Secure" if public else ""
            return f"{name}={value}; Path=/; HttpOnly; SameSite=Strict; Max-Age=43200{security}"

        def log_message(self, fmt: str, *args: Any) -> None:
            # The phone polls once a second; a request log would be the whole file.
            return

        def _send(self, code: int, body: bytes, ctype: str, extra: dict[str, str] | None = None) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            # The local consent form needs its same-origin POST to carry Origin.
            self.send_header("Referrer-Policy", "same-origin" if desktop else "no-referrer")
            if remote is not None:
                self.send_header("Connection", "close")
            # The page is never framed, so a page on another host cannot put this
            # one inside itself and collect a code meant for the phone.
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, code: int, payload: dict[str, Any], extra: dict[str, str] | None = None) -> None:
            self._send(code, json.dumps(payload).encode(), "application/json", extra)

        def _text(self, code: int, words: str) -> None:
            self._send(code, words.encode(), "text/plain; charset=utf-8")

        def _cookie(self, name: str) -> str | None:
            raw = self.headers.get("Cookie") or ""
            for part in raw.split(";"):
                key, _, value = part.strip().partition("=")
                if key == name:
                    return value
            return None

        def _authed(self) -> bool:
            token = self._cookie(phone_cookie)
            if not token:
                return False
            if not token.isascii():
                return False
            with pairing.lock:
                return any(hmac.compare_digest(token, known) for known in pairing.tokens.values())

        def _raw_body(self) -> bytes:
            if self._raw_cache is not None:
                return self._raw_cache
            self._raw_cache = self._read_raw_body()
            return self._raw_cache

        def _read_raw_body(self) -> bytes:
            if remote is not None and (
                self.headers.get("Expect") is not None
                or self.headers.get("Transfer-Encoding") is not None
                or len(self.headers.get_all("Content-Length") or []) != 1
            ):
                return b""
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return b""
            if length <= 0 or length > MAX_BODY:
                return b""
            return self.rfile.read(length)

        def _body(self, raw: bytes | None = None) -> dict[str, Any]:
            raw = self._raw_body() if raw is None else raw
            ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if ctype == "application/x-www-form-urlencoded":
                return {k: v for k, v in parse_qsl(raw.decode("utf-8", "replace"))}
            try:
                parsed = json.loads(raw)
            except ValueError:
                return {}
            return parsed if isinstance(parsed, dict) else {}

        def _peer(self) -> str:
            return str(self.client_address[0]) if self.client_address else ""

        def _port(self) -> int:
            address = self.server.server_address
            if not isinstance(address, tuple):
                raise RuntimeError(f"the server's address is not a socket address: {address!r}")
            return int(address[1])

        def _consent_address(self) -> str:
            port = remote.consent_port if remote is not None else self._port()
            return f"127.0.0.1:{port}/consent"

        def _is_this_pc(self) -> bool:
            host = (self.headers.get("Host") or "").strip()
            return host in (f"127.0.0.1:{self._port()}", f"localhost:{self._port()}", f"[::1]:{self._port()}")

        # ------------------------------------------------------------ routes
        def do_GET(self) -> None:  # noqa: N802 - the name http.server calls
            split = urlsplit(self.path)
            path = split.path
            if path in ("/", "/index.html"):
                extra = None
                if public and remote is not None and not self._authed():
                    extra = {"Set-Cookie": self._set_cookie(_BOOTSTRAP_COOKIE, remote.invite)}
                self._send(HTTPStatus.OK, PAGE.encode(), "text/html; charset=utf-8", extra)
                return
            if path == "/consent":
                if "code" in dict(parse_qsl(split.query)):
                    # A code in a link is a code that travelled: a chat message, a
                    # bookmark, a history entry. It is answered by hand or not at all.
                    self._text(HTTPStatus.BAD_REQUEST, "the pairing code is typed on this PC, never carried in a link")
                    return
                if not consent.is_loopback(self._peer()) or not self._is_this_pc():
                    self._text(HTTPStatus.FORBIDDEN, "the consent page is served to this PC itself, not to another machine")
                    return
                page = CONSENT
                if desktop and remote is not None:
                    details = "<p>Waiting for Cloudflare to connect. Refresh this page in a moment.</p>"
                    if remote.ready and remote.url:
                        details = (
                            f'<p>Open this address on your phone: <a href="{escape(remote.url)}" rel="noreferrer">{escape(remote.url)}</a>.</p>'
                            f'<p>Sign in as <b>drishti</b> with this temporary password:<br>'
                            f'<code style="overflow-wrap:anywhere">{escape(remote.password)}</code>.</p>'
                            '<p>Then type the six digits from the phone below. Keep the password private.</p>'
                        )
                    page = page.replace("<form ", details + "<form ", 1)
                self._send(HTTPStatus.OK, page.encode(), "text/html; charset=utf-8")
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
            # Read the body before answering, whatever the route does with it. A POST
            # whose body is never read leaves those bytes in the socket, and this server
            # speaks HTTP/1.1, so the next request on the connection is parsed on top of
            # them - and closing the socket on top of them resets the connection under
            # the client. On Windows that reset is what a phone saw as
            # "ConnectionAbortedError: [WinError 10053] ... on /api/revoke".
            self._raw_body()
            if path == "/api/ask":
                self._ask()
                return
            if path == "/api/consent":
                self._consent()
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
                # Stop is the run in flight. It is not Pause, and it is not Revoke.
                try:
                    bridge.call("stop")
                except control.ControlError as exc:
                    self._json(HTTPStatus.OK, {"stopped": False, "error": str(exc)})
                    return
                self._json(HTTPStatus.OK, {"stopped": True})
                return
            if path == "/api/pause":
                try:
                    answer = bridge.call("pause", reason="paused from the phone")
                except control.ControlError as exc:
                    self._json(HTTPStatus.OK, {"paused": False, "error": str(exc)})
                    return
                self._json(HTTPStatus.OK, {"paused": True, "answer": answer})
                return
            if path == "/api/resume":
                try:
                    answer = bridge.call("resume")
                except control.ControlError as exc:
                    self._json(HTTPStatus.OK, {"paused": True, "error": str(exc)})
                    return
                self._json(HTTPStatus.OK, {"paused": False, "answer": answer})
                return
            if path == "/api/revoke":
                # Un-pair for real: the brain drops the drive consent, and this
                # server rotates the cookie, so the phone in your hand stops being
                # a way in on its very next request.
                answer, error = None, ""
                try:
                    answer = bridge.call("revoke_all")
                except control.ControlError as exc:
                    error = str(exc)
                with pairing.lock:
                    pairing.revoke()
                self._json(HTTPStatus.OK, {"revoked": True, "brain": answer, "error": error})
                return
            self._json(HTTPStatus.NOT_FOUND, {"error": "no such page"})

        # ------------------------------------------------------- the two doors
        def _ask(self) -> None:
            """The phone asks to be let in, and is shown the code it must get typed."""
            body = self._body()
            label = str(body.get("label") or f"a phone on {self._peer()}")[:60]
            # The cookie belongs to the ask that was answered, not to the server:
            # a phone that was never answered gets a code, not a way in.
            with pairing.lock:
                ask_id = self._cookie(ask_cookie)
                mine = pairing.token_for(ask_id)
                ask = pairing.desk.look(ask_id)
                if mine is None and (ask is None or ask.label != label):
                    # Never turn an arbitrary cookie supplied by the phone into a new ask ID.
                    ask = pairing.desk.ask(label=label, ask_id=ask.ask_id if ask is not None else None)
            if mine is not None:
                self._json(
                    HTTPStatus.OK,
                    {"state": "paired", "code": "", "consent": self._consent_address()},
                    {"Set-Cookie": self._set_cookie(phone_cookie, mine)},
                )
                return
            assert ask is not None
            extra = {"Set-Cookie": self._set_cookie(ask_cookie, ask.ask_id)}
            self._json(
                HTTPStatus.OK,
                {
                    "state": "waiting",
                    "code": ask.code,
                    "consent": self._consent_address(),
                    "expires_in": max(0, int(pairing.desk.ttl_s - (time.monotonic() - ask.created_at))),
                },
                extra,
            )

        def _consent(self) -> None:
            """The person at the PC answers the code. The only door into the page."""
            raw = self._raw_body()
            body = self._body(raw)
            allowed, why = consent.may_answer(
                self._peer(),
                self.headers.get("Origin"),
                self.headers.get("Host") or "",
                "http",
                fetch_site=self.headers.get("Sec-Fetch-Site"),
                referer=self.headers.get("Referer"),
            )
            if not allowed:
                self._text(HTTPStatus.FORBIDDEN, why)
                return
            code = str(body.get("code", "")).strip()
            with pairing.lock:
                locked = pairing.desk.locked()
                ask = pairing.desk.approve(code) if not locked and code.isascii() else None
                if ask is not None:
                    pairing.admit(ask)
            if locked:
                self._text(HTTPStatus.TOO_MANY_REQUESTS, "too many wrong codes; wait a minute and try again")
                return
            if ask is None:
                self._text(HTTPStatus.FORBIDDEN, "that code is not the one on the phone")
                return
            # The browser gets a sentence it can read; the proof script asks for JSON.
            if "json" in (self.headers.get("Accept") or ""):
                self._json(HTTPStatus.OK, {"approved": True, "for": ask.label})
                return
            self._send(
                HTTPStatus.OK,
                f"<!doctype html><meta charset=utf-8><title>Paired</title>"
                f"<body style='font:16px system-ui;padding:2rem'><h1>This phone is in</h1>"
                f"<p>{escape(ask.label)} was let in. You can close this tab.</p>".encode(),
                "text/html; charset=utf-8",
            )

    return Handler


def lan_address() -> str:
    """The address another device on this network can use, not the loopback one."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))  # no packet is sent; this picks the route
            return str(s.getsockname()[0])
    except OSError:
        return "127.0.0.1"


class PhoneServer(ThreadingHTTPServer):
    """One owner for the listening loop; callers stop it, they do not serve it again."""

    daemon_threads = True

    def __init__(self, address: tuple[str, int], handler: type[BaseHTTPRequestHandler]) -> None:
        super().__init__(address, handler)
        self._listener = threading.Thread(target=self.serve_forever, name="drishti-phone", daemon=True)
        try:
            self._listener.start()
        except BaseException:
            self.server_close()
            raise

    def shutdown(self) -> None:
        super().shutdown()
        self._listener.join()


def start(brain_port: int = 8765, host: str = "0.0.0.0", port: int = 8787, code: str | None = None) -> tuple[ThreadingHTTPServer, Pairing]:
    pairing = Pairing(code)
    bridge = Bridge(brain_port, pairing)
    return PhoneServer((host, port), handler_for(bridge, pairing)), pairing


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
