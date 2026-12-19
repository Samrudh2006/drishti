"""One conversion between frame space and screen space, used by both paths.

The fault: the pointer multiplied by the scale and the element table divided by
it, each with its own arithmetic, so a fix to one moved the ink and a fix to the
other dropped elements. These pin the conversion in both directions and pin that
both paths go through it - the second is the test that fails if either path
starts doing its own arithmetic again.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from drishti.engine import framespace
from drishti.engine.framespace import FRAME, SCREEN, convert, to_screen
from drishti.engine.types import DisplayGeometry


def frame(width: int = 960, height: int = 540, display: Any = None) -> SimpleNamespace:
    return SimpleNamespace(width=width, height=height, meta={}, display=display)


def display(width: float = 1920.0, height: float = 1080.0) -> DisplayGeometry:
    return DisplayGeometry(display_id=0, x=0.0, y=0.0, width_pt=width, height_pt=height)


def element(x: int, y: int, w: int = 120, h: int = 24) -> SimpleNamespace:
    return SimpleNamespace(role="button", title="Save", x=x, y=y, w=w, h=h)


def test_a_click_at_a_known_frame_point_lands_at_that_screen_point() -> None:
    """The pointer path: a 2x downscale doubles the distance, once."""
    f, d = frame(), display()
    assert convert(480, 270, space_from=FRAME, space_to=SCREEN, frame=f, display=d) == (960, 540)
    assert to_screen(480, 270, f, d) == (960, 540)
    # The corner of the frame is the corner of the screen.
    assert to_screen(959, 539, f, d) == (1918, 1078)


def test_the_element_path_uses_the_same_conversion() -> None:
    """Screen-space boxes become frame-space centres through the same function."""
    f, d = frame(), display()
    # An element at the right edge of the screen: its centre is inside the frame.
    assert convert(1800, 1000, space_from=SCREEN, space_to=FRAME, frame=f, display=d) == (900, 500)
    # And one past the screen edge is outside the frame, which is a fact about it.
    assert convert(1940, 1052, space_from=SCREEN, space_to=FRAME, frame=f, display=d) == (970, 526)


def test_the_table_keeps_what_the_frame_holds_and_names_what_it_drops() -> None:
    from drishti.client.ax import dropped, numbered

    f, d = frame(), display()
    found = [element(40 + 60 * i, 20 + 20 * i) for i in range(20)]
    found += [element(1800, 1000), element(1700, 900), element(960, 520)]
    assert len(numbered(found, frame=f, display=d)) == len(found)
    assert dropped(found, frame=f, display=d)["outside the frame"] == 0
    # One element genuinely past the screen edge is named, not silently dropped.
    outside = [element(1940, 1052)]
    assert numbered(outside, frame=f, display=d) == []
    assert dropped(outside, frame=f, display=d) == {
        "no role": 0,
        "no box": 0,
        "empty box": 0,
        "outside the frame": 1,
    }


def test_both_paths_stop_working_if_the_conversion_is_taken_away(monkeypatch: pytest.MonkeyPatch) -> None:
    """The proof that neither path has its own arithmetic.

    With `convert` made to raise, the pointer path and the element path both fail.
    A path that kept its own copy of the arithmetic would carry on and this test
    would pass silently - which is the failure mode it exists to catch.
    """
    from drishti.client.ax import numbered

    def refuse(*_a: Any, **_k: Any) -> tuple[int, int]:
        raise AssertionError("convert was called")

    monkeypatch.setattr(framespace, "convert", refuse)
    with pytest.raises(AssertionError, match="convert was called"):
        to_screen(480, 270, frame(), display())
    with pytest.raises(AssertionError, match="convert was called"):
        numbered([element(1800, 1000)], frame=frame(), display=display())


def test_numbers_already_in_the_target_space_come_back_unchanged() -> None:
    """The failure we just paid for, as a test.

    paint-donkey's planned box was (604, 176) in a 1520x855 page at (199, 108) in
    a 1920x1080 capture, and the ink came back as the page rectangle itself: all
    36 strokes drawn, every one of them spread to the edges. That is what a second
    scaling looks like once the result is clamped - 604 becomes 1208, 1312 becomes
    2624, both clamped into the page, so the figure inflates until it fills the
    surface.

    A caller that hands over numbers already in the target space must get them
    back unchanged. This is the case that would have caught it.
    """
    f, d = frame(), display()
    assert convert(604, 176, space_from=SCREEN, space_to=SCREEN, frame=f, display=d) == (604, 176)
    assert convert(604, 176, space_from=FRAME, space_to=FRAME, frame=f, display=d) == (604, 176)
    # And the doubling that caused it, named rather than avoided: a box converted
    # from a space it was not in lands twice as far and clamps to the page edge.
    doubled = convert(604, 176, space_from=FRAME, space_to=SCREEN, frame=f, display=d)
    assert doubled == (1208, 352), "a 2x conversion of a page-space box"
    page = (1520, 855)
    assert (min(doubled[0], page[0] - 1), min(doubled[1], page[1] - 1)) != (604, 176)


def test_clamping_happens_only_when_the_conversion_moved_the_point() -> None:
    """A point on the edge is a real pixel; only a scaled point can overshoot.

    The old conversion returned early when the scale was 1.0 and never clamped, so
    an identity was an identity. A shared conversion that clamped every path turned
    (640, 360) on a 640x360 fixture into (639, 359) - one pixel in from the edge,
    which is the kind of fault a fixture-sized test exists to catch.
    """
    small = frame(640, 360)
    d = display(640.0, 360.0)
    assert to_screen(640, 360, small, d) == (640, 360), "no scale, nothing to clamp"
    assert to_screen(0, 0, small, d) == (0, 0)
    # With a 2x scale the same numbers are frame space, and the far edge is past it.
    big = frame()
    full = display()
    assert to_screen(960, 540, big, full) == (1919, 1079), "a scaled point clamps"
    assert to_screen(1920, 1080, big, full) == (1919, 1079), "and one past the edge clamps"
