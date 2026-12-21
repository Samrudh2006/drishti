"""A frame point and a screen point differ by the monitor's origin.

`framespace.convert` multiplied by the capture scale and never added the display's own
corner. A frame is a picture of ONE display, so its pixels start at that display's
corner; the pointer is moved in global coordinates. On the main display the corner is
(0, 0) and the two are the same number, which is why every test on one monitor passed
and why this went unseen: the fault only exists on the machine that has a second screen.

The two arrangements here are the ones people actually have:

* a monitor to the RIGHT, origin (1920, 0);
* a monitor BELOW, origin (0, 400) - a laptop with a display under it, which is the most
  common two-screen desk there is, and the case that was measured on an Xvfb with the
  second output under the first.

The numbers in the vertical case are that measurement: window at (200, 500) on the
second output, so the button's box is (240, 560, 160, 80) in screen space and
(240, 160, 160, 80) in the frame; and a click the model reads off the picture at
(320, 200) must land at (320, 600).

A left-hand monitor has a negative origin, which is the same arithmetic with a minus in
front of it and is here so nobody has to trust that.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from drishti.engine.framespace import FRAME, SCREEN, convert, to_screen
from drishti.engine.types import DisplayGeometry


def frame(width: int = 1280, height: int = 720) -> SimpleNamespace:
    return SimpleNamespace(width=width, height=height, meta={}, display=None)


def display(x: float = 0.0, y: float = 0.0, width: float = 1280.0, height: float = 720.0) -> DisplayGeometry:
    return DisplayGeometry(display_id=1, x=x, y=y, width_pt=width, height_pt=height)


def to_frame(x: int, y: int, screen: Any) -> tuple[int, int]:
    return convert(x, y, space_from=SCREEN, space_to=FRAME, frame=frame(), display=screen)


def test_a_monitor_below_the_first_moves_the_point_by_its_y_origin() -> None:
    """The measured case: the button at screen (240,560) is at frame (240,160)."""
    below = display(0.0, 400.0)
    assert to_frame(240, 560, below) == (240, 160)
    assert to_frame(320, 600, below) == (320, 200)
    # And the way back is the point the pointer needs.
    assert to_screen(320, 200, frame(), below) == (320, 600)


def test_a_monitor_to_the_right_moves_the_point_by_its_x_origin() -> None:
    right = display(1920.0, 0.0)
    assert to_frame(2000, 100, right) == (80, 100)
    assert to_screen(80, 100, frame(), right) == (2000, 100)


def test_a_monitor_to_the_left_has_a_negative_origin() -> None:
    left = display(-1920.0, 0.0)
    assert to_frame(-1800, 100, left) == (120, 100)
    assert to_screen(120, 100, frame(), left) == (-1800, 100)


def test_the_clamp_is_this_displays_rectangle_and_not_the_origin() -> None:
    """A point past the right-hand screen's edge stays on that screen, not on the first."""
    right = display(1920.0, 0.0)
    assert to_screen(5000, 100, frame(), right) == (1920 + 1280 - 1, 100)
    assert to_screen(-5000, 100, frame(), right) == (1920, 100)
    below = display(0.0, 400.0)
    assert to_screen(100, 5000, frame(), below) == (100, 400 + 720 - 1)


def test_the_main_display_is_unchanged() -> None:
    """Every number the suite already relied on: the origin is (0, 0), so nothing moves."""
    main = display()
    assert to_frame(240, 560, main) == (240, 560)
    assert to_screen(320, 200, frame(), main) == (320, 200)


def test_a_scale_and_an_origin_together() -> None:
    """A downscaled capture of a second monitor: the scale is applied, then the corner."""
    small = SimpleNamespace(width=640, height=360, meta={}, display=None)
    below = display(0.0, 400.0, width=1280.0, height=720.0)
    # Frame (160, 100) on a 640x360 capture of a 1280x720 display is (320, 200) on it,
    # which is (320, 600) on the desk.
    assert to_screen(160, 100, small, below) == (320, 600)
    assert convert(320, 600, space_from=SCREEN, space_to=FRAME, frame=small, display=below) == (160, 100)


def test_a_display_that_cannot_say_where_it_is_changes_nothing() -> None:
    """No record is not a guess: it is the main display's answer."""
    assert to_screen(320, 200, frame(), None) == (320, 200)


@pytest.mark.parametrize("origin", [(0.0, 0.0), (1920.0, 0.0), (0.0, 400.0), (-1920.0, 0.0)])
def test_the_round_trip_holds_on_every_arrangement(origin: tuple[float, float]) -> None:
    screen = display(*origin)
    for point in [(0, 0), (10, 20), (639, 359), (1279, 719)]:
        there = to_screen(point[0], point[1], frame(), screen)
        assert convert(*there, space_from=SCREEN, space_to=FRAME, frame=frame(), display=screen) == point
