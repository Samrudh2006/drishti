"""Aiming the overlay at the target: where, how long, and never at a guess."""

from __future__ import annotations

import pytest

from drishti.engine.decide import parse
from drishti.engine.flight import BASE_MS, MAX_MS, Flight, flight_ms, target_rect
from drishti.structure.elements import Element, Rect

ELEMENTS = {12: Element(eid="12", role="button", name="Send", rect=Rect(800, 400, 100, 40))}


def decision(line: str):  # type: ignore[no-untyped-def]
    parsed = parse(line, elements=ELEMENTS)
    assert parsed is not None, line
    return parsed


def test_an_element_line_aims_at_the_elements_own_rectangle() -> None:
    assert target_rect(decision("click #12"), ELEMENTS) == Rect(800, 400, 100, 40)


def test_a_coordinate_line_aims_at_a_small_square_on_the_point() -> None:
    rect = target_rect(decision("click 500 300"))
    assert rect is not None
    assert rect.center == (500, 300)
    assert rect.width == rect.height


def test_an_element_outside_the_table_is_never_aimed_at() -> None:
    parsed = parse("click #99")
    assert target_rect(parsed, ELEMENTS) is None


@pytest.mark.parametrize("line", ['wait 500', 'say "one moment"', 'done "ok"', 'note "x"'])
def test_lines_that_act_nowhere_are_not_aimed_at(line: str) -> None:
    assert target_rect(decision(line), ELEMENTS) is None


def test_the_flight_is_short_for_a_short_move_and_capped_for_a_long_one() -> None:
    near = flight_ms(Rect(0, 0, 10, 10), from_point=(0, 0))
    far = flight_ms(Rect(1900, 1000, 10, 10), from_point=(0, 0))
    assert near >= BASE_MS
    assert far <= MAX_MS
    assert far > near


def test_the_flight_is_sent_to_the_overlay_with_its_duration() -> None:
    seen: list[tuple[Rect, int]] = []
    flight = Flight(aim=lambda rect, ms: seen.append((rect, ms)), from_point=(0, 0))
    assert flight.show(decision("click #12"), ELEMENTS)
    assert seen and seen[0][0] == Rect(800, 400, 100, 40)
    assert BASE_MS <= seen[0][1] <= MAX_MS


def test_nothing_to_aim_at_sends_nothing() -> None:
    seen: list[tuple[Rect, int]] = []
    flight = Flight(aim=lambda rect, ms: seen.append((rect, ms)))
    assert not flight.show(decision('done "ok"'), ELEMENTS)
    assert seen == []


def test_no_overlay_is_not_a_crash() -> None:
    assert not Flight().show(decision("click 10 20"))
