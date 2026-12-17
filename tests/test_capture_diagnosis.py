"""When capture produces no frame, does anything say why?

The failure this pins is a quiet one: the brain waits five seconds for a first
frame, gives up, and reports a guess. The reason the capture loop actually hit is
recorded on the loop object and read by nobody, so a person looking at the failure
has to attach a debugger to learn it.

These tests state the behaviour that exists today, so the change that makes the
failure readable has to show what it changed.
"""

from __future__ import annotations

import importlib
import time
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
    def __init__(self) -> None:
        self.t = 0.0

    def now(self) -> float:
        self.t += 0.1
        return self.t


class Working:
    name = "working"

    def grab(self, display: Any, max_edge: int) -> Image.Image:
        return Image.new("RGB", (64, 48), (200, 30, 30))


class Broken:
    name = "broken"

    def grab(self, display: Any, max_edge: int) -> Image.Image:
        raise OSError("the display is not there")


def capturer(backend: Any) -> Any:
    ring = mod(CAPTURE + ".ring").FrameRing()
    loop = mod(CAPTURE + ".capturer").Capturer(backend, display(), Clock(), ring, fps=50.0)
    return loop, ring


def test_a_backend_that_always_fails_keeps_the_reason_on_the_capturer() -> None:
    """Today: the reason is recorded, and it stays there, unread."""
    loop, ring = capturer(Broken())
    with pytest.raises(OSError, match="the display is not there"):
        loop.capture_once()
    loop.start()
    try:
        deadline = time.monotonic() + 2.0
        while loop.stats["errors"] < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
    finally:
        loop.stop()
    assert loop.stats["errors"] >= 2
    assert loop.last_error and "the display is not there" in loop.last_error
    assert ring.newest() is None


def test_a_working_backend_puts_a_frame_in_the_ring_and_no_error() -> None:
    loop, ring = capturer(Working())
    loop.capture_once()
    assert ring.newest() is not None
    assert loop.last_error is None
