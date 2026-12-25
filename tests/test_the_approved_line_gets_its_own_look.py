"""The line a confirmation approved is judged on a look taken after the answer.

A person can take a minute to answer, and the screen they were looking at while they
decided is not the screen the line will act on. `confirmwire.ask` builds the question on
a frame and computes the point in that frame's space; the answer then arrives seconds
later. The rest of the action path already refuses a line whose picture is older than
the screen (`stale` in server/dispatch.py), but that guard cannot see this case: the
frame the question was built on is still the newest one the ring holds, so `latest is
frame` and nothing is stale.

So after a positive answer the sink waits for a picture taken after it, judges the line
on that picture, and refuses when no such picture arrives - never falling back to the
old frame. `LOOK_AFTER_ANSWER_S` is the whole wait, and it is short because the capture
is already running: this waits for the next frame, it does not ask for a slow one.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from drishti.server.dispatch import LOOK_AFTER_ANSWER_S, NO_LOOK_SINCE_THE_ANSWER, WireSink

from tests.test_sink_ours import FakeSession, cmd, frame


class WaitingRing:
    """A ring that hands out the frames it is given, and waits the way the real one does."""

    def __init__(self, frames: list[Any]) -> None:
        self.frames = frames

    def newest(self) -> Any:
        return self.frames[-1] if self.frames else None

    async def wait_for(self, predicate: Any, timeout: float) -> Any:
        deadline = time.monotonic() + timeout
        while True:
            for held in self.frames:
                if predicate(held):
                    return held
            if time.monotonic() >= deadline:
                return None
            await asyncio.sleep(0.02)


def a_session(frames: list[Any], answered_at: float | None) -> FakeSession:
    s = FakeSession()
    s.ring = WaitingRing(frames)  # type: ignore[assignment]
    s.answered_at = answered_at
    return s


def run(s: FakeSession) -> tuple[Any, float]:
    sink = WireSink(s)
    began = time.monotonic()
    result = asyncio.run(sink.execute(cmd("click", "click 100 60", x=100, y=60), s.ring.newest()))
    return result, time.monotonic() - began


def test_a_picture_taken_after_the_answer_is_what_the_line_is_judged_on() -> None:
    old = frame(t=0.0)
    looked_at_after = frame(t=100.5)
    s = a_session([old, looked_at_after], answered_at=100.0)
    result, _ = run(s)
    assert result.error is None, result.error
    assert s.requests, "the line never went out, and a fresh look had been taken"


def test_no_picture_after_the_answer_refuses_rather_than_using_the_old_one() -> None:
    """The slow answer, waited out: the old frame is still the newest, and it is refused."""
    s = a_session([frame(t=0.0)], answered_at=100.0)
    result, took = run(s)
    assert result.error == NO_LOOK_SINCE_THE_ANSWER, result.error
    assert s.requests == [], "the line went out on a picture from before the answer"
    assert took >= LOOK_AFTER_ANSWER_S, f"it gave up after {took:.2f}s, before waiting for a look"


def test_a_session_with_no_answer_pending_is_judged_the_way_it_always_was() -> None:
    s = a_session([frame(t=0.0)], answered_at=None)
    result, took = run(s)
    assert result.error is None, result.error
    assert took < LOOK_AFTER_ANSWER_S, "an ordinary line waited for an answer that never happened"
