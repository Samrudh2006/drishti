"""A box and a click on a monitor that does not start at (0, 0).

A frame is one monitor and starts at that monitor's corner; the reader publishes
its boxes and the pointer takes its points in the desktop's space, where the
second monitor starts where the first one ends. Every test here uses a single
monitor at the origin, so the two spaces are the same numbers and a missing
origin is invisible - which is how it shipped.

Measured on an X server with the second output at x=800, a GTK button whose
extents were (1040, 260, 160, 80): the table carried (1040, 260) while the
button's own pixels in the frame were at (240, 260), and a click at the point
the model read off the picture landed at (320, 300) - on the first monitor,
800 px to the left of the control.
"""

from __future__ import annotations

import types
from typing import Any

from drishti.client import ax
from drishti.engine import framespace
from drishti.engine.types import DisplayGeometry

FIRST = DisplayGeometry(1, 0.0, 0.0, 1280.0, 720.0, 1.0)
SECOND = DisplayGeometry(2, 800.0, 0.0, 1280.0, 720.0, 1.0)
WIDE_SECOND = DisplayGeometry(2, 640.0, 0.0, 1920.0, 720.0, 1.0)


def frame(width: int, height: int) -> Any:
    return types.SimpleNamespace(width=width, height=height, meta={"display": 2, "scale": 1.0})


def element(x: int, y: int, w: int = 160, h: int = 80) -> Any:
    rect = types.SimpleNamespace(x=x, y=y, width=w, height=h)
    return types.SimpleNamespace(role="button", name="Save", value="", eid="", rect=rect, title="Save")


def test_the_first_monitor_still_has_no_origin() -> None:
    assert framespace.to_frame(140, 160, frame(1280, 720), FIRST) == (140, 160)
    assert framespace.to_screen(140, 160, frame(1280, 720), FIRST) == (140, 160)


def test_a_screen_box_becomes_the_frame_box_the_model_is_shown() -> None:
    box = (1040, 260, 160, 80)
    assert framespace.convert(*box[:2], space_from=framespace.SCREEN, space_to=framespace.FRAME, frame=frame(1280, 720), display=SECOND) == (240, 260)


def test_the_table_carries_the_frame_box_not_the_screen_box() -> None:
    payload = ax.table_payload([element(1040, 260)], frame=frame(1280, 720), display=SECOND, frame_seq=0, table_id="t")
    row = payload["elements"][0]
    assert (row["x"], row["y"]) == (240, 260), row
    # The screen box travels beside it, because the element lane presses that one.
    assert (row["sx"], row["sy"]) == (1040, 260), row


def test_an_element_on_the_second_monitor_is_not_dropped_as_off_frame() -> None:
    """The case that hides the fault: the box is outside the frame, so it vanishes."""
    assert ax.dropped([element(1360, 260)], frame=frame(1280, 720), display=SECOND)["outside the frame"] == 0


def test_a_point_read_off_the_picture_lands_on_the_monitor_it_was_read_from() -> None:
    assert framespace.to_screen(320, 300, frame(1280, 720), SECOND) == (1120, 300)


def test_a_downscaled_second_monitor_divides_the_origin_too() -> None:
    """1920 px of monitor in a 1280 px frame: the origin is 640 screen px, 427 frame px."""
    assert framespace.to_frame(1040, 260, frame(1280, 480), WIDE_SECOND) == (267, 173)
    assert framespace.to_screen(267, 173, frame(1280, 480), WIDE_SECOND) == (1040, 260)


def test_a_point_is_clamped_to_its_own_monitor_before_the_origin_is_added() -> None:
    """A frame point past the monitor's edge is pulled in, not pushed onto the next one."""
    assert framespace.to_screen(5000, 300, frame(1280, 480), WIDE_SECOND) == (640 + 1919, 450)


BELOW = DisplayGeometry(2, 0.0, 400.0, 1280.0, 720.0, 1.0)


def test_a_monitor_below_the_first_has_its_own_origin() -> None:
    """Measured with the second output under the first: extents (240, 560, 160, 80)."""
    payload = ax.table_payload([element(240, 560)], frame=frame(1280, 720), display=BELOW, frame_seq=0, table_id="t")
    row = payload["elements"][0]
    assert (row["x"], row["y"]) == (240, 160), row
    assert framespace.to_screen(320, 200, frame(1280, 720), BELOW) == (320, 600)
