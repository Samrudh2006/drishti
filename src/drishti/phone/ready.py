"""Is anything actually listening on that port, and if not, what happened to it?

The phone run that failed did so with `ConnectionRefusedError 1225`: the brain
had said it was listening on 8765, the client dialled it, and the port refused
the connection. A message that only says "refused" leaves the person to guess
whether the brain crashed, never started, or started and bound something else.

So this module answers one question with one function, and its answer is always
one of three facts: the port accepted a connection (and how long that took), the
process is gone (and its exit code when there is one to read), or the process is
still running and nothing is listening (a bind that never completed).
"""

from __future__ import annotations

import socket
import time
from pathlib import Path
from typing import Callable

DEFAULT_TIMEOUT_S = 15.0


class BrainNotUp(RuntimeError):
    """Nothing is listening, and the sentence says which of the three cases it is."""


def port_accepts(host: str, port: int, timeout: float = 0.25) -> bool:
    """A real connect, not a look at a socket table: this is what the client does."""
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def read_exit_code(path: Path | str | None) -> int | None:
    """The exit code a supervisor wrote down, or None when it has not written one."""
    if path is None:
        return None
    try:
        text = Path(path).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    try:
        return int(text)
    except ValueError:
        return None


def wait_until_listening(
    host: str,
    port: int,
    timeout: float = DEFAULT_TIMEOUT_S,
    *,
    alive: Callable[[], bool] | None = None,
    exit_code: Callable[[], int | None] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    interval: float = 0.2,
) -> float:
    """Wait for `host:port` to accept a connection. Returns the seconds it took.

    `alive` and `exit_code` are how a caller that owns the process says what
    became of it; both are optional so a caller that owns nothing can still wait.
    Raises BrainNotUp with the most specific sentence it can support.
    """
    started = clock()
    deadline = started + float(timeout)
    while True:
        if port_accepts(host, port):
            return clock() - started
        gone = alive is not None and not alive()
        if gone:
            code = exit_code() if exit_code is not None else None
            if code is not None:
                raise BrainNotUp(f"the brain exited with code {code} before it listened on {host}:{port}")
            raise BrainNotUp(f"the brain is not running any more, and nothing listened on {host}:{port}")
        if clock() >= deadline:
            waited = clock() - started
            if alive is not None and alive():
                raise BrainNotUp(
                    f"nothing accepted a connection on {host}:{port} in {waited:.1f}s, and the process is still running"
                )
            raise BrainNotUp(f"nothing accepted a connection on {host}:{port} in {waited:.1f}s")
        sleep(min(interval, max(0.0, deadline - clock())))
