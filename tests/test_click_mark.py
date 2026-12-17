"""The click mark: palette-only pixels, an exact tip, a size rule and a fade.

The mark is pure drawing. It never decides where it goes, so these tests are about
what it looks like and what it refuses, not about coordinates - those are the aim
point's business and are tested there.

The mark is the pointer alone: a cream arrow with an ink keyline. There is no ring
around it, because the only marks the product has are the seven state marks and a
ring around the pointer would be an eighth.
"""

from __future__ import annotations

import pytest
from PIL import Image

from drishti.pill.point import (
    CLICK_FADE_MS,
    CLICK_HOLD_MS,
    INK,
    click_geometry,
    click_mark,
    fade_alpha,
    faded,
)
from drishti.pill import palette

CREAM_RGB = palette.rgb(palette.CREAM)
PALETTE_RGBS = {palette.rgb(colour) for colour in palette.PALETTE.values()}


def pixels(image: Image.Image) -> list[tuple[int, int, int, int]]:
    """The image's pixels as RGBA tuples, without Pillow's deprecated accessor."""
    raw = image.convert("RGBA").tobytes()
    return [(raw[i], raw[i + 1], raw[i + 2], raw[i + 3]) for i in range(0, len(raw), 4)]


def colours(image: Image.Image) -> set[tuple[int, int, int]]:
    """Every RGB in the image that is not fully transparent."""
    return {(r, g, b) for r, g, b, a in pixels(image) if a}


def highest_alpha(image: Image.Image) -> int:
    return max(alpha for *_, alpha in pixels(image))


def test_every_pixel_is_a_palette_colour() -> None:
    """Aliased drawing on purpose: no blend can sneak a colour onto the screen."""
    for scale in (1.0, 1.5, 2.0):
        assert colours(click_mark(scale).image) <= PALETTE_RGBS


def test_the_two_colours_are_the_ones_we_chose() -> None:
    used = colours(click_mark(1.0).image)
    assert used == {CREAM_RGB, palette.rgb(palette.INK)}
    assert CREAM_RGB == (251, 241, 222)
    assert INK[:3] == palette.rgb(palette.INK)


def test_no_marigold_is_drawn_anywhere() -> None:
    """The accent belongs to one state mark, not to the pointer."""
    for scale in (1.0, 1.5, 2.0):
        assert palette.rgb(palette.MARIGOLD) not in colours(click_mark(scale).image)


def test_the_tip_stands_on_the_aim_point() -> None:
    """The grammar: the arrow is the whole mark, and its point is the place.

    The tip pixel is cream and it is the only thing at the top of the mark apart
    from its own ink keyline, so the point the click uses is the arrow's own point.
    Nothing else is drawn above it: no ring, no halo, no badge.
    """
    for scale in (1.0, 1.5, 2.0):
        mark = click_mark(scale)
        geometry = click_geometry(scale)
        key, length = geometry["keyline"], geometry["length"]
        x, y = mark.tip
        assert mark.image.getpixel((x, y))[:3] == CREAM_RGB, "the tip is the arrow's point"
        assert y == key, "the tip sits inside the keyline and at the top of the mark"
        assert mark.image.getpixel((x, 0))[:3] == palette.rgb(palette.INK), "the keyline is the top of the mark"
        assert mark.image.size[1] == length + 2 * key + 1, "and nothing is drawn above it"


def test_the_shaft_hangs_below_the_tip() -> None:
    """A pointer leans one way: the body runs down from the point, not up."""
    mark = click_mark(1.0)
    x, y = mark.tip
    length = click_geometry(1.0)["length"]
    assert mark.image.getpixel((x, y + length - 1))[:3] == CREAM_RGB
    assert y == click_geometry(1.0)["keyline"], "the point is at the top, not in the middle"


def test_the_outline_does_not_thicken_with_the_monitor_scale() -> None:
    """A 2px ink line that scales becomes a black band at 200%."""
    assert [click_geometry(scale)["keyline"] for scale in (1.0, 1.25, 1.5, 2.0, 3.0)] == [2] * 5
    assert click_geometry(0.5)["keyline"] >= 1


@pytest.mark.parametrize("scale", [1.0, 1.25, 1.5, 2.0])
def test_a_bigger_scale_draws_a_bigger_mark(scale: float) -> None:
    small = click_geometry(1.0)
    big = click_geometry(scale)
    assert big["length"] >= small["length"]
    assert click_mark(scale).image.size[0] >= click_mark(1.0).image.size[0]


def test_the_geometry_never_rounds_away_to_nothing() -> None:
    tiny = click_geometry(0.01)
    assert tiny["length"] >= 6
    assert tiny["half_width"] >= 3
    assert tiny["keyline"] >= 1


def test_a_scale_of_zero_is_refused() -> None:
    with pytest.raises(ValueError):
        click_geometry(0.0)
    with pytest.raises(ValueError):
        click_geometry(-1.0)


def test_the_mark_is_opaque_while_the_click_goes_in() -> None:
    assert fade_alpha(-50) == 1.0  # before the click: already up
    assert fade_alpha(0) == 1.0
    assert fade_alpha(CLICK_HOLD_MS) == 1.0


def test_the_fade_is_a_straight_ramp_after_the_hold() -> None:
    half = fade_alpha(CLICK_HOLD_MS + CLICK_FADE_MS / 2)
    assert half == pytest.approx(0.5)
    assert fade_alpha(CLICK_HOLD_MS + CLICK_FADE_MS) == 0.0
    assert fade_alpha(CLICK_HOLD_MS + CLICK_FADE_MS + 5000) == 0.0


def test_the_fade_never_goes_up_and_never_leaves_zero_one() -> None:
    values = [fade_alpha(step) for step in range(-100, int(CLICK_HOLD_MS + CLICK_FADE_MS) + 200, 10)]
    assert all(0.0 <= value <= 1.0 for value in values)
    assert all(later <= earlier for earlier, later in zip(values, values[1:]))


def test_a_faded_mark_keeps_its_colours_and_only_loses_opacity() -> None:
    mark = click_mark(1.0)
    half = faded(mark, 0.5)
    assert colours(half.image) <= PALETTE_RGBS
    assert colours(half.image) == colours(mark.image)
    assert half.tip == mark.tip
    brightest = highest_alpha(half.image)
    assert brightest == pytest.approx(round(255 * 0.5), abs=1)


def test_a_fade_of_zero_leaves_nothing_behind() -> None:
    gone = faded(click_mark(1.0), 0.0)
    assert colours(gone.image) == set()
    assert highest_alpha(gone.image) == 0
