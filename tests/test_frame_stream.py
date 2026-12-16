"""The screen arrives as a stream, not one screenshot per step.

The client sends frames continuously; the brain keeps the newest ones in a ring
and marks a frame changed when its bytes differ from the previous one. These
tests pin that behaviour down without a client or a screen.
"""

from __future__ import annotations

import asyncio
import time
from io import BytesIO

import pytest
from PIL import Image

from freefall.capture.ring import FrameRing
from freefall.types import Frame


def jpeg(shade: int, size: tuple[int, int] = (320, 180)) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", size, (shade, shade, shade)).save(buffer, format="JPEG", quality=70)
    return buffer.getvalue()


def frame(payload: bytes, t: float, changed: bool = True) -> Frame:
    return Frame(payload, 320, 180, t, changed=changed, meta={})


def test_the_ring_keeps_the_newest_frames_only() -> None:
    ring = FrameRing(size=3)
    for index in range(5):
        ring.push(frame(jpeg(index * 10), t=float(index)))
    kept = ring.latest(10)
    assert len(kept) == 3
    assert [f.t for f in kept] == [2.0, 3.0, 4.0]


def test_the_newest_frame_is_the_latest_push() -> None:
    ring = FrameRing(size=4)
    ring.push(frame(jpeg(10), t=1.0))
    ring.push(frame(jpeg(20), t=2.0))
    assert ring.newest().t == 2.0


def test_identical_bytes_are_marked_unchanged() -> None:
    payload = jpeg(40)
    ring = FrameRing(size=4)
    first = ring.push(frame(payload, t=1.0))
    second = ring.push(frame(payload, t=2.0, changed=(ring.newest().jpeg != payload)))
    assert first.changed is True
    assert second.changed is False


def test_a_different_frame_is_changed() -> None:
    ring = FrameRing(size=4)
    ring.push(frame(jpeg(40), t=1.0))
    second = ring.push(frame(jpeg(90), t=2.0, changed=(ring.newest().jpeg != jpeg(90))))
    assert second.changed is True


def test_changed_after_finds_the_first_new_frame() -> None:
    ring = FrameRing(size=8)
    ring.push(frame(jpeg(10), t=1.0))
    ring.push(frame(jpeg(20), t=2.0))
    found = ring.changed_after(1.5)
    assert found is not None and found.t == 2.0
    assert ring.changed_after(9.0) is None


def test_wait_for_change_returns_when_a_frame_arrives() -> None:
    ring = FrameRing(size=8)

    async def run() -> Frame | None:
        async def push_later() -> None:
            await asyncio.sleep(0.05)
            ring.push(frame(jpeg(70), t=time.monotonic()))

        asyncio.create_task(push_later())
        return await ring.wait_for(lambda f: f.changed, timeout=2.0)

    found = asyncio.run(run())
    assert found is not None and found.changed is True


def test_wait_for_change_times_out_without_frames() -> None:
    ring = FrameRing(size=8)

    async def run() -> Frame | None:
        return await ring.wait_for(lambda f: f.changed, timeout=0.1)

    assert asyncio.run(run()) is None
