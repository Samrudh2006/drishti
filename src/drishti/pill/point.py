"""The click mark: the pointer that says where a click is about to land.

It lives beside the pill because it is the brand, not an annotation of the screen:
the same cream on ink, the same marigold for live action, drawn from the palette
sheet so no colour can drift in by eye. `annotate.py` is deliberately kept free of
the brand - ink over someone's screen is about the thing being explained - and a
test holds that line, so the mark is here instead.

It is pure drawing. It never decides where it goes: it returns an image and the
pixel in it that must sit on the aim point, and the caller that already knows the
point places it. Two sources of truth for a coordinate is how an arrow ends up
lying about a click.
"""

from __future__ import annotations

from dataclasses import dataclass

from PIL import Image, ImageDraw

from . import palette

INK = (*palette.rgb(palette.INK), 255)
CREAM = (*palette.rgb(palette.CREAM), 255)
MARIGOLD = (*palette.rgb(palette.MARIGOLD), 255)

CLICK_BASE = 22  # the arrow's length at scale 1.0, in physical pixels
CLICK_HALF_WIDTH = 7
CLICK_RING = 10  # radius of the ring centred on the aim point
CLICK_KEYLINE = 2  # the ink outline that keeps cream legible on a light page
CLICK_HOLD_MS = 300.0  # fully opaque while the click goes in
CLICK_FADE_MS = 450.0  # then out, long enough to follow with the eye


def click_geometry(scale: float = 1.0) -> dict[str, int]:
    """The mark's measurements at a monitor's scale factor, in whole pixels.

    `scale` is the monitor's DPI scale, passed in rather than read here: the pure
    part stays testable off Windows, and the caller that knows which monitor the
    point is on supplies it.
    """
    if scale <= 0:
        raise ValueError("scale must be positive")
    keyline = max(1, round(CLICK_KEYLINE * scale))
    ring = max(4, round(CLICK_RING * scale))
    return {
        "length": max(6, round(CLICK_BASE * scale)),
        "half_width": max(3, round(CLICK_HALF_WIDTH * scale)),
        "ring": ring,
        "keyline": keyline,
        "pad": ring + keyline + 2,
    }


@dataclass(frozen=True)
class ClickMark:
    """The arrow, and the pixel in it that must sit on the aim point."""

    image: Image.Image
    tip: tuple[int, int]
    scale: float = 1.0


def click_mark(scale: float = 1.0) -> ClickMark:
    """Cream body, ink keyline, marigold ring at the tip.

    Drawn aliased on purpose, so every pixel is exactly a palette colour and a test
    can say so. The returned `tip` is where the arrow points; the caller places the
    image at the aim point minus that offset.
    """
    g = click_geometry(scale)
    pad, length, half, key = g["pad"], g["length"], g["half_width"], g["keyline"]
    tip = (pad, pad)

    # A classic pointer, relative to its tip: the tip, down the left edge, a notch
    # for the tail, and back up the right edge.
    body = [
        (0, 0),
        (0, length),
        (round(length * 0.30), round(length * 0.72)),
        (round(length * 0.50), length),
        (round(length * 0.66), round(length * 0.92)),
        (round(length * 0.44), round(length * 0.64)),
        (half, round(length * 0.52)),
    ]

    ring_r = g["ring"]
    side = pad * 2 + max(length, ring_r * 2)
    image = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    def at(points: list[tuple[int, int]], dx: int = 0, dy: int = 0) -> list[tuple[int, int]]:
        return [(tip[0] + x + dx, tip[1] + y + dy) for x, y in points]

    # The ring first, so the arrow's keyline reads on top of it: a marigold band
    # with an ink halo, centred on the aim point.
    draw.ellipse(
        (tip[0] - ring_r, tip[1] - ring_r, tip[0] + ring_r, tip[1] + ring_r), outline=INK, width=key + 1
    )
    inset = key + 1
    draw.ellipse(
        (tip[0] - ring_r + inset, tip[1] - ring_r + inset, tip[0] + ring_r - inset, tip[1] + ring_r - inset),
        outline=MARIGOLD,
        width=key,
    )

    # The keyline: the body in ink at every offset within `key`, then the body in
    # cream on top. Aliased, so the pixels stay palette colours.
    for dx in range(-key, key + 1):
        for dy in range(-key, key + 1):
            if dx or dy:
                draw.polygon(at(body, dx, dy), fill=INK)
    draw.polygon(at(body), fill=CREAM)
    return ClickMark(image=image, tip=tip, scale=scale)


def fade_alpha(elapsed_ms: float, *, hold_ms: float = CLICK_HOLD_MS, fade_ms: float = CLICK_FADE_MS) -> float:
    """How opaque the mark is `elapsed_ms` after the click: 1, then a ramp, then 0.

    Before the click has happened (a negative elapsed time) it is already fully
    opaque: the mark goes up first and the click lands under it.
    """
    if fade_ms <= 0:
        return 1.0 if elapsed_ms < hold_ms else 0.0
    if elapsed_ms <= hold_ms:
        return 1.0
    return max(0.0, min(1.0, 1.0 - (elapsed_ms - hold_ms) / fade_ms))


def faded(mark: ClickMark, alpha: float) -> ClickMark:
    """The same mark at a lower opacity. RGB is untouched, so the palette still holds."""
    alpha = max(0.0, min(1.0, alpha))
    image = mark.image.copy()
    image.putalpha(image.getchannel("A").point(lambda value: round(value * alpha)))
    return ClickMark(image=image, tip=mark.tip, scale=mark.scale)
