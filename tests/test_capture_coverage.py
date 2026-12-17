"""The last corners of the capture loop and the ring, reached on purpose.

Two things here are hard to hit by accident and easy to leave untested:

* a frame dropped by the change gate when the ring is still empty, which is the
  first-grab path of a session whose gate refuses the very first frame;
* a reader waiting on the ring being woken by a push, including the case where the
  loop that was waiting has already closed - a shutdown race, not a rare one.

The rest is the polling path of wait_for, and stop() on a capturer that was never
started. None of this reads a screen or sleeps on a clock longer than a frame.
"""

from __future__ import annotations

import asyncio
import importlib
from typing import Any

import pytest
from PIL import Image

CAPTURE = "drishti.capture"


def mod(name: str) -> Any:
    return importlib.import_module(name)


def display() -> Any:
    types = mod("drishti.engine.types")
    return types.DisplayGeometry(x=0.0, y=0.0, width_pt=100.0, height_pt=80.0, scale=1.0, display_id=1)


class Clock:
    def now(self) -> float:
        return 1.0


class Backend:
    name = "fake"

    def grab(self, display: Any, max_edge: int) -> Image.Image:
        return Image.new("RGB", (32, 24), (90, 90, 90))


class RefusesEverything:
    """A change gate that keeps nothing: the first-grab refusal."""

    def check(self, img: Any, t: float) -> tuple[bool, bool, float]:
        return False, False, 0.0


def frame(t: float = 1.0, *, changed: bool = True) -> Any:
    types = mod("drishti.engine.types")
    return types.Frame(jpeg=b"\xff\xd8\xff\xd9", width=10, height=10, t=t, changed=changed)


# ----------------------------------------------------------------- the capturer


def test_a_first_frame_the_gate_refuses_leaves_nothing_to_mark() -> None:
    """No kept frame yet, so there is no frame to record the check time on."""
    ring = mod(CAPTURE + ".ring").FrameRing()
    loop = mod(CAPTURE + ".capturer").Capturer(
        Backend(), display(), Clock(), ring, gate=RefusesEverything()
    )
    assert loop.capture_once() is None
    assert ring.newest() is None
    assert loop.stats["grabs"] == 1 and loop.stats["kept"] == 0


def test_stopping_a_capturer_that_was_never_started_is_not_an_error() -> None:
    ring = mod(CAPTURE + ".ring").FrameRing()
    loop = mod(CAPTURE + ".capturer").Capturer(Backend(), display(), Clock(), ring)
    loop.stop()  # no thread to join
    assert loop._thread is None


# --------------------------------------------------------------------- the ring


def test_a_waiting_reader_is_woken_by_the_push() -> None:
    ring = mod(CAPTURE + ".ring").FrameRing()

    async def go() -> Any:
        waiting = asyncio.create_task(ring.wait_first(timeout=2.0))
        await asyncio.sleep(0)  # let the reader register its waiter
        ring.push(frame())
        return await waiting

    assert asyncio.run(go()) is not None


def test_a_push_to_a_reader_whose_loop_has_closed_is_swallowed() -> None:
    """Shutdown races are ordinary: the reader's loop can be gone before the frame."""
    ring = mod(CAPTURE + ".ring").FrameRing()
    loop = asyncio.new_event_loop()
    ready = asyncio.Event()
    ring._waiters.add((loop, ready))
    loop.close()
    ring.push(frame())  # would raise RuntimeError out of call_soon_threadsafe
    assert ring.newest() is not None


def test_the_polling_path_of_a_wait_still_returns_a_matching_frame() -> None:
    ring = mod(CAPTURE + ".ring").FrameRing()

    async def go() -> Any:
        waiting = asyncio.create_task(ring.wait_for(lambda f: True, timeout=2.0, poll=0.01))
        await asyncio.sleep(0.05)
        ring.push(frame())
        return await waiting

    assert asyncio.run(go()) is not None


def test_the_polling_path_returns_none_when_the_deadline_passes() -> None:
    ring = mod(CAPTURE + ".ring").FrameRing()
    assert asyncio.run(ring.wait_for(lambda f: True, timeout=0.05, poll=0.01)) is None


def test_a_wait_that_runs_out_re_scans_and_returns_none() -> None:
    """The timeout is not the answer by itself: the scan after it is.

    A push can win the lock between the last scan and the timeout firing, so the
    loop re-scans against the same deadline before it gives up.
    """
    ring = mod(CAPTURE + ".ring").FrameRing()
    assert asyncio.run(ring.wait_first(timeout=0.05)) is None


def test_a_wake_that_fails_for_any_other_reason_is_not_swallowed() -> None:
    """A closed loop is expected during shutdown. Any other failure is a bug."""

    class BrokenLoop:
        def call_soon_threadsafe(self, fn: Any) -> None:
            raise RuntimeError("this loop is not closed, and still cannot be woken")

        def is_closed(self) -> bool:
            return False

    ring = mod(CAPTURE + ".ring").FrameRing()
    ring._waiters.add((BrokenLoop(), asyncio.Event()))
    with pytest.raises(RuntimeError, match="cannot be woken"):
        ring.push(frame())


def test_a_wait_that_matches_the_second_frame_scans_past_the_first() -> None:
    """The scan walks the ring; it does not stop at the first frame that misses."""
    ring = mod(CAPTURE + ".ring").FrameRing()
    first, second = frame(t=1.0), frame(t=2.0)
    ring.push(first)
    ring.push(second)
    assert asyncio.run(ring.wait_for(lambda f: f is second, timeout=1.0)) is second
