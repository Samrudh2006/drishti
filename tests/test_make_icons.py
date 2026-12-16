"""The icon builder: every Windows size in one file, drawn frames kept as drawn."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path("scripts").resolve()))

from make_icons import SIZES, build, find_frame  # noqa: E402


def brand_folder(tmp_path: Path, *, drawn: bool = True) -> Path:
    folder = tmp_path / "brand" / "png" / "app-icon"
    folder.mkdir(parents=True)
    Image.new("RGBA", (512, 512), (233, 161, 59, 255)).save(folder / "app-icon-256.png")
    if drawn:
        # A drawn 16 frame with a distinctive pixel, so it can be told apart from a
        # downscale of the big one.
        small = Image.new("RGBA", (16, 16), (21, 27, 43, 255))
        small.putpixel((0, 0), (194, 64, 46, 255))
        small.save(folder / "app-icon-16.png")
        small24 = Image.new("RGBA", (24, 24), (21, 27, 43, 255))
        small24.putpixel((0, 0), (30, 91, 69, 255))
        small24.save(folder / "app-icon-24.png")
    return tmp_path / "brand"


def test_every_size_windows_asks_for_is_in_the_file(tmp_path: Path) -> None:
    target = build(brand_folder(tmp_path), tmp_path / "icons")
    assert target.is_file()
    with Image.open(target) as icon:
        assert set(icon.info.get("sizes", set())) == {(size, size) for size in SIZES}


def test_the_drawn_small_frames_are_kept_rather_than_downscaled(tmp_path: Path) -> None:
    target = build(brand_folder(tmp_path), tmp_path / "icons")
    with Image.open(target) as icon:
        icon.size = (16, 16)
        icon.load()
        assert icon.convert("RGBA").getpixel((0, 0)) == (194, 64, 46, 255), (
            "the 16 frame should be the drawn one, not a shrink of the 256"
        )


def test_without_drawn_frames_the_largest_is_downscaled(tmp_path: Path) -> None:
    target = build(brand_folder(tmp_path, drawn=False), tmp_path / "icons")
    with Image.open(target) as icon:
        icon.size = (16, 16)
        icon.load()
        assert icon.convert("RGBA").size == (16, 16)


def test_a_missing_brand_folder_is_reported_not_invented(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        build(tmp_path / "nothing-here", tmp_path / "icons")


def test_the_frame_names_the_brand_folder_may_use_are_all_looked_for(tmp_path: Path) -> None:
    folder = tmp_path / "frames"
    folder.mkdir()
    (folder / "16x16.png").write_bytes(b"x")
    assert find_frame(folder, 16) is not None
    assert find_frame(folder, 32) is None
