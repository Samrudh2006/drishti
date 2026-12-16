"""Pixel-to-absolute mapping, round trip, and key parsing."""

from __future__ import annotations

import pytest

from drishti.geometry import (
    KeyParseError,
    clamp_point,
    from_absolute,
    parse_keys,
    to_absolute,
    utf16_units,
)


def test_the_centre_of_the_desktop_maps_to_the_middle_of_the_range() -> None:
    dx, dy = to_absolute(960, 540, 0, 0, 1920, 1080)
    assert 32000 <= dx <= 33535
    assert 32000 <= dy <= 33535


def test_a_negative_origin_offsets_the_mapping() -> None:
    # A second monitor to the left: x runs from -1920 to 1920.
    dx, _ = to_absolute(-1920, 0, -1920, 0, 3840, 1080)
    assert dx == 0
    dx, _ = to_absolute(1920, 0, -1920, 0, 3840, 1080)
    assert dx == 65535


def test_round_trip_is_within_a_pixel() -> None:
    for x, y in ((0, 0), (500, 300), (1919, 1079)):
        dx, dy = to_absolute(x, y, 0, 0, 1920, 1080)
        back = from_absolute(dx, dy, 0, 0, 1920, 1080)
        assert abs(back[0] - x) <= 1 and abs(back[1] - y) <= 1


def test_a_degenerate_desktop_is_refused() -> None:
    with pytest.raises(ValueError):
        to_absolute(1, 1, 0, 0, 1, 1)


def test_clamping_keeps_points_on_screen() -> None:
    assert clamp_point(-5, 9999, 100, 100) == (0, 99)


def test_key_combos_parse_in_order() -> None:
    assert parse_keys("ctrl+shift+s") == [0x11, 0x10, 0x53]
    assert parse_keys("Enter") == [0x0D]
    assert parse_keys("ctrl++") == [0x11, 0xBB]


def test_an_unknown_key_is_an_error_not_a_guess() -> None:
    with pytest.raises(KeyParseError):
        parse_keys("ctrl+banana")
    with pytest.raises(KeyParseError):
        parse_keys("")


def test_utf16_units_cover_non_bmp_characters() -> None:
    assert utf16_units("a") == [0x61]
    assert len(utf16_units("😀")) == 2
    assert utf16_units("న")[0] > 0
