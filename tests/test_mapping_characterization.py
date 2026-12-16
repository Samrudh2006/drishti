"""What the pixel-to-display mapping does, pinned before we replace it.

The model clicks a pixel in a screenshot; the platform moves a pointer in global
display points. Everything about "the click landed where the picture showed" depends
on this arithmetic, and it is pure, so it can be pinned exactly: no desktop, no
rounding surprises discovered later on someone's screen.
"""

from __future__ import annotations

import importlib
import os

TARGET = os.environ.get("DRISHTI_MAPPING_MODULE", "drishti.engine.mapping")
mapping = importlib.import_module(TARGET)
Mapping = mapping.Mapping

from drishti.engine.types import DisplayGeometry, Frame  # noqa: E402  - the shapes the mapping is built from


def frame(width: int = 1000, height: int = 500, display: DisplayGeometry | None = None) -> Frame:
    return Frame(jpeg=b"", width=width, height=height, t=0.0, display=display)


def test_a_frame_with_no_display_maps_to_itself() -> None:
    """No display geometry means the screenshot is the display, in points."""
    built = Mapping.for_frame(frame(1000, 500))
    assert (built.shot_w, built.shot_h) == (1000, 500)
    assert (built.origin_x, built.origin_y) == (0.0, 0.0)
    assert (built.width_pt, built.height_pt) == (1000.0, 500.0)
    assert built.display_id == 0


def test_a_frame_on_a_second_display_keeps_that_display_origin() -> None:
    """A display to the left has a negative origin, and a click has to follow it."""
    display = DisplayGeometry(2, -1280.0, 120.0, 1280.0, 720.0, 2.0)
    built = Mapping.for_frame(frame(1280, 720, display))
    assert (built.origin_x, built.origin_y) == (-1280.0, 120.0)
    assert (built.width_pt, built.height_pt) == (1280.0, 720.0)
    assert built.display_id == 2


def test_a_pixel_maps_to_the_centre_of_that_pixel_in_points() -> None:
    """Half a pixel of offset: a click is the middle of the pixel, not its corner."""
    built = Mapping.for_frame(frame(1000, 500))
    assert built.to_global(0, 0) == (0.5, 0.5)
    assert built.to_global(999, 499) == (999.5, 499.5)


def test_a_pixel_outside_the_screenshot_is_clamped_to_the_edge() -> None:
    built = Mapping.for_frame(frame(1000, 500))
    assert built.to_global(-40, -40) == (0.5, 0.5)
    assert built.to_global(5000, 5000) == (999.5, 499.5)


def test_a_retina_screenshot_maps_to_points_not_backing_pixels() -> None:
    """2000x1000 pixels of a 1000x500 point display: a click at the middle is the middle."""
    display = DisplayGeometry(1, 0.0, 0.0, 1000.0, 500.0, 2.0)
    built = Mapping.for_frame(frame(2000, 1000, display))
    assert built.to_global(1000, 500) == (500.2, 250.2)  # (1000.5) * 1000 / 2000, rounded to 0.1
    assert built.to_shot(500.0, 250.0) == (1000, 500)


def test_a_global_point_off_this_display_is_none() -> None:
    display = DisplayGeometry(1, 100.0, 50.0, 800.0, 600.0, 1.0)
    built = Mapping.for_frame(frame(800, 600, display))
    assert built.to_shot(50.0, 50.0) is None  # left of and above this display
    assert built.to_shot(100.0, 50.0) == (0, 0)  # its own top-left corner


def test_a_scroll_delta_scales_the_same_way_a_point_does() -> None:
    display = DisplayGeometry(1, 0.0, 0.0, 1000.0, 500.0, 2.0)
    built = Mapping.for_frame(frame(2000, 1000, display))
    assert built.scale_delta(100, 100) == (50.0, 50.0)
