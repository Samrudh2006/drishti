"""What the rest of the product does with a row a picture produced.

A row from a picture has no role to lean on - its role is ``text`` because that is all
a picture can say - so the checks that were written for a tree quietly pass everything
if nothing here is tested with a picture's row. Three things have to hold:

* the row says where it came from, on the wire and in the table the brain reads;
* the recovery ladder can find it by name, and still cannot turn a tree's static label
  into a control;
* the gate prices it by its name, so a heading that reads Delete asks exactly as a
  button named Delete does.

The last one is the failure that matters. A bad click point is visible; a confident one
is not.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from drishti.client.ax import table_payload
from drishti.client.byname import find
from drishti.elements import parse_table
from drishti.engine import tiers
from drishti.engine.commands import parse_line
from drishti.structure import ladder
from drishti.structure.elements import Element, Rect


def element(
    name: str,
    *,
    role: str = "text",
    eid: str = "ocr:r1",
    rect: tuple[int, int, int, int] = (100, 100, 60, 20),
    actions: frozenset[str] = frozenset({"click"}),
) -> Element:
    return Element(eid=eid, role=role, name=name, rect=Rect(*rect), actions=actions)


def tree_button(name: str = "Save", rect: tuple[int, int, int, int] = (100, 100, 80, 30)) -> Element:
    return Element(eid="atspi:/org/a11y/atspi/accessible/7", role="button", name=name, rect=Rect(*rect))


# -- the row on the wire ------------------------------------------------------


def test_a_row_read_from_a_picture_says_so_on_the_wire() -> None:
    payload = table_payload(
        [element("Save")],
        frame=SimpleNamespace(width=640, height=360, meta={}),
        display=SimpleNamespace(width_pt=640, height_pt=360),
        frame_seq=3,
        table_id="c1-ocr",
    )

    assert payload["elements"][0]["subrole"] == "ocr"
    assert payload["elements"][0]["role"] == "text"


def test_a_control_from_the_tree_carries_no_such_mark() -> None:
    payload = table_payload(
        [tree_button()],
        frame=SimpleNamespace(width=640, height=360, meta={}),
        display=SimpleNamespace(width_pt=640, height_pt=360),
        frame_seq=3,
        table_id="c1-uia",
    )

    assert "subrole" not in payload["elements"][0]


def test_the_brain_keeps_the_mark_and_shows_the_row_as_text() -> None:
    payload = table_payload(
        [element("Save")],
        frame=SimpleNamespace(width=640, height=360, meta={}),
        display=SimpleNamespace(width_pt=640, height_pt=360),
        frame_seq=3,
        table_id="c1-ocr",
    )

    table = parse_table(payload)

    assert table.elements[1]["subrole"] == "ocr"
    assert table.lines()[0].startswith('#1 text "Save"')


# -- the three failures a picture makes likelier ------------------------------


def test_two_words_with_one_name_are_a_question_and_both_are_named() -> None:
    """Two Save buttons on a screen is the same rule as the tree's: refuse and name them."""
    found = find([element("Delete", rect=(352, 52, 57, 14)), element("Delete", rect=(69, 232, 41, 11))], "Delete")

    assert found.state == ladder.ASK
    assert found.matches == 2
    assert found.element is None
    assert "Delete" in found.question


def test_one_word_with_the_name_is_found() -> None:
    found = find([element("Save", rect=(79, 53, 42, 13))], "Save")

    assert found.state == ladder.FOUND
    assert found.element is not None
    assert found.element.name == "Save"


def test_a_trees_static_label_is_still_not_a_control() -> None:
    """The role table refuses `text` on purpose, and only a picture's row is exempt."""
    label = Element(eid="atspi:/org/a11y/atspi/accessible/9", role="text", name="Save", rect=Rect(10, 10, 40, 14))

    found = find([label], "Save")

    assert found.state == ladder.NONE


def test_the_recovery_ladder_can_find_a_word_a_picture_read() -> None:
    table = SimpleNamespace(elements={1: {"role": "text", "title": "Save", "subrole": "ocr", "x": 79, "y": 53, "w": 42, "h": 13}})

    answer = ladder.resolve(ladder.rows_of(table), "Save")

    assert answer.state == ladder.FOUND
    assert answer.row is not None and answer.row.number == 1


def test_the_recovery_ladder_does_not_invent_a_control_out_of_a_tree_label() -> None:
    table = SimpleNamespace(elements={1: {"role": "text", "title": "Save", "x": 79, "y": 53, "w": 42, "h": 13}})

    assert ladder.resolve(ladder.rows_of(table), "Save").state == ladder.NONE


def press_on(row: dict[str, Any], text: str = "press #1") -> Any:
    parsed = parse_line(text, width=1920, height=1080, elements={1: row})
    assert parsed.__class__.__name__ == "Command", parsed
    return parsed


def word(name: str, *, rect: tuple[int, int, int, int] = (100, 100, 60, 20)) -> dict[str, Any]:
    x, y, w, h = rect
    return {"role": "text", "title": name, "subrole": "ocr", "x": x, "y": y, "w": w, "h": h, "enabled": True}


def test_a_word_that_deletes_asks_even_though_it_is_only_text() -> None:
    """The failure that matters is not a bad click point, it is a confident one.

    The tier rule keys on the name, not the role, so a heading that reads Delete is
    priced exactly as a button named Delete - which is what stops a picture's row from
    being the cheap way to delete something.
    """
    row = word("Delete")

    assert tiers.of(press_on(row), targets=[row], platform="windows")[0] == tiers.IRREVERSIBLE


def test_an_ordinary_word_is_ordinary_work() -> None:
    row = word("Save")

    assert tiers.of(press_on(row), targets=[row], platform="windows")[0] == tiers.LOCAL
