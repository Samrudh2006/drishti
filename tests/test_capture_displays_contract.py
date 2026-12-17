"""Which display a frame and a click are about.

Getting this wrong moves every click by the offset of the wrong monitor, which is
the failure a person reads as "it clicked the wrong thing".
"""

from __future__ import annotations

import pytest

from drishti.capture import displays
from drishti.engine.types import DisplayGeometry


def make(display_id: int, x: float, y: float, w: float = 1920, h: float = 1080, main: bool = False) -> DisplayGeometry:
    return DisplayGeometry(display_id=display_id, x=x, y=y, width_pt=w, height_pt=h, scale=1.0, is_main=main)


def test_a_point_belongs_to_the_display_it_falls_inside() -> None:
    left = make(1, -1920, 0)
    main = make(2, 0, 0, main=True)
    assert displays.display_at(100, 100, [left, main]) is main
    assert displays.display_at(-100, 100, [left, main]) is left


def test_a_point_off_every_display_belongs_to_none_rather_than_the_first() -> None:
    main = make(2, 0, 0, main=True)
    assert displays.display_at(5000, 5000, [main]) is None


def test_the_right_edge_of_a_display_is_not_inside_it() -> None:
    main = make(2, 0, 0, main=True)
    assert displays.display_at(1920, 0, [main]) is None
    assert displays.display_at(1919, 0, [main]) is main


def test_an_indexed_display_counts_from_one_on_the_sorted_list(monkeypatch: pytest.MonkeyPatch) -> None:
    main = make(2, 0, 0, main=True)
    second = make(3, 1920, 0)
    monkeypatch.setattr(displays, "list_displays", lambda: [main, second])
    assert displays.pick_display(1) is main
    assert displays.pick_display(2) is second
    # An index past the end clamps instead of raising: one screen is not an error.
    assert displays.pick_display(9) is second


def test_no_display_at_all_is_a_sentence_not_an_index_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(displays, "list_displays", lambda: [])
    with pytest.raises(RuntimeError) as caught:
        displays.pick_display(0)
    assert "no active display" in str(caught.value)
