"""The icon builder: every Windows size in one file, from his two drawings."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path("scripts").resolve()))

from make_icons import SIZES, TIGHT, build  # noqa: E402


def drawings(tmp_path: Path) -> tuple[Path, Path]:
    """Two drawings with a distinctive corner pixel, so each frame says where it came from."""
    tile = tmp_path / "tile.png"
    Image.new("RGBA", (200, 200), (251, 241, 222, 255)).save(tile)
    tight = tmp_path / "eye-tight.png"
    Image.new("RGBA", (120, 120), (30, 91, 69, 255)).save(tight)
    return tile, tight


def frame(icon: Path, size: int) -> Image.Image:
    with Image.open(icon) as opened:
        opened.size = (size, size)
        opened.load()
        return opened.convert("RGBA")


def test_every_size_windows_asks_for_is_in_the_file(tmp_path: Path) -> None:
    tile, tight = drawings(tmp_path)
    target = build(tmp_path / "icons", tile=tile, tight=tight)
    assert target.is_file()
    with Image.open(target) as icon:
        assert set(icon.info.get("sizes", set())) == {(size, size) for size in SIZES}


def test_the_small_sizes_take_the_tight_crop(tmp_path: Path) -> None:
    tile, tight = drawings(tmp_path)
    target = build(tmp_path / "icons", tile=tile, tight=tight)
    for size in TIGHT:
        assert frame(target, size).getpixel((size // 2, size // 2)) == (30, 91, 69, 255), (
            f"the {size} frame should be the tight crop, not the whole tile"
        )


def test_the_larger_sizes_take_the_whole_tile(tmp_path: Path) -> None:
    tile, tight = drawings(tmp_path)
    target = build(tmp_path / "icons", tile=tile, tight=tight)
    for size in (32, 48, 64, 128, 256):
        assert frame(target, size).getpixel((size // 2, size // 2)) == (251, 241, 222, 255), (
            f"the {size} frame should be the whole tile"
        )


def test_a_missing_drawing_is_reported_not_invented(tmp_path: Path) -> None:
    tile, tight = drawings(tmp_path)
    with pytest.raises(FileNotFoundError):
        build(tmp_path / "icons", tile=tile, tight=tmp_path / "nothing-here.png")
    with pytest.raises(FileNotFoundError):
        build(tmp_path / "icons", tile=tmp_path / "nothing-here.png", tight=tight)
