"""The shipped icon: every Windows size, and the drawing each size came from."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path("scripts").resolve()))

from make_icons import SIZES, TIGHT, TIGHT_CROP, TILE  # noqa: E402

ICON = Path("packaging/icons/drishti.ico")


def frame(size: int, icon: Path = ICON) -> Image.Image:
    with Image.open(icon) as opened:
        opened.size = (size, size)
        opened.load()
        return opened.convert("RGBA")


def mean_difference(a: Image.Image, b: Image.Image) -> float:
    """How far apart two same-size frames are, 0 (identical) to 255."""
    left = a.convert("RGB").tobytes()
    right = b.convert("RGB").tobytes()
    return sum(abs(x - y) for x, y in zip(left, right)) / len(left)


def downscaled(path: Path, size: int) -> Image.Image:
    with Image.open(path) as opened:
        return opened.convert("RGBA").resize((size, size), Image.LANCZOS)


def test_the_icon_ships_in_the_repository() -> None:
    assert ICON.is_file(), "packaging/icons/drishti.ico is missing"


def test_the_drawings_it_is_built_from_ship_too() -> None:
    assert TILE.is_file(), f"his eye tile is missing: {TILE}"
    assert TIGHT_CROP.is_file(), f"the tight crop is missing: {TIGHT_CROP}"


def test_it_carries_every_size_windows_asks_for() -> None:
    with Image.open(ICON) as icon:
        sizes = {size for size in icon.info.get("sizes", set())}
    assert sizes == {(size, size) for size in SIZES}


def test_the_large_sizes_are_his_whole_tile() -> None:
    """32 and up carry the tile itself, so the app icon is his drawing, not a redraw."""
    for size in (32, 48, 64, 128, 256):
        assert mean_difference(frame(size), downscaled(TILE, size)) < 6, f"{size} is not his tile"


def test_the_smallest_sizes_are_his_eye_filling_the_frame() -> None:
    """16 and 24 carry the tight crop: the whole tile at 16 is a dark blob."""
    for size in TIGHT:
        assert mean_difference(frame(size), downscaled(TIGHT_CROP, size)) < 6, (
            f"{size} is not the tight crop"
        )


def test_the_small_sizes_are_not_the_whole_tile() -> None:
    """The reason the crop exists: at 16 the whole tile does not read as his eye.

    This is the assertion that fails if someone drops the crop and scales the tile down.
    """
    for size in TIGHT:
        assert mean_difference(frame(size), downscaled(TILE, size)) > 12, (
            f"{size} is the whole tile, not the crop"
        )


def test_the_icon_has_a_transparent_or_solid_ground_not_a_hole() -> None:
    assert frame(256).getpixel((128, 128))[3] > 0


@pytest.mark.parametrize("size", SIZES)
def test_every_frame_is_square_and_the_right_size(size: int) -> None:
    assert frame(size).size == (size, size)
