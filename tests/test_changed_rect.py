"""The changed region, and the brain's rule for what counts as small."""

from __future__ import annotations

from PIL import Image, ImageDraw

from drishti.changed_rect import (
    area_fraction,
    changed_rect,
    clamp,
    decide,
    from_dirty_rects,
    is_small,
    union,
)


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


# ---------------------------------------------------------------- composition


def test_union_of_two_rects_is_their_bounding_box() -> None:
    assert union([0, 0, 10, 10], [20, 20, 5, 5]) == [0, 0, 25, 25]


def test_union_with_nothing_is_the_other_one() -> None:
    assert union(None, [4, 5, 6, 7]) == [4, 5, 6, 7]
    assert union([4, 5, 6, 7], None) == [4, 5, 6, 7]
    assert union([], [4, 5, 6, 7]) == [4, 5, 6, 7]


def test_clamp_keeps_a_rect_inside_the_frame() -> None:
    assert clamp([-10, -10, 40, 40], 100, 100) == [0, 0, 30, 30]
    assert clamp([200, 200, 10, 10], 100, 100) == []


def test_dirty_rects_are_preferred_and_the_cursor_is_added() -> None:
    rect = from_dirty_rects([[100, 100, 20, 20]], cursor=[400, 300, 2, 20], width=1280, height=720)
    assert rect is not None
    assert rect[0] == 100 and rect[1] == 100
    assert rect[0] + rect[2] >= 402 and rect[1] + rect[3] >= 320


def test_no_dirty_rects_but_a_moved_cursor_is_still_a_change() -> None:
    rect = from_dirty_rects([], cursor=[10, 10, 2, 20], width=1280, height=720)
    assert rect == [10, 10, 2, 20]


def test_no_dirty_rects_and_no_cursor_is_no_change() -> None:
    assert from_dirty_rects([], width=1280, height=720) == []


def test_a_backend_without_dirty_rects_says_so() -> None:
    assert from_dirty_rects(None, width=1280, height=720) is None


def test_decide_uses_the_luma_path_when_there_are_no_dirty_rects() -> None:
    rect = decide(blank(), with_box((600, 300, 608, 320)), cursor=[0, 0, 2, 20])
    assert rect is not None and rect != []
    # the caret is found and the cursor at the origin joins the union
    assert rect[0] == 0 and rect[1] == 0
    assert rect[0] + rect[2] >= 608 and rect[1] + rect[3] >= 320


def test_decide_without_a_previous_frame_cannot_compare() -> None:
    assert decide(None, blank()) is None
