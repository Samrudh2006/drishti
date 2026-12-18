"""The frame is averaged down, not sampled down, and every mode still lands.

Two things are pinned here and both are load-bearing for what the model sees:

* a downscale is an **area average**. A sampled one throws away whole glyph
  strokes on a 4K screen, and the model then reads a sentence it cannot see. The
  integer case is checked against `Image.reduce` exactly, which is also what makes
  this test fail if the resize filter is ever changed back to one that samples.
* every image mode a frame has ever arrived in still comes out at the right size.
  `Image.reduce` refuses palette and bilevel images, so those modes take the
  single-step route; a guard that forgot them would be a crash in the capture
  thread, which is the one place a crash stops the product silently.

The numbers behind the change are in `scripts/bench_capture.py`.
"""

from __future__ import annotations

from PIL import Image

from drishti.capture import gate


def checkerboard(width: int, height: int, square: int) -> Image.Image:
    """Black and white squares, so an average and a sample give different answers."""
    img = Image.new("RGB", (width, height), "white")
    px = img.load()
    for y in range(height):
        for x in range(width):
            if ((x // square) + (y // square)) % 2:
                px[x, y] = (0, 0, 0)
    return img


def test_a_whole_number_downscale_is_the_box_average() -> None:
    """3840 to 1280 is a factor of three, so it is exactly `reduce(3)`."""
    img = checkerboard(3840, 2160, 24)
    out = gate.downscale(img, 1280)
    assert out.size == (1280, 720)
    assert out.tobytes() == img.reduce(3).tobytes(), "the integer case is a plain box average"


def test_a_fractional_downscale_is_the_box_filter() -> None:
    """1920 to 1280 is one and a half: no whole factor, so BOX finishes the ratio."""
    img = checkerboard(1920, 1080, 8)
    out = gate.downscale(img, 1280)
    assert out.size == (1280, 720)
    assert out.tobytes() == img.resize((1280, 720), Image.Resampling.BOX).tobytes()


def test_the_thumbnail_averages_rather_than_samples() -> None:
    """A fine checkerboard averages to one grey, where a sample would be stripes."""
    thumb = gate.thumbnail(checkerboard(384, 240, 2))
    assert thumb.size == gate.THUMB
    greys = thumb.tobytes()
    assert min(greys) == max(greys), "every block holds two squares, so every block averages to the same grey"


def test_a_palette_frame_downscales_and_thumbnails() -> None:
    """Pillow cannot reduce a palette image, and a frame must not crash for it."""
    img = Image.new("P", (3840, 2160))
    assert gate.downscale(img, 1280).size == (1280, 720)
    assert gate.thumbnail(img).size == gate.THUMB


def test_a_bilevel_frame_downscales_and_thumbnails() -> None:
    img = Image.new("1", (3840, 2160), 1)
    assert gate.downscale(img, 1280).size == (1280, 720)
    assert gate.thumbnail(img).size == gate.THUMB


def test_a_downscaled_frame_that_has_not_changed_still_scores_nothing() -> None:
    """The gate compares what it is given, and the same screen scores zero twice."""
    img = checkerboard(3840, 2160, 24)
    small = gate.downscale(img, 1280)
    assert gate.diff_score(gate.thumbnail(small), gate.thumbnail(gate.downscale(img, 1280))) == 0.0


def test_a_frame_that_fits_is_never_copied_or_averaged() -> None:
    img = Image.new("RGB", (800, 600), "white")
    assert gate.downscale(img, 1280) is img
