"""The shipped icon: every Windows size, and the small ones drawn rather than shrunk."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path("scripts").resolve()))

from make_icons import DRAWN, SIZES  # noqa: E402

ICON = Path("packaging/icons/drishti.ico")


def test_the_icon_ships_in_the_repository() -> None:
    assert ICON.is_file(), "packaging/icons/drishti.ico is missing"


def test_it_carries_every_size_windows_asks_for() -> None:
    with Image.open(ICON) as icon:
        sizes = {size for size in icon.info.get("sizes", set())}
    assert sizes == {(size, size) for size in SIZES}


def test_the_small_sizes_are_the_drawn_frames() -> None:
    """16, 24, 32 and 48 must not be a shrunken 1024: the second peak vanishes."""
    assert DRAWN == (16, 24, 32, 48)
    with Image.open(ICON) as icon:
        icon.size = (48, 48)
        icon.load()
        frame = icon.convert("RGBA")
    # The marigold ground is there, and the ink mark covers a real part of it.
    histogram = frame.convert("RGB").histogram()
    red = histogram[0:256]
    ink = sum(red[:60])
    assert 200 < ink < 48 * 48 * 0.9, f"the 48 frame looks wrong: {ink} ink pixels"


def test_the_icon_has_a_transparent_or_solid_ground_not_a_hole() -> None:
    with Image.open(ICON) as icon:
        icon.size = (256, 256)
        icon.load()
        frame = icon.convert("RGBA")
    assert frame.getpixel((128, 128))[3] > 0


@pytest.mark.parametrize("size", SIZES)
def test_every_frame_is_square_and_the_right_size(size: int) -> None:
    with Image.open(ICON) as icon:
        icon.size = (size, size)
        icon.load()
        assert icon.convert("RGBA").size == (size, size)
