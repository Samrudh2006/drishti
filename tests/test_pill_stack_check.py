"""What the pill's stacking check concludes, and from which facts.

The Windows half of `scripts/ci/pill_stack_check.py` cannot run here. What can run is the
part that decides: three facts in, one verdict and one sentence out, so that a run on the
runner says which of three different defects it found instead of "the pill is not painted".
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("pill_stack_check_under_test", ROOT / "scripts/ci/pill_stack_check.py")
assert SPEC is not None and SPEC.loader is not None
check = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check)

TOPMOST = 0x00000008


def window(klass: str, *, visible: bool = True, topmost: bool = False, hwnd: int = 1) -> dict[str, Any]:
    return {"hwnd": hwnd, "class": klass, "visible": visible, "topmost": topmost}


def test_the_topmost_bit_is_read_from_the_extended_style() -> None:
    assert check.is_topmost(TOPMOST) is True
    assert check.is_topmost(TOPMOST | 0x00080000) is True  # layered as well
    assert check.is_topmost(0x00080000) is False
    assert check.is_topmost(0) is False


def test_only_a_visible_non_topmost_window_can_cover_the_pill() -> None:
    above = [
        window("Notepad", hwnd=1),
        window("Ghost", visible=False, hwnd=2),
        window("TaskMgr", topmost=True, hwnd=3),
    ]
    assert [w["hwnd"] for w in check.covering(above)] == [1]


def test_a_pill_that_is_not_topmost_fails_and_says_so() -> None:
    ok, sentence = check.judgement(False, [], 0.9)
    assert not ok
    assert "not topmost" in sentence


def test_a_pill_that_is_topmost_but_covered_fails_and_names_the_window() -> None:
    ok, sentence = check.judgement(True, [window("Notepad", hwnd=42)], 0.9)
    assert not ok
    assert "Notepad" in sentence and "42" in sentence


def test_a_topmost_pill_with_nothing_above_it_passes_on_its_pixels() -> None:
    ok, sentence = check.judgement(True, [window("TaskMgr", topmost=True)], 0.6)
    assert ok
    assert "painted over the window in front" in sentence


def test_a_pill_whose_rectangle_did_not_change_fails_even_though_the_z_order_is_right() -> None:
    ok, sentence = check.judgement(True, [], 0.01)
    assert not ok
    assert "not on the screen it claims" in sentence


def test_the_changed_fraction_counts_pixels_not_pictures() -> None:
    from PIL import Image

    white = Image.new("RGB", (100, 100), (255, 255, 255))
    same = Image.new("RGB", (100, 100), (255, 255, 255))
    quarter = white.copy()
    quarter.paste(Image.new("RGB", (50, 50), (29, 27, 25)), (0, 0))

    assert check.changed_fraction(white, same) == 0.0
    assert check.changed_fraction(white, quarter) == pytest.approx(0.25)


def test_a_rounding_difference_is_not_a_change() -> None:
    from PIL import Image

    a = Image.new("RGB", (10, 10), (100, 100, 100))
    b = Image.new("RGB", (10, 10), (108, 108, 108))
    assert check.changed_fraction(a, b) == 0.0


def test_two_grabs_of_different_sizes_are_an_error_not_a_zero() -> None:
    from PIL import Image

    with pytest.raises(ValueError, match="different sizes"):
        check.changed_fraction(Image.new("RGB", (10, 10)), Image.new("RGB", (11, 10)))


@pytest.mark.skipif(sys.platform == "win32", reason="this is the non-Windows path")
def test_off_windows_it_skips_instead_of_pretending(tmp_path: Path) -> None:
    assert check.main(["--out", str(tmp_path)]) == 0
