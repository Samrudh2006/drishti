"""Read what a request carried, before the reply closes the connection.

Every local HTTP server in this tree closes the connection after a reply - one request per
connection, which is what keeps a handler thread from sitting on a socket nothing closes.
That has a consequence on Windows that cost three separate red shards in one evening:
closing a socket with unread input makes Windows send a reset, and the reset can throw
away the reply the client was waiting for. The client then sees
`ConnectionAbortedError: [WinError 10053]` where the server had answered 400, 404 or 200.

Measured three times on 24 December 2026, each on a different server and each on a request
that was refused before its body was read:

* `client/setup.py`, the setup page's `api/say` with a body that is not JSON;
* the same server, a POST refused at the gate for a wrong token;
* `studio.py`, `test_win_builtin_mapping_window_config_and_transcribe`.

So the read comes first and always, and the decision about the body comes after it. This
module is the one place that does it, so the next server added here does not have to
rediscover the fault.
"""

from __future__ import annotations

from typing import Any

# What a server is willing to hold in memory for a body it will actually use.
MAX_BODY = 8 << 10

# What it is willing to throw away so the connection can close cleanly. A drain discards
# in chunks, so this bounds the time spent, not the memory.
DRAIN_CAP = 1 << 20

_CHUNK = 64 << 10

# A body the client never sent must not hold the reply back. The client that is waiting
# for a `100 Continue` this server declined to send will not send one, and the refusal has
# to reach it anyway (tests/test_phone_tunnel.py holds that case).
DRAIN_SECONDS = 0.25


def _declared_length(handler: Any) -> int:
    try:
        return int(handler.headers.get("Content-Length") or 0)
    except (TypeError, ValueError):
        return 0


def _consume(handler: Any, length: int, *, seconds: float | None, keep: bool) -> tuple[bytes, bool]:
    """Read `length` bytes, returning what was kept and whether all of it arrived."""
    sock = getattr(handler, "connection", None)
    previous: float | None = None
    if sock is not None and seconds is not None:
        previous = sock.gettimeout()
        sock.settimeout(seconds)
    chunks: list[bytes] = []
    remaining = length
    try:
        while remaining > 0:
            chunk: bytes = handler.rfile.read(min(remaining, _CHUNK))
            if not chunk:
                return b"".join(chunks), False
            remaining -= len(chunk)
            if keep:
                chunks.append(chunk)
        return b"".join(chunks), True
    except OSError:
        return b"".join(chunks), False
    finally:
        if sock is not None and seconds is not None:
            try:
                sock.settimeout(previous)
            except OSError:
                pass


def drain_body(handler: Any, *, cap: int = DRAIN_CAP, seconds: float = DRAIN_SECONDS) -> bool:
    """Throw away the request's body if it has not been read yet.

    Returns True when the body is gone from the socket, False when it could not be - too
    large to discard, or not there at all - in which case the caller must set
    `close_connection` and not keep the socket.

    A handler that reads its own body marks `_body_read = True`; this does nothing then.
    """
    if getattr(handler, "_body_read", False):
        return True
    handler._body_read = True
    length = _declared_length(handler)
    if length <= 0:
        return True
    if length > cap:
        return False
    _, done = _consume(handler, length, seconds=seconds, keep=False)
    return done


def read_body(handler: Any, *, limit: int = MAX_BODY) -> bytes:
    """The request's body, read once, or b"" when there is none or it is too large.

    A body over `limit` is left in the socket on purpose, so a later `drain_body` can
    discard it before the reply closes the connection.
    """
    if getattr(handler, "_body_read", False):
        return b""
    length = _declared_length(handler)
    if length <= 0:
        handler._body_read = True
        return b""
    if length > limit:
        return b""
    handler._body_read = True
    data, _ = _consume(handler, length, seconds=None, keep=True)
    return data
