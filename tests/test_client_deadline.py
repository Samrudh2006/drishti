"""The client's watchdog has to end the process even with no console attached."""

from __future__ import annotations

import sys
from typing import Any

import pytest

from drishti.client.app import Client


def client() -> Client:
    return Client("ws://127.0.0.1:1/v1/session", mode="drive", platform="windows", seconds=1)


def test_the_watchdog_exits_when_there_is_no_console(monkeypatch: pytest.MonkeyPatch) -> None:
    """A windowed build has sys.stdout and sys.stderr set to None, and that is what
    stopped the exit: flushing None raised inside the timer thread and os._exit was
    never reached, so the packaged client outlived its deadline."""
    exited: list[int] = []
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    monkeypatch.setattr("os._exit", lambda code: exited.append(code))

    timer = client().arm_deadline()
    timer.cancel()
    # The timer's body, called directly: the same code path, without waiting.
    stop = timer.function  # type: ignore[attr-defined]
    stop()
    assert exited == [Client.EXIT_DEADLINE], exited


def test_the_watchdog_exits_when_a_stream_is_broken(monkeypatch: pytest.MonkeyPatch) -> None:
    """A closed or broken stream must not stop the exit either."""
    exited: list[int] = []

    class Broken:
        def write(self, *_: Any) -> int:
            raise OSError("the pipe is gone")

        def flush(self) -> None:
            raise OSError("the pipe is gone")

    monkeypatch.setattr(sys, "stdout", Broken())
    monkeypatch.setattr("os._exit", lambda code: exited.append(code))
    timer = client().arm_deadline()
    timer.cancel()
    stop = timer.function  # type: ignore[attr-defined]
    stop()
    assert exited == [Client.EXIT_DEADLINE], exited
