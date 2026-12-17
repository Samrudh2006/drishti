"""Start the brain when nothing answers on loopback, and stop it on the way out.

The one-download product is two programs: the client a person double-clicks, and the
brain it talks to. Until now the brain had to be started in a terminal first, and
that is the step this removes. Nothing else changes: the client still talks to a
brain over the same protocol on the same address, and if a brain is already
listening there it is used and never touched.

What it will not do, on purpose:

- start a brain that is not in the same folder as this program, so a source checkout
  and a machine with a brain elsewhere keep the behaviour they had;
- start anything when the address is not loopback, because that is somebody else's
  brain and starting a local process would not help;
- hide a brain that fails to start. A spawn that exits or never listens is raised as
  an ordinary failure, and the client's own sentences report it.
"""

from __future__ import annotations

import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import IO, Any
from urllib.parse import urlparse

BRAIN = "drishti.exe"
# Where the brain sits in the same download: beside the client, or in the folder the
# spec builds for it (`dist/drishti/drishti.exe`), which is also how a release ships.
FOLDERS = (".", "drishti", "brain")

LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def address(url: str) -> tuple[str, int] | None:
    """The host and port a url points at, or None when it is not loopback."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if host not in LOOPBACK:
        return None
    port = parsed.port or (443 if parsed.scheme == "wss" else 80)
    return host, port


def listening(url: str, timeout: float = 0.5) -> bool:
    """Whether something already accepts a connection at that address."""
    target = address(url)
    if target is None:
        return False
    host, port = target
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def beside_client(executable: str | None = None) -> Path | None:
    """The brain that shipped in the same download, if this build has one.

    A frozen client knows where it is: `sys.executable`. A source run has no brain
    beside it, so it returns None and nothing is started - the source behaviour is
    unchanged, which is what the tests and every developer run depend on.
    """
    if not getattr(sys, "frozen", False) and executable is None:
        return None
    root = Path(executable or sys.executable).resolve().parent
    for folder in FOLDERS:
        candidate = root / BRAIN if folder == "." else root / folder / BRAIN
        if candidate.is_file():
            return candidate
    return None


class HostedBrain:
    """A brain this client started, and the promise to stop it."""

    def __init__(self, exe: Path, url: str, *, log: Path | None = None, start_timeout: float = 25.0) -> None:
        self.exe = exe
        self.url = url
        self.log = log
        self.start_timeout = start_timeout
        self.process: subprocess.Popen[bytes] | None = None

    def start(self) -> None:
        target = address(self.url)
        if target is None:
            raise ValueError(f"{self.url} is not a loopback address, so there is no brain here to start")
        _, port = target
        # A log file when the caller gave one, and nowhere otherwise. The two are
        # different types - a stream and an int - so they are kept apart rather than
        # handed to one variable.
        handle: IO[bytes] | None = None
        sink: Any = subprocess.DEVNULL
        if self.log is not None:
            handle = open(self.log, "ab")
            sink = handle
        try:
            self.process = subprocess.Popen(
                [str(self.exe), "serve", "--port", str(port)],
                stdin=subprocess.DEVNULL,
                stdout=sink,
                stderr=subprocess.STDOUT,
                # A windowed build must not flash a console for the process it starts.
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        finally:
            if handle is not None:
                handle.close()
        deadline = time.monotonic() + self.start_timeout
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError(f"the brain exited with status {self.process.returncode} before it listened on {port}")
            if listening(self.url, timeout=0.25):
                return
            time.sleep(0.25)
        raise TimeoutError(f"the brain did not listen on {port} within {self.start_timeout:g} s")

    def stop(self) -> None:
        """Stop what this client started, and nothing else."""
        if self.process is None:
            return
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
        self.process = None


def start_if_needed(url: str, *, executable: str | None = None, log: Path | None = None) -> HostedBrain | None:
    """Start the brain only when nothing answers and one is shipped beside this program.

    Returns the brain that was started, or None when the caller should simply connect:
    a brain is already listening, the address is not loopback, or this build has no
    brain in its folder.
    """
    if address(url) is None or listening(url):
        return None
    exe = beside_client(executable)
    if exe is None:
        return None
    brain = HostedBrain(exe, url, log=log)
    brain.start()
    return brain
