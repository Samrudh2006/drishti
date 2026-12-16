"""The click mark: palette-only pixels, an exact tip, a size rule and a fade.

The mark is pure drawing. It never decides where it goes, so these tests are about
what it looks like and what it refuses, not about coordinates - those are the aim
point's business and are tested there.
"""

from __future__ import annotations

import pytest
from PIL import Image

from drishti.pill.point import (
    CLICK_FADE_MS,
    CLICK_HOLD_MS,
    INK,
    MARIGOLD,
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


def test_the_three_colours_are_the_ones_we_chose() -> None:
    used = colours(click_mark(1.0).image)
    assert used == {CREAM_RGB, palette.rgb(palette.INK), palette.rgb(palette.MARIGOLD)}
    assert CREAM_RGB == (251, 241, 222)
    assert INK[:3] == palette.rgb(palette.INK)
    assert MARIGOLD[:3] == palette.rgb(palette.MARIGOLD)


def test_the_ring_marks_the_place_and_the_arrow_stops_at_its_edge() -> None:
    """The grammar: the ring is where, the arrow is what. They never overlap.

    The aim pixel is the ring's centre, so it is empty - the hole in the band. The
    arrow's own point lands on the ring's outer edge, one ring radius away, not
    inside it. That is what stopped the two shapes reading as one blob at 100%.
    """
    for scale in (1.0, 1.5, 2.0):
        mark = click_mark(scale)
        g = click_geometry(scale)
        assert mark.image.getpixel(mark.aim)[3] == 0, "the place itself is empty"
        assert mark.image.getpixel(mark.tip)[:3] == CREAM_RGB, "the arrow's point is cream"
        distance = (mark.offset[0] ** 2 + mark.offset[1] ** 2) ** 0.5
        assert distance == pytest.approx(g["ring_outer"], abs=1.5)


def test_the_offset_is_the_tip_minus_the_aim_point() -> None:
    """Returned so the caller places the image at the aim point and computes nothing."""
    for scale in (1.0, 1.5, 2.0):
        mark = click_mark(scale)
        assert mark.offset == (mark.tip[0] - mark.aim[0], mark.tip[1] - mark.aim[1])
        assert mark.offset[0] > 0 and mark.offset[1] > 0, "the arrow leans down-right"


def test_the_aim_point_has_room_around_it_for_the_whole_ring() -> None:
    mark = click_mark(1.0)
    outer = click_geometry(1.0)["ring_outer"]
    assert mark.aim[0] >= outer and mark.aim[1] >= outer


@pytest.mark.parametrize("scale", [1.0, 1.25, 1.5, 2.0])
def test_a_bigger_scale_draws_a_bigger_mark(scale: float) -> None:
    small = click_geometry(1.0)
    big = click_geometry(scale)
    assert big["length"] >= small["length"]
    assert big["ring"] >= small["ring"]
    assert click_mark(scale).image.size[0] >= click_mark(1.0).image.size[0]


def test_the_geometry_never_rounds_away_to_nothing() -> None:
    tiny = click_geometry(0.01)
    assert tiny["length"] >= 6
    assert tiny["half_width"] >= 3
    assert tiny["ring"] >= 4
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
    assert (half.aim, half.tip, half.offset) == (mark.aim, mark.tip, mark.offset)
    brightest = highest_alpha(half.image)
    assert brightest == pytest.approx(round(255 * 0.5), abs=1)


def test_a_fade_of_zero_leaves_nothing_behind() -> None:
    gone = faded(click_mark(1.0), 0.0)
    assert colours(gone.image) == set()
    assert highest_alpha(gone.image) == 0
