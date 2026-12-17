"""The frame privacy guard: does a frame show anything outside the target app.

These are the checks that let a run refuse to continue when capture is not
limited to the app it was told about, so what matters is the numbers they give
for a frame we build by hand.

The module is named once, so pointing PRIVACY at our module runs the same tests.
"""

from __future__ import annotations

import importlib
import os
from io import BytesIO
from typing import Any

import pytest
import time

PRIVACY = os.environ.get("DRISHTI_PRIVACY_MODULE", "drishti.privacy")


def privacy() -> Any:
    return importlib.import_module(PRIVACY)


def jpeg(lit: list[tuple[int, int, int, int]] | None = None, size: tuple[int, int] = (200, 100)) -> bytes:
    """A black frame with white rectangles painted on it."""
    from PIL import Image, ImageDraw

    img = Image.new("RGB", size, (0, 0, 0))
    draw = ImageDraw.Draw(img)
    for box in lit or []:
        draw.rectangle(box, fill=(255, 255, 255))
    buf = BytesIO()
    img.save(buf, format="JPEG", quality=95)
    return buf.getvalue()


# ------------------------------------------------------------------- the maths


def test_a_black_frame_has_nothing_lit_outside() -> None:
    assert privacy().lit_outside(jpeg(), (0, 0, 199, 99)) == 0.0


def test_content_inside_the_box_is_not_outside_it() -> None:
    frame = jpeg([(50, 20, 150, 80)])
    assert privacy().lit_outside(frame, (0, 0, 199, 99)) == 0.0


def test_content_outside_the_box_is_counted() -> None:
    frame = jpeg([(0, 0, 199, 99)])
    outside = privacy().lit_outside(frame, (50, 20, 150, 80))
    assert outside > 0.5


def test_the_guard_tolerance_is_the_one_the_docs_state() -> None:
    assert privacy().LIT == 24
    assert privacy().MAX_LIT_OUTSIDE == 0.02


def test_a_box_around_element_rects_keeps_room_for_the_window_chrome() -> None:
    box = privacy().box_around([(100, 100, 50, 40), (200, 150, 30, 20)])
    assert box == (40, 20, 290, 250)
    assert privacy().box_around([(100, 100, 50, 40)], margin_x=0, margin_y=0) == (100, 100, 150, 140)


def test_a_frame_is_measured_against_the_windows_it_should_show() -> None:
    inside = jpeg([(50, 30, 150, 70)])
    assert privacy().lit_outside_rects(inside, [[40, 20, 120, 60]]) == 0.0
    everywhere = jpeg([(0, 0, 199, 99)])
    assert privacy().lit_outside_rects(everywhere, [[40, 20, 120, 60]]) > 0.5


def test_a_rectangle_that_is_not_a_rectangle_is_dropped() -> None:
    assert privacy()._rects([[1, 2, 3, 4], [1, 2, 0, 4], [1, 2, 3], "nope", (1, 2, 3, 4)]) == [[1, 2, 3, 4]]


# ----------------------------------------------------------------- the guard


def test_a_frame_of_a_size_it_has_never_learned_is_held_back() -> None:
    guard = privacy().FrameGuard()
    assert guard(jpeg()) is False
    assert guard.unknown == (200, 100)
    assert guard.held == 1
    assert guard.tripped is None, "an unknown size is not a failure, it is a question"


def test_a_frame_passes_once_its_size_has_windows_and_nothing_is_lit_outside() -> None:
    guard = privacy().FrameGuard()
    guard(jpeg())
    guard.learn((200, 100), [[40, 20, 120, 60]])
    assert guard(jpeg([(50, 30, 150, 70)])) is True
    assert (guard.passed, guard.blocked, guard.unknown) == (1, 0, None)


def test_a_frame_that_shows_something_else_trips_the_guard() -> None:
    guard = privacy().FrameGuard(size=(200, 100), rects=[[40, 20, 120, 60]], limit=0.01)
    assert guard(jpeg([(0, 0, 199, 99)])) is False
    assert guard.tripped is not None
    assert "lit outside the target's windows" in guard.tripped


def test_once_it_trips_every_later_frame_is_refused() -> None:
    guard = privacy().FrameGuard(size=(200, 100), rects=[[40, 20, 120, 60]], limit=0.01)
    guard(jpeg([(0, 0, 199, 99)]))
    assert guard(jpeg([(50, 30, 150, 70)])) is False, "the run is over, not paused"
    assert guard.blocked == 2


def test_no_windows_means_nothing_passes() -> None:
    """Fails closed: a guard with nothing to compare against refuses."""
    guard = privacy().FrameGuard()
    guard.learn((200, 100), [])
    assert guard(jpeg([(50, 30, 150, 70)])) is False


def test_frames_held_for_too_long_trip_it_even_when_no_new_frame_arrives() -> None:
    guard = privacy().FrameGuard()
    guard.max_held_s = 0.0
    guard(jpeg())
    # "over 0 s" is only true once the clock has moved, and a Windows monotonic
    # clock ticks about every 15 ms: wait past one tick instead of asking on the
    # same instant the frame arrived. The product's ">" is right - a limit of 0
    # means a hold longer than nothing, not the instant it started - so this is
    # a test fix and the guard must not be relaxed to ">=" to make it pass.
    time.sleep(0.05)
    assert guard.held_too_long() is True
    assert guard.tripped is not None
    assert "held (unknown size) for over" in guard.tripped


def test_the_log_keeps_the_first_frames_and_says_what_each_scored() -> None:
    guard = privacy().FrameGuard(size=(200, 100), rects=[[40, 20, 120, 60]], limit=1.0)
    for _ in range(70):
        guard(jpeg([(50, 30, 150, 70)]))
    assert len(guard.log) == 64
    w, h, frac, ok = guard.log[0]
    assert (w, h, ok) == (200, 100, True)
    assert 0.0 <= frac <= 1.0
    assert guard.worst >= 0.0


def test_the_check_a_run_uses_says_what_it_saw_and_refuses() -> None:
    privacy().check(jpeg([(50, 30, 150, 70)]), (40, 20, 160, 80))
    with pytest.raises(RuntimeError) as caught:
        privacy().check(jpeg([(0, 0, 199, 99)]), (40, 20, 160, 80))
    message = str(caught.value)
    assert message.startswith("frame shows content outside the target app (")
    assert message.endswith("lit); refusing to continue")
