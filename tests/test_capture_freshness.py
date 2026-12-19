"""A stream that stops delivering is not a still screen.

Change-gated capture keeps one frame while the screen holds still, and a look that
matched the last picture is what lets the frame stand as evidence for the next click.
That reasoning is sound for a source that reads the screen when asked, because its
pixels are the screen at the moment of the read. It is not sound for a source that
receives frames the system pushes: when the stream stops, the last frame is all it
has, and the picture then never changes - which is exactly what a still screen looks
like. This is the test that the two are told apart, and that a source which cannot
date its pixels cannot produce a verification.
"""

from __future__ import annotations

import time
from typing import Any

from PIL import Image

from drishti.capture.capturer import Capturer
from drishti.engine.frameage import can_verify, staleness

# The freshness window, in seconds: two, the same bound the staleness check uses.
# Written out rather than imported so this file runs against a tree without the fix
# and fails on the behaviour instead of on a missing name.
WINDOW_S = 2.0


def source_age(frame: Any) -> float | None:
    """The source age the capture recorded on the frame, read straight off its meta."""
    value = frame.meta.get("source_age_s")
    return None if value is None else float(value)


class Clock:
    def __init__(self) -> None:
        self.t = 1.0

    def now(self) -> float:
        return self.t


class StillScreen:
    """A backend that always returns the same picture."""

    name = "still"

    def __init__(self, delivered_monotonic: float | None = None) -> None:
        if delivered_monotonic is not None:
            self.delivered_monotonic = delivered_monotonic
        self.grabs = 0

    def grab(self, display: Any, max_edge: int) -> Image.Image:
        self.grabs += 1
        return Image.new("RGB", (64, 48), (30, 60, 90))


def display() -> Any:
    from drishti.engine.types import DisplayGeometry

    return DisplayGeometry(display_id=1, x=0.0, y=0.0, width_pt=64.0, height_pt=48.0, scale=1.0, is_main=True)


def keep_one_frame(backend: Any, clock: Clock) -> Capturer:
    """Two looks: the first keeps a frame, the second matches it."""
    capturer = Capturer(backend, display(), clock, fps=50.0)
    first = capturer.capture_once()
    assert first is not None, "the first look has to keep a frame"
    clock.t += 0.5
    assert capturer.capture_once() is None, "the second look is the unchanged one"
    return capturer


def test_a_source_that_reads_on_demand_verifies_a_still_screen() -> None:
    """The ordinary case must keep working: a screen that has not moved is verified."""
    clock = Clock()
    capturer = keep_one_frame(StillScreen(), clock)
    frame = capturer.ring.newest()
    assert frame.meta["verified_t"] == clock.t
    assert source_age(frame) is None
    assert can_verify(frame, None) == (True, "")
    assert staleness(frame, clock.t + 0.5).stale is False


def test_a_stream_that_stopped_delivering_cannot_verify() -> None:
    """The source's last frame is older than the window, so the match proves nothing."""
    clock = Clock()
    stale = time.monotonic() - (WINDOW_S + 3.0)
    capturer = keep_one_frame(StillScreen(delivered_monotonic=stale), clock)
    frame = capturer.ring.newest()
    assert "verified_t" not in frame.meta, "a frozen source was called verified"
    assert source_age(frame) is not None and source_age(frame) > WINDOW_S
    ok, why = can_verify(frame, None)
    assert ok is False
    assert "had not delivered a frame" in why
    verdict = staleness(frame, clock.t + 0.5)
    assert verdict.stale is True
    assert "had not delivered" in verdict.detail


def test_a_stream_that_is_delivering_still_verifies() -> None:
    """The refusal is about a stopped source, not about streaming sources."""
    clock = Clock()
    capturer = keep_one_frame(StillScreen(delivered_monotonic=time.monotonic()), clock)
    frame = capturer.ring.newest()
    assert frame.meta["verified_t"] == clock.t
    assert can_verify(frame, None) == (True, "")


def test_a_look_at_a_stopped_stream_is_not_evidence() -> None:
    """`verify_now` is what a caller asks before acting on coordinates."""
    clock = Clock()
    stale = time.monotonic() - (WINDOW_S + 3.0)
    capturer = Capturer(StillScreen(delivered_monotonic=stale), display(), clock, fps=50.0)
    assert capturer.verify_now(timeout_s=0.2) is None


def test_the_source_age_is_read_back_off_the_frame_it_was_recorded_on() -> None:
    """A frame that never had a source age answers None, not zero."""
    from drishti.engine.frameage import source_age_s

    clock = Clock()
    capturer = keep_one_frame(StillScreen(), clock)
    assert source_age_s(capturer.ring.newest()) is None
    assert source_age_s(object()) is None
