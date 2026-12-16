"""Where the indicator goes: the aim point, in the space the overlay is placed in.

A frame is one monitor and its coordinates start at that monitor's corner. An
overlay window is placed in the virtual-screen space that spans every monitor.
These are the cases that break that mapping in the field: a monitor to the left of
primary with a negative origin, a scaled display, the same point on two monitors,
and a point exactly on an edge.
"""

from __future__ import annotations

from typing import Any

import pytest

from drishti.engine import bridge
from drishti.engine.commands import Command
from drishti.engine.types import DisplayGeometry

PRIMARY = DisplayGeometry(1, 0.0, 0.0, 1920.0, 1080.0, 1.0)
LEFT = DisplayGeometry(2, -1280.0, 0.0, 1280.0, 720.0, 1.0)
RIGHT = DisplayGeometry(3, 1920.0, 0.0, 2560.0, 1440.0, 1.0)


def aim(x: int, y: int, display: int = 1) -> dict[str, int]:
    return {"x": x, "y": y, "display": display}


def test_the_primary_monitor_adds_nothing() -> None:
    assert bridge.screen_point(aim(120, 60), [PRIMARY]) == (120, 60)


def test_a_monitor_to_the_left_has_a_negative_origin() -> None:
    assert bridge.screen_point(aim(10, 10, 2), [PRIMARY, LEFT]) == (-1270, 10)
    assert bridge.screen_point(aim(0, 0, 2), [PRIMARY, LEFT]) == (-1280, 0)


def test_a_monitor_to_the_right_starts_after_the_first() -> None:
    assert bridge.screen_point(aim(100, 50, 3), [PRIMARY, RIGHT]) == (2020, 50)


def test_the_same_local_point_on_two_monitors_is_two_screen_points() -> None:
    """The number in the frame is monitor-local; the overlay is not."""
    assert bridge.screen_point(aim(100, 50, 1), [PRIMARY, RIGHT]) == (100, 50)
    assert bridge.screen_point(aim(100, 50, 3), [PRIMARY, RIGHT]) == (2020, 50)


@pytest.mark.parametrize("scale", [1.0, 1.5, 2.0])
def test_scaling_does_not_move_the_point(scale: float) -> None:
    """Everything here is already physical pixels.

    Frame coordinates, display rects and injected clicks all come from a
    per-monitor DPI-aware process, so multiplying by the scale factor would put the
    indicator at a different place from the click on any display above 100%.
    """
    scaled = DisplayGeometry(1, 0.0, 0.0, 1920.0, 1080.0, scale)
    assert bridge.screen_point(aim(300, 200), [scaled]) == (300, 200)
    scaled_left = DisplayGeometry(2, -1280.0, 0.0, 1280.0, 720.0, scale)
    assert bridge.screen_point(aim(30, 20, 2), [PRIMARY, scaled_left]) == (-1250, 20)


def test_the_last_pixel_is_on_the_monitor_and_the_one_past_it_is_not() -> None:
    assert bridge.screen_point(aim(1919, 1079), [PRIMARY]) == (1919, 1079)
    assert bridge.screen_point(aim(1920, 500), [PRIMARY]) is None
    assert bridge.screen_point(aim(500, 1080), [PRIMARY]) is None
    assert bridge.screen_point(aim(1279, 719, 2), [PRIMARY, LEFT]) == (-1, 719)


def test_a_point_outside_its_own_monitor_is_not_drawn_on_another() -> None:
    """A point past the right edge of the left monitor does not land on primary."""
    assert bridge.screen_point(aim(1280, 100, 2), [PRIMARY, LEFT]) is None


def test_one_monitor_answers_whatever_the_number_says() -> None:
    assert bridge.screen_point(aim(10, 10, 7), [PRIMARY]) == (10, 10)


def test_an_unknown_monitor_among_several_is_not_guessed() -> None:
    assert bridge.screen_point(aim(10, 10, 9), [PRIMARY, LEFT]) is None


def test_nothing_to_point_at_is_none() -> None:
    assert bridge.screen_point(None, [PRIMARY]) is None
    assert bridge.screen_point({"x": 5, "y": 5, "display": 1}, []) is None


def element_command(element: dict[str, Any], verb: str = "el_press") -> Command:
    return Command(verb=verb, args={"element": element, "n": 1}, raw=f"{verb} #1", index=1)


def coordinate_command(x: int, y: int) -> Command:
    return Command(verb="click", args={"x": x, "y": y}, raw=f"click {x} {y}")


def test_the_element_centre_and_the_explicit_point_land_on_the_same_pixel() -> None:
    """The two ways a line names a target must agree, or the arrow lies about one."""
    frame = type("F", (), {"meta": {"display": 1}, "width": 1920, "height": 1080})()
    element = {"x": 100, "y": 50, "w": 40, "h": 20}
    by_element = bridge.aim_point(element_command(element), frame)
    by_point = bridge.aim_point(coordinate_command(120, 60), frame)
    assert by_element == by_point == {"x": 120, "y": 60, "display": 1}
    assert bridge.screen_point(by_element, [PRIMARY]) == bridge.screen_point(by_point, [PRIMARY]) == (120, 60)
