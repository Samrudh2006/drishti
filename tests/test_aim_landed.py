"""What a coordinate click actually hit, said in the line's own report.

A click by coordinates is how a canvas, a cell and a row are clicked, so this does
not refuse one. What it does is stop a pixel that was 40 px off from being reported
as a plain success with nothing to correct next turn.
"""

from __future__ import annotations

from types import SimpleNamespace

from drishti.elements import ElementTable
from drishti.engine.adapter import OurBrain
from drishti.engine.decide import Decision

ROWS = {
    1: {"role": "button", "title": "Search", "x": 200, "y": 10, "w": 80, "h": 24},
    2: {"role": "button", "title": "Save", "x": 300, "y": 10, "w": 60, "h": 24},
}


def brain(elements: object) -> OurBrain:
    b = OurBrain(provider=None, decider=None, ring=None, executor=None, gate=None, clock=None)
    b.elements = elements
    return b


def test_a_click_on_a_named_control_says_which_one() -> None:
    assert brain(ROWS)._landed(Decision("click", x=320, y=20)) == 'button "Save"'


def test_a_click_on_nothing_named_says_nothing() -> None:
    assert brain(ROWS)._landed(Decision("click", x=900, y=900)) == ""


def test_only_a_click_lands_somewhere() -> None:
    """A move puts the pointer there and presses nothing, so it has no target."""
    assert brain(ROWS)._landed(Decision("move", x=320, y=20)) == ""


def test_an_element_line_is_not_a_coordinate_line() -> None:
    """`press #2` already names its control; there is no pixel to check."""
    assert brain(ROWS)._landed(Decision("click", element=2)) == ""


def test_no_table_means_nothing_to_check_against() -> None:
    assert brain(None)._landed(Decision("click", x=320, y=20)) == ""


def test_the_table_is_read_the_way_the_turn_was_given_it() -> None:
    """The session hands over a store, a test hands over rows: both are read."""
    table = ElementTable(table="t", frame_seq=1, width=1280, height=720, elements=ROWS)
    assert brain(table)._landed(Decision("click", x=320, y=20)) == 'button "Save"'
    store = SimpleNamespace(latest=table)
    assert brain(store)._landed(Decision("click", x=320, y=20)) == 'button "Save"'
