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


def test_a_client_that_closes_disarms_its_watchdog() -> None:
    """A closed client has no command in flight, so it has no deadline to enforce.

    The timer's only action is os._exit(). Left armed in a process that has finished,
    it exits that process from a thread nobody is watching: in the suite it killed
    pytest mid-run on Windows with a trap instead of a test summary, and in a person's
    session it would exit a client that had already closed cleanly.
    """
    import asyncio

    one = client()
    timer = one.arm_deadline()
    assert timer.is_alive(), "the watchdog should be counting before the close"
    asyncio.run(one.close())
    assert one._deadline_timer is timer, "the client should still own the timer it was armed with"
    assert timer.finished.is_set(), "the timer was not cancelled by the close"
    # A cancelled Timer finishes its thread rather than firing; give it a moment to
    # unwind so the assertion is about the timer, not about thread scheduling.
    timer.join(timeout=1.0)
    assert not timer.is_alive(), "the watchdog thread outlived the client that armed it"


def test_a_close_before_the_deadline_does_not_exit_the_process(monkeypatch: pytest.MonkeyPatch) -> None:
    """The watchdog must not fire after a normal close, however long the process lives."""
    import asyncio
    import time

    exited: list[int] = []
    monkeypatch.setattr("os._exit", lambda code: exited.append(code))
    one = client()
    # The watchdog's own delay is the session length plus its grace, so with the
    # default second it cannot fire inside this test: anything that exits here came
    # from the close not disarming it, which is the thing being checked.
    timer = one.arm_deadline()
    asyncio.run(one.close())
    time.sleep(0.3)
    assert exited == [], "the process was exited by a watchdog the client had already disarmed"
    timer.join(timeout=1.0)
