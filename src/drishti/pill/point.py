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
CLICK_RING = 18  # ring radius: twice the arrow's head, so the tip sits inside it
CLICK_KEYLINE = 2  # the ink outline that keeps cream legible on a light page
CLICK_BAND = 3  # the ring's marigold band, which may scale where the keyline may not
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
    # The outline does not scale: a 2px ink line at 100% becomes a black band at
    # 200% if it does, and the mark stops looking crisp. The body and the ring's
    # band do scale, because they are shapes rather than lines.
    keyline = min(2, max(1, round(CLICK_KEYLINE)))
    ring = max(6, round(CLICK_RING * scale))
    return {
        "length": max(6, round(CLICK_BASE * scale)),
        "half_width": max(3, round(CLICK_HALF_WIDTH * scale)),
        "ring": ring,
        "band": max(2, round(CLICK_BAND * scale)),
        "keyline": keyline,
    }


@dataclass(frozen=True)
class ClickMark:
    """The arrow, and the pixel in it that must sit on the aim point.

    `tip` is both: the arrow's point and the ring's centre, because the ring marks
    the place and the arrow is standing in it. The caller places the image at the
    point the click uses minus `tip`.
    """

    image: Image.Image
    tip: tuple[int, int]
    scale: float = 1.0


def click_mark(scale: float = 1.0) -> ClickMark:
    """Cream arrow, ink keyline, marigold ring around the same pixel.

    The ring marks the place and the arrow stands in it: the tip is exactly on the
    aim point, and the ring is twice the arrow's head, so the tip sits inside a
    circle with empty space around it rather than filling it. A ring that hugs the
    tip reads as a lollipop; a ring that clears it reads as a target.

    Drawn aliased on purpose, so every pixel is exactly a palette colour and a test
    can say so. The returned `tip` is the pixel that must sit on the point the
    click uses; the caller places the image at that point minus `tip`.
    """
    g = click_geometry(scale)
    length, half, key, ring, band = g["length"], g["half_width"], g["keyline"], g["ring"], g["band"]

    # A classic pointer, relative to its own tip: the tip, down the left edge, a
    # notch for the tail, and back up the right edge.
    body = [
        (0, 0),
        (0, length),
        (round(length * 0.30), round(length * 0.72)),
        (round(length * 0.50), length),
        (round(length * 0.66), round(length * 0.92)),
        (round(length * 0.44), round(length * 0.64)),
        (half, round(length * 0.52)),
    ]

    # Draw on a generous canvas with the aim point well inside it, then crop to the
    # ink: the tip pixel is read back from the crop instead of being assumed, which
    # is what keeps the ring exactly on the point at every scale.
    margin = ring + key + length + 6
    image = Image.new("RGBA", (margin * 2, margin * 2), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    centre = (margin, margin)

    # The ring: an ink disc, a marigold disc inside it, and the hole punched out, so
    # the band's width is exact and the halo is one shape rather than two arcs.
    outer = ring + key
    for radius, colour in ((outer, INK), (ring, MARIGOLD), (ring - band, (0, 0, 0, 0))):
        if radius > 0:
            draw.ellipse(
                (centre[0] - radius, centre[1] - radius, centre[0] + radius, centre[1] + radius), fill=colour
            )

    def at(points: list[tuple[int, int]], dx: int = 0, dy: int = 0) -> list[tuple[int, int]]:
        return [(centre[0] + x + dx, centre[1] + y + dy) for x, y in points]

    # The keyline: the body in ink at every offset within `key`, then the body in
    # cream on top. Aliased, so the pixels stay palette colours.
    for dx in range(-key, key + 1):
        for dy in range(-key, key + 1):
            if dx or dy:
                draw.polygon(at(body, dx, dy), fill=INK)
    draw.polygon(at(body), fill=CREAM)

    box = image.getbbox()
    if box is None:  # pragma: no cover - a mark with no ink is a bug, not a state
        raise ValueError("the click mark drew nothing")
    tip = (centre[0] - box[0], centre[1] - box[1])
    return ClickMark(image=image.crop(box), tip=tip, scale=scale)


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
