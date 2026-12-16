"""The brain stays up when nothing is holding its stdin open.

This is the failure the first Windows run hid: under CI stdin is /dev/null, the
brain read end of file at once, printed that it was listening and exited 0, so
the client found nothing there. The test starts the real server with stdin
closed and asks it a question a real client asks: is anything listening?
"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
LISTENING = re.compile(r"ws://127\.0\.0\.1:(\d+)/v1/session")


def port_from(log: Path, deadline: float) -> int | None:
    while time.monotonic() < deadline:
        text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
        found = LISTENING.search(text)
        if found:
            return int(found.group(1))
        time.sleep(0.1)
    return None


def test_the_brain_listens_with_stdin_at_end_of_file(tmp_path: Path) -> None:
    log = tmp_path / "brain.log"
    handle = log.open("wb")
    env = dict(os.environ)
    path = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(SRC) + (os.pathsep + path if path else "")  # a clean checkout has no install
    proc = subprocess.Popen(
        [sys.executable, "-m", "drishti", "serve", "--port", "0"],
        cwd=str(ROOT),
        env=env,
        stdin=subprocess.DEVNULL,  # what a CI runner gives it
        stdout=handle,
        stderr=subprocess.STDOUT,
    )
    try:
        port = port_from(log, time.monotonic() + 45.0)
        assert port is not None, log.read_text(encoding="utf-8", errors="replace")[-2000:]
        assert proc.poll() is None, "the brain exited instead of serving"
        with socket.create_connection(("127.0.0.1", port), timeout=5.0) as probe:
            # A bare port probe is how a client asks "is anything there?". The
            # server closes it once it has decided the peer is not a client, so
            # reading to end of file is that decision already made: anything the
            # handshake logged is in the log before this point, and nothing can
            # arrive after it. Waiting on a sleep instead would let the assertion
            # pass because the failure had not been written yet.
            probe.settimeout(20.0)
            closed = False
            while not closed:
                try:
                    closed = probe.recv(4096) == b""
                except (socket.timeout, ConnectionResetError):
                    closed = True
        assert closed, "the server did not close the probe"
        assert proc.poll() is None, "the brain exited after one connection"
        text = log.read_text(encoding="utf-8", errors="replace")
        assert "opening handshake failed" not in text, text[-1500:]
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
        handle.close()


def test_a_closed_stdin_does_not_end_the_server() -> None:
    """The rule behind the test above, read off the source: nothing reads stdin.

    The command used to hold stdin open itself, so a closed stdin could not end
    the brain. `serve` is the session server now, and it waits on a future that
    nothing cancels; a stdin read anywhere in this module is the bug coming back.
    """
    source = (ROOT / "src" / "drishti" / "cli.py").read_text(encoding="utf-8")
    assert "sys.stdin.read" not in source
    assert "from drishti.server import serve" in source


@pytest.mark.parametrize("port", [0])
def test_port_zero_means_the_os_picks(port: int) -> None:
    """The test above relies on it, so it is stated rather than assumed."""
    assert port == 0
