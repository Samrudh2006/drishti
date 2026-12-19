"""Wait for a test brain to be ready, by its port rather than by its log line.

Five test files spawn `drishti serve --port 0` and then connect to it. Each of them
waited for the "listening" line in the log, which says the brain meant to listen, not
that the socket accepts connections. Three tests failed in one full run and passed in
the next and in isolation for that reason: the client's connect lost the race.

`ready_url` keeps the log read, because the port is only in the line, and then polls a
TCP connect before anyone tries to use the address.
"""

from __future__ import annotations

import json
import re
import socket
import sys
import time
from pathlib import Path

LISTENING = re.compile(r"listening on ws://127\.0\.0\.1:(\d+)")


def ready_url(log: Path, seconds: float = 45.0) -> str | None:
    """The brain's address, once its port really accepts a connection."""
    deadline = time.monotonic() + seconds
    port: int | None = None
    while time.monotonic() < deadline:
        text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
        if port is None:
            if found := LISTENING.search(text):
                port = int(found.group(1))
        if port is not None:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                    return f"ws://127.0.0.1:{port}/v1/session"
            except OSError:
                pass
        time.sleep(0.02)
    return None


_BUILTIN_TARGETS = {"Notepad": "notepad.exe", "Calculator": "calc.exe", "Paint": "mspaint.exe"}


def cache_without_installed_apps(data_dir: Path) -> None:
    """Pin the app inventory for protocol tests so the built-in resolver is deterministic.

    These tests exercise the real client, resolver and task queue, not the set of apps
    installed on this GitHub image. Scanning the real tree and the effects of a slow
    index build have separate tests in test_launcher and test_open_answers_while_the_index_builds.
    """
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "apps.json").write_text(json.dumps({"built_at": time.time(), "entries": []}), encoding="utf-8")


def builtin_open_line(name: str) -> str:
    """The expected wire target when the test brain has no installed-app overrides."""
    target = _BUILTIN_TARGETS[name] if sys.platform == "win32" else name
    return f'open "{target}"'
