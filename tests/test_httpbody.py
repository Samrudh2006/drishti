"""What a server does with a request body it is not going to use.

The fault these hold: on Windows, closing a connection that still has unread input sends a
reset, and the reset can discard the reply. So the body is read or discarded first, and a
body that never arrives does not hold the reply back.
"""

from __future__ import annotations

import socket
import threading
import time
from typing import Any

import pytest

from drishti.httpbody import DRAIN_CAP, MAX_BODY, drain_body, read_body


class _Handler:
    """The part of a BaseHTTPRequestHandler these functions touch."""

    def __init__(self, sock: socket.socket, headers: dict[str, str]) -> None:
        self.connection = sock
        self.rfile = sock.makefile("rb")
        self.headers: Any = headers

    def close(self) -> None:
        self.rfile.close()
        self.connection.close()


@pytest.fixture
def pair():
    server, client = socket.socketpair()
    client.settimeout(2)
    server.settimeout(2)
    yield server, client
    client.close()
    server.close()


def test_drain_body_removes_the_body_from_the_socket(pair):
    server, client = pair
    client.sendall(b"hello!")
    handler = _Handler(server, {"Content-Length": "5"})
    assert drain_body(handler) is True
    # Five of the six bytes are gone: the one left is the one the drain did not claim.
    assert handler.rfile.read(1) == b"!"


def test_drain_body_gives_up_on_a_body_that_never_comes(pair):
    server, _client = pair
    handler = _Handler(server, {"Content-Length": "1000", "Expect": "100-continue"})
    started = time.monotonic()
    assert drain_body(handler) is False
    assert time.monotonic() - started < 1.0


def test_drain_body_refuses_a_body_over_the_cap(pair):
    server, _client = pair
    handler = _Handler(server, {"Content-Length": str(DRAIN_CAP + 1)})
    started = time.monotonic()
    assert drain_body(handler) is False
    assert time.monotonic() - started < 0.1


def test_read_body_returns_the_body_once(pair):
    server, client = pair
    client.sendall(b'{"a": 1}')
    handler = _Handler(server, {"Content-Length": "8"})
    assert read_body(handler) == b'{"a": 1}'
    assert read_body(handler) == b""
    assert drain_body(handler) is True


def test_read_body_leaves_an_oversize_body_for_the_drain(pair):
    server, client = pair
    body = b"x" * (MAX_BODY + 10)
    # Sent from its own thread: a socketpair's buffer is smaller than this body on macOS,
    # so `sendall` on the main thread waits for the reader this test has not reached yet.
    sender = threading.Thread(target=client.sendall, args=(body,))
    sender.start()
    handler = _Handler(server, {"Content-Length": str(len(body))})
    assert read_body(handler) == b""
    assert drain_body(handler) is True
    sender.join(timeout=5)
    client.close()
    assert handler.rfile.read(1) == b""
