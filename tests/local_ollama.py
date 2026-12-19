"""A local model server for the tests that need one, and a session run against it.

The product's local lane is a real HTTP client speaking a real server's API. A test
that mocks `get_provider` proves the loop and not the lane, so these tests start a
server on loopback that answers Ollama's native endpoints (`/api/tags`,
`/api/chat`) and let the real adapter talk to it. Nothing here reaches the network:
the server binds 127.0.0.1, and `only_loopback` refuses every other connection.

The session itself is the real one, with the same seams `tests/test_session_harness.py`
replaces: a camera, a mouse and a decider that are not there. The provider factory is
left alone, so the real `OllamaProvider` is what answers.
"""

from __future__ import annotations

import asyncio
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from drishti.config import Config


class _Handler(BaseHTTPRequestHandler):
    """Ollama's two endpoints, enough of them for a planning turn."""

    protocol_version = "HTTP/1.1"

    def log_message(self, *args: Any) -> None:  # noqa: D401 - silence the default logger
        """Nothing to say: the test asserts on what was recorded, not on a log."""

    def _json(self, body: dict[str, Any], code: int = 200) -> None:
        raw = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802 - the name http.server calls
        server: FakeOllama = self.server.owner  # type: ignore[attr-defined]
        if self.path.rstrip("/").endswith("/api/tags"):
            self._json({"models": [{"name": name} for name in server.models]})
            return
        self._json({"error": "not found"}, 404)

    def do_POST(self) -> None:  # noqa: N802 - the name http.server calls
        server: FakeOllama = self.server.owner  # type: ignore[attr-defined]
        length = int(self.headers.get("content-length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}")
        server.requests.append(body)
        if not self.path.rstrip("/").endswith("/api/chat"):
            self._json({"error": "not found"}, 404)
            return
        reply = server.replies.pop(0) if len(server.replies) > 1 else server.replies[0]
        self.send_response(200)
        self.send_header("content-type", "application/x-ndjson")
        self.end_headers()
        for chunk in ({"message": {"content": reply}, "done": False}, {"done": True, "eval_count": 4}):
            self.wfile.write((json.dumps(chunk) + "\n").encode())
            self.wfile.flush()


class FakeOllama:
    """A loopback Ollama with one or more models pulled and a scripted reply.

    `requests` is every `/api/chat` body the adapter sent, so a test can assert the
    frame reached the model and which model was asked for. `replies` is one reply
    per turn; the last one repeats, so a two-turn run is written as two strings and a
    one-turn run as one.
    """

    def __init__(self, models: tuple[str, ...] = ("qwen3-vl:2b",), replies: tuple[str, ...] = ("",)) -> None:
        self.models = list(models)
        self.replies = list(replies) or [""]
        self.requests: list[dict[str, Any]] = []
        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._httpd.owner = self  # type: ignore[attr-defined]
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    def __enter__(self) -> FakeOllama:
        self._thread.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=5)

    @property
    def port(self) -> int:
        return int(self._httpd.server_address[1])

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    def images_sent(self) -> int:
        """How many frames reached the model across every request."""
        return sum(len((request.get("messages") or [{}])[-1].get("images") or []) for request in self.requests)

    def models_asked(self) -> list[str]:
        return [str(request.get("model") or "") for request in self.requests]


def only_loopback(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Refuse every outbound connection that is not to this machine.

    A test that says "no network" has to be able to fail when something reaches for
    it, otherwise it is a test of a setting nobody enforced. The blocked addresses
    are returned so a test can say what tried.
    """
    real = socket.socket.connect
    blocked: list[str] = []

    def guard(sock: socket.socket, address: Any) -> Any:
        host = address[0] if isinstance(address, tuple) else str(address)
        if host not in ("127.0.0.1", "::1", "localhost", "0.0.0.0", ""):
            blocked.append(str(host))
            raise OSError(f"offline test: blocked a connection to {host}")
        return real(sock, address)

    monkeypatch.setattr(socket.socket, "connect", guard)
    return blocked


def config_for(server: FakeOllama, **fields: Any) -> Config:
    """A config whose ollama base URL is this fake server."""
    cfg = Config()
    cfg.base_urls["ollama"] = server.base_url
    for name, value in fields.items():
        setattr(cfg, name, value)
    return cfg


def run_session(cfg: Config, monkeypatch: pytest.MonkeyPatch, argv: list[str]) -> int:
    """One real `drishti run` against `cfg`, with a fake camera, mouse and decider.

    The provider factory is restored after `session_fakes` replaced it, so the real
    `OllamaProvider` is built from the config's own base URL.
    """
    import drishti.brain as brain_pkg
    import drishti.engine.provider as provider_pkg
    from drishti import cli
    from tests.test_session_harness import REAL_BRAIN, args_for, session_fakes

    real_get_provider = provider_pkg.get_provider
    session_fakes(monkeypatch)
    monkeypatch.setattr(provider_pkg, "get_provider", real_get_provider)
    monkeypatch.setattr(brain_pkg, "Brain", REAL_BRAIN)
    monkeypatch.setattr(cli, "_config_from_args", lambda args: cfg)
    return asyncio.run(cli._run_async(args_for(argv), cfg))
