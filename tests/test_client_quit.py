"""Dismissing the panel stops what the client started.

The window procedure cannot unwind a `finally`: it runs on the window's own thread and
the only way out is `os._exit`. So the stops are registered and called from the exit
path, and this proves the order and that the brain is among them - before, dismissing
the panel left `drishti.exe serve` running and the next launch silently reused it.
"""

from __future__ import annotations

import pytest


def test_dismissing_stops_the_brain_before_the_client_exits(monkeypatch) -> None:
    from drishti.client import __main__ as entry

    stopped: list[str] = []
    entry._STOPPERS.clear()
    entry._register_stopper(lambda: stopped.append("brain"))

    def leave(code: int) -> None:
        raise SystemExit(code)

    monkeypatch.setattr(entry.os, "_exit", leave)

    class Icon:
        def close(self) -> None:
            stopped.append("icon")

    with pytest.raises(SystemExit):
        entry._dismissed(Icon(), hook=None)

    assert stopped == ["brain", "icon"], stopped
    assert entry._STOPPERS == [], "the stoppers should not survive the exit they served"
