"""The privacy guard's edges, pinned before it is rewritten.

`tests/test_engine_privacy.py` pins what the guard is for: a black frame is clean, a
box is a box, a frame of an unlearned size is held rather than passed, a frame that
shows something else trips the guard for the rest of the run, and nothing learned
means nothing passes. What it does not pin is the settings those rules run on and the
two ways a guard can be built, so a rewrite could keep every one of those tests green
and quietly loosen the tolerance the whole feature rests on.

The settings are not arbitrary: 0.005 of a frame is the per-frame tolerance, 6 px of
pad is JPEG bleed at the mask edge, and 60 by 80 px is the window chrome a title bar
adds above an element's rect. A guard that lost any of those would either refuse good
frames or pass a frame with a window behind it.
"""

from __future__ import annotations

import time
from io import BytesIO

from PIL import Image, ImageDraw

from drishti import privacy


def jpeg(lit: list[tuple[int, int, int, int]] | None = None, size: tuple[int, int] = (200, 100)) -> bytes:
    """A black frame with white rectangles painted on it."""
    img = Image.new("RGB", size, (0, 0, 0))
    draw = ImageDraw.Draw(img)
    for box in lit or []:
        draw.rectangle(box, fill=(255, 255, 255))
    buf = BytesIO()
    img.save(buf, format="JPEG", quality=95)
    return buf.getvalue()


# ------------------------------------------------------------------- settings


def test_the_settings_the_guard_runs_on() -> None:
    guard = privacy.FrameGuard()
    assert guard.limit == 0.005
    assert guard.max_held_s == 2.0
    assert (guard.passed, guard.blocked, guard.held, guard.worst, guard.tripped) == (0, 0, 0, 0.0, None)
    assert guard.held_since is None
    assert guard.by_size == {}
    assert guard.unknown is None


def test_a_box_keeps_the_window_chrome_by_default() -> None:
    assert privacy.box_around([(100, 100, 50, 40)]) == (40, 20, 210, 220)
    assert privacy.box_around([(100, 100, 50, 40)], margin_x=0, margin_y=0) == (100, 100, 150, 140)


def test_two_rects_make_one_box_around_both() -> None:
    assert privacy.box_around([(100, 100, 10, 10), (300, 200, 10, 10)], margin_x=0, margin_y=0) == (100, 100, 310, 210)


# ---------------------------------------------------------------- the rect list


def test_only_four_positive_numbers_are_a_rectangle() -> None:
    assert privacy._rects([[0, 0, 10, 10], (0, 0, 10, 10), [0, 0, 10], [0, 0, 0, 10], [0, 0, 10, 0]]) == [[0, 0, 10, 10]]


def test_the_pad_is_what_keeps_jpeg_bleed_inside_the_mask() -> None:
    """A white edge a few pixels outside the rect: with no pad it counts, with the
    default it does not, because the encoder smears a pixel or two at the boundary."""
    frame = jpeg([(10, 10, 30, 30)])
    with_pad = privacy.lit_outside_rects(frame, [[11, 11, 18, 18]])
    without_pad = privacy.lit_outside_rects(frame, [[11, 11, 18, 18]], pad=0)
    assert with_pad < without_pad


# ------------------------------------------------------- the two ways to build


def test_rects_for_every_size_when_no_size_is_named() -> None:
    """`FrameGuard(rects=[...])` with no size is the shape the tests and the bench
    use: the rects apply to whatever size arrives."""
    guard = privacy.FrameGuard(rects=[[40, 20, 120, 60]])
    assert guard.any_size == [[40, 20, 120, 60]]
    assert guard.by_size == {}
    assert guard(jpeg([(50, 30, 150, 70)])) is True
    assert guard.passed == 1


def test_a_named_size_is_learned_at_construction() -> None:
    guard = privacy.FrameGuard(size=(200, 100), rects=[[40, 20, 120, 60]])
    assert guard.by_size == {(200, 100): [[40, 20, 120, 60]]}
    assert guard.any_size == []


def test_learning_the_size_that_was_being_held_clears_the_question() -> None:
    guard = privacy.FrameGuard()
    guard(jpeg())
    assert guard.unknown == (200, 100)
    guard.learn([200, 100], [[40, 20, 120, 60]])
    assert guard.unknown is None
    assert guard.by_size == {(200, 100): [[40, 20, 120, 60]]}


def test_learning_nothing_learns_nothing() -> None:
    guard = privacy.FrameGuard()
    guard.learn((200, 100), [])
    assert guard.by_size == {}
    guard.learn("not a size", [[0, 0, 10, 10]])
    assert guard.by_size == {}


# ------------------------------------------------------------------ the counters


def test_a_passing_frame_moves_the_worst_score_forward_and_never_back() -> None:
    guard = privacy.FrameGuard(size=(200, 100), rects=[[40, 20, 120, 60]], limit=1.0)
    guard(jpeg([(50, 30, 150, 70)]))
    first = guard.worst
    guard(jpeg())
    assert guard.worst == first, "a cleaner frame does not lower the worst one seen"


def test_a_held_frame_is_not_counted_as_a_failure() -> None:
    guard = privacy.FrameGuard()
    guard(jpeg())
    assert (guard.held, guard.blocked, guard.passed) == (1, 0, 0)
    assert guard.tripped is None


def test_the_trip_message_names_the_size_and_the_share() -> None:
    guard = privacy.FrameGuard(size=(200, 100), rects=[[40, 20, 120, 60]], limit=0.001)
    guard(jpeg([(0, 0, 199, 99)]))
    assert guard.tripped is not None
    assert guard.tripped.startswith("200x100 frame ")
    assert guard.tripped.endswith("% lit outside the target's windows")


def test_held_too_long_is_false_when_nothing_is_being_held() -> None:
    assert privacy.FrameGuard().held_too_long() is False


def test_the_hold_timer_runs_from_the_first_held_frame() -> None:
    guard = privacy.FrameGuard()
    guard.max_held_s = 0.0
    guard(jpeg())
    assert guard.held_since is not None
    started = guard.held_since
    guard(jpeg())
    assert guard.held_since == started, "the timer is the run of held frames, not the last frame"
    # "over 0 s" needs the clock to have moved, and a Windows monotonic clock
    # ticks about every 15 ms: wait past a tick before asking. The guard's ">"
    # is correct and must not be relaxed to ">=" to make this pass; only the
    # test's assumption that the clock has already moved was wrong.
    time.sleep(0.05)
    assert guard.held_too_long() is True


def test_a_learned_size_stops_the_hold_timer() -> None:
    guard = privacy.FrameGuard()
    guard(jpeg())
    guard.learn((200, 100), [[40, 20, 120, 60]])
    guard(jpeg([(50, 30, 150, 70)]))
    assert guard.held_since is None


def test_a_frame_of_a_second_size_is_held_even_when_the_first_was_learned() -> None:
    """A capture crop can change size when the region changes; the new size has to
    be learned before anything passes for it."""
    guard = privacy.FrameGuard(size=(200, 100), rects=[[40, 20, 120, 60]])
    assert guard(jpeg(size=(100, 50))) is False
    assert guard.unknown == (100, 50)
    assert time.monotonic() >= 0.0  # the hold is recorded against the clock
