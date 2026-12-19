"""A font that exists on the machine running the test, the way the product finds one.

The two picture helpers used to open `/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf` by
name. On Windows that path does not exist, so Pillow raised `OSError: cannot open resource`
before the test could ask tesseract anything, and three OCR tests failed for a reason that had
nothing to do with OCR.

`drishti.pill.draw.font` already solves this for the product with a candidate list and a
built-in fallback. The tests use the same list, so a test never carries a path that belongs to
one platform, and the picture it renders is drawn with the font a person would actually see.
"""

from __future__ import annotations

from PIL import ImageFont

# The same candidates, in the same order, as `drishti.pill.draw._FONT_CANDIDATES`.
CANDIDATES = (
    "C:/Windows/Fonts/segoeui.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
)


def ui_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """The first font this machine has, or Pillow's built-in one."""
    for path in CANDIDATES:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size)
    except TypeError:  # Pillow < 10.1
        return ImageFont.load_default()
