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
        # The ring's outer edge, ink halo included: the arrow's tip stops here.
        "ring_outer": ring + keyline + 1,
    }


@dataclass(frozen=True)
class ClickMark:
    """The arrow, the place it points at, and the offset between them.

    `aim` is the pixel in the image that must sit on the point the click uses - the
    ring's centre, which is the place. `tip` is where the arrow's own point ends,
    which is the ring's outer edge, and `offset` is tip minus aim, returned so the
    caller places the image at the aim point without doing arithmetic of its own.
    """

    image: Image.Image
    aim: tuple[int, int]
    tip: tuple[int, int]
    offset: tuple[int, int]
    scale: float = 1.0


# The arrow's axis, from its tip towards its tail: the pointer leans down-right,
# so its point meets the ring at the upper-left of the ring's edge.
_AXIS = (0.406, 0.914)


def click_mark(scale: float = 1.0) -> ClickMark:
    """Cream body, ink keyline, marigold ring on the aim point, arrow behind it.

    The ring marks the place and the arrow is the thing doing the clicking: the
    arrow's point stops at the ring's outer edge instead of sitting inside it, so
    the two shapes never overlap and the grammar reads at every scale.

    Drawn aliased on purpose, so every pixel is exactly a palette colour and a test
    can say so. The returned `aim` is the pixel that must sit on the point the
    click uses; the caller places the image at that point minus `aim`.
    """
    g = click_geometry(scale)
    length, half, key, outer = g["length"], g["half_width"], g["keyline"], g["ring_outer"]
    away = (round(_AXIS[0] * outer), round(_AXIS[1] * outer))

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

    # Draw on a generous canvas with the ring's centre well inside it, then crop to
    # the ink: the aim pixel is then read back from the crop instead of being
    # assumed, which is what keeps the ring exactly on the point at every scale.
    margin = outer + length + key + 6
    image = Image.new("RGBA", (margin * 2, margin * 2), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    centre = (margin, margin)
    tip_at = (centre[0] + away[0], centre[1] + away[1])

    # The ring: an ink disc, a marigold disc inside it, and the hole punched out, so
    # the band's width is exact and the ink halo is one shape rather than two arcs.
    for radius, colour in ((outer, INK), (outer - key - 1, MARIGOLD), (outer - 2 * (key + 1), (0, 0, 0, 0))):
        if radius > 0:
            draw.ellipse(
                (centre[0] - radius, centre[1] - radius, centre[0] + radius, centre[1] + radius), fill=colour
            )

    def at(points: list[tuple[int, int]], dx: int = 0, dy: int = 0) -> list[tuple[int, int]]:
        return [(tip_at[0] + x + dx, tip_at[1] + y + dy) for x, y in points]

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
    cropped = image.crop(box)
    aim = (centre[0] - box[0], centre[1] - box[1])
    tip = (tip_at[0] - box[0], tip_at[1] - box[1])
    return ClickMark(image=cropped, aim=aim, tip=tip, offset=(tip[0] - aim[0], tip[1] - aim[1]), scale=scale)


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
    return ClickMark(image=image, aim=mark.aim, tip=mark.tip, offset=mark.offset, scale=mark.scale)
