"""What the marker aims at, and the rule it never breaks.

"Aim only where the line will act" and "never aim at something we could not find"
are the two rules in the module, and a marker that points at a guess is the same
lie as a click that lands on one.
"""

from __future__ import annotations

from dataclasses import dataclass

from drishti.engine.flight import MAX_MS, Flight, flight_ms, target_rect
from drishti.structure.elements import Rect


@dataclass
class Line:
    verb: str
    element: int = 0
    x: int = 0
    y: int = 0
    target: str = ""


@dataclass
class Item:
    id: int
    rect: Rect


def test_a_line_that_acts_nowhere_gets_no_marker() -> None:
    for verb in ("done", "say", "wait", "think"):
        assert target_rect(Line(verb), {}) is None


def test_an_element_line_aims_at_the_elements_own_rectangle() -> None:
    rect = Rect(10, 20, 100, 40)
    assert target_rect(Line("click", element=4), {4: Item(4, rect)}) == rect


def test_an_element_that_is_not_in_the_table_gets_no_marker_rather_than_a_guess() -> None:
    assert target_rect(Line("click", element=9), {4: Item(4, Rect(0, 0, 10, 10))}) is None
    assert target_rect(Line("click", element=9), None) is None


def test_a_point_line_aims_at_a_small_square_centred_on_the_point() -> None:
    rect = target_rect(Line("click", x=500, y=300), {})
    assert rect is not None
    assert rect.center == (500, 300)
    assert rect.width == rect.height == 24


def test_the_marker_never_takes_longer_than_the_cap() -> None:
    assert flight_ms(Rect(9000, 9000, 10, 10)) == MAX_MS
    assert flight_ms(Rect(0, 0, 4, 4), from_point=(0, 0)) < MAX_MS


def test_the_overlay_is_told_where_and_for_how_long_and_the_call_is_recorded() -> None:
    sent: list[tuple[Rect, int]] = []
    flight = Flight(aim=lambda rect, ms: sent.append((rect, ms)))
    assert flight.show(Line("type", element=2), {2: Item(2, Rect(5, 6, 7, 8))}) is True
    assert sent and sent[0][0] == Rect(5, 6, 7, 8)
    assert len(flight.aimed) == 1


def test_with_nothing_to_aim_at_the_overlay_is_not_touched() -> None:
    sent: list[tuple[Rect, int]] = []
    flight = Flight(aim=lambda rect, ms: sent.append((rect, ms)))
    assert flight.show(Line("done"), {}) is False
    assert sent == []
    assert flight.aimed == []
