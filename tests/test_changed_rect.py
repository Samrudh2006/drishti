"""The changed region, and the brain's rule for what counts as small."""

from __future__ import annotations

from PIL import Image, ImageDraw

from drishti.changed_rect import area_fraction, changed_rect, is_small


def blank(shade: int = 240) -> Image.Image:
    return Image.new("RGB", (1280, 720), (shade, shade, shade))


def with_box(box: tuple[int, int, int, int], shade: int = 20) -> Image.Image:
    image = blank()
    ImageDraw.Draw(image).rectangle(box, fill=(shade, shade, shade))
    return image


def test_identical_frames_have_no_changed_region() -> None:
    assert changed_rect(blank(), blank()) == []


def test_a_cursor_sized_change_is_found_and_is_small() -> None:
    """A caret or cursor is about 8x20 px: it must not cost a model turn."""
    after = with_box((600, 300, 608, 320))
    rect = changed_rect(blank(), after)
    assert rect is not None
    assert rect[0] <= 600 and rect[1] <= 300
    assert rect[0] + rect[2] >= 608 and rect[1] + rect[3] >= 320
    assert is_small(rect, 1280, 720) is True
    assert area_fraction(rect, 1280, 720) < 0.01


def test_a_dialog_sized_change_is_not_small() -> None:
    after = with_box((400, 200, 700, 450))
    rect = changed_rect(blank(), after)
    assert rect is not None
    assert is_small(rect, 1280, 720) is False


def test_a_full_frame_change_is_not_small() -> None:
    rect = changed_rect(blank(), blank(20))
    assert rect is not None
    assert is_small(rect, 1280, 720) is False


def test_a_resized_capture_region_has_no_rectangle() -> None:
    assert changed_rect(blank(), Image.new("RGB", (800, 600), (0, 0, 0))) is None


def test_the_rule_matches_the_brains() -> None:
    """brain/loop.py: rect[2]*rect[3] < replan_min_area * w * h."""
    for rect in ([10, 10, 40, 30], [0, 0, 400, 300], [0, 0, 1, 1], []):
        for min_area in (0.002, 0.004, 0.02):
            expected = bool(rect) and rect[2] * rect[3] < min_area * 1280 * 720
            assert is_small(rect, 1280, 720, min_area) == expected


def test_missing_or_broken_rect_is_not_small() -> None:
    assert is_small(None, 1280, 720) is False
    assert is_small([1, 2], 1280, 720) is False
