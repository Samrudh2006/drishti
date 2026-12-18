"""Aim: a name from the instruction, and a check on the pixel before it is pressed.

The point of these tests is the refusal. A wrong target that is pressed is the
failure a person notices, and every verdict that is not a check says so, because a
miss that is counted as a check is worse than a miss.
"""

from __future__ import annotations

from typing import Any

import pytest

from drishti.engine import aim


def table(*rows: dict[str, Any]) -> dict[int, dict[str, Any]]:
    """A table the way the brain holds one: `#n` to the element the client read."""
    return {n: el for n, el in enumerate(rows, start=1)}


def el(role: str, name: str, x: int = 0, y: int = 0, w: int = 100, h: int = 30, **rest: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"role": role, "x": x, "y": y, "w": w, "h": h}
    if name:
        out["title"] = name
    out.update(rest)
    return out


SEARCH = el("button", "Search", 200, 10, 80, 24)
SAVE = el("button", "Save", 300, 10, 60, 24)
LABEL = el("text", "Results", 0, 100, 200, 20)


# --------------------------------------------------------------- the name route


def test_the_control_an_instruction_names_is_found() -> None:
    found = aim.named("Click the Search button", table(SEARCH, SAVE))
    assert found is not None
    assert found.n == 1
    assert found.name == "Search"
    assert found.line() == "press #1"


def test_a_name_matches_only_as_whole_words() -> None:
    """`search` is not a word of "Research", and pressing Research would be wrong."""
    assert aim.named("click search", table(el("button", "Research"))) is None


def test_the_longest_name_wins() -> None:
    """"Save as" is a more specific answer to "click Save as" than "Save" is."""
    found = aim.named("click Save as", table(el("button", "Save"), el("button", "Save as", x=400)))
    assert found is not None
    assert found.name == "Save as"


def test_a_role_word_in_the_instruction_narrows_the_match() -> None:
    """Two controls carry the name; the instruction says which kind it means."""
    rows = table(el("textfield", "Search", 0, 0, 120, 24), SEARCH)
    found = aim.named("Click the Search button", rows)
    assert found is not None
    assert found.n == 2
    assert aim.named("type in the Search field", rows) is not None


def test_two_controls_answering_to_the_same_words_are_not_guessed_between() -> None:
    rows = table(el("button", "Find"), el("button", "Next", x=400))
    assert aim.named("press the find next button", rows) is None


def test_the_same_name_twice_is_the_first_in_reading_order() -> None:
    rows = table(el("button", "Save", y=10), el("button", "Save", y=200))
    found = aim.named("click Save", rows)
    assert found is not None
    assert found.n == 1


def test_an_instruction_that_names_nothing_has_no_target() -> None:
    assert aim.named("click somewhere over there", table(SEARCH)) is None


def test_no_table_means_no_target() -> None:
    assert aim.named("click Save", None) is None
    assert aim.named("click Save", {}) is None


def test_a_paragraph_is_not_a_name_match() -> None:
    words = " ".join(["word"] * (aim.MAX_INSTRUCTION_WORDS + 1))
    assert aim.named(f"click Save {words}", table(SAVE)) is None


def test_an_element_with_no_rect_can_still_be_named_and_pressed() -> None:
    """The client re-reads the element by id, so the name route needs no rect."""
    rows = {3: {"role": "AXButton", "title": "Apply"}}
    found = aim.named("click Apply", rows)
    assert found is not None
    assert found.line() == "press #3"


# ------------------------------------------------------------------- the check


def test_a_point_on_the_named_control_is_on_target() -> None:
    got = aim.check("Click the Search button", 220, 20, table(SEARCH, SAVE))
    assert got.verdict == "on_target"
    assert got.checked
    assert not got.refuses


def test_a_point_on_a_child_inside_the_named_control_is_on_target() -> None:
    """The click lands on the piece; the piece sits inside the control it belongs to."""
    rows = table(SEARCH, el("text", "Search", 210, 15, 40, 14))
    got = aim.check("Click the Search button", 220, 20, rows)
    assert got.verdict == "on_target"


def test_a_point_on_a_different_control_is_refused_and_named() -> None:
    got = aim.check("Click the Search button", 320, 20, table(SEARCH, SAVE))
    assert got.verdict == "wrong_target"
    assert got.refuses
    assert got.checked
    assert "Save" in got.sentence, "the sentence says what the pointer actually aimed at"
    assert "Search" in got.sentence, "and what the instruction asked for"
    assert "#1" in got.sentence, "and the id that presses it"


def test_a_point_on_something_that_is_not_a_control_is_not_refused() -> None:
    """A label is not a control: the click may well be the right one, so it is not
    refused, and it is not counted as a check either."""
    rows = table(SEARCH, LABEL)
    got = aim.check("Click the Search button", 20, 110, rows)
    assert got.verdict == "unchecked"
    assert not got.refuses
    assert not got.checked


def test_a_point_on_nothing_named_is_off_control() -> None:
    got = aim.check("Click the Search button", 900, 900, table(SEARCH, SAVE))
    assert got.verdict == "off_control"
    assert not got.checked
    assert "900" in got.sentence


def test_an_instruction_that_names_nothing_is_not_a_check() -> None:
    got = aim.check("click somewhere over there", 320, 20, table(SEARCH, SAVE))
    assert got.verdict == "no_target"
    assert not got.checked
    assert not got.refuses


def test_no_table_is_not_a_check() -> None:
    got = aim.check("Click the Search button", 220, 20, None)
    assert got.verdict == "no_table"
    assert not got.checked


def test_a_disabled_control_is_still_the_control_it_names() -> None:
    rows = table(el("button", "Delete", 0, 0, 80, 24, enabled=False))
    got = aim.check("click Delete", 10, 10, rows)
    assert got.verdict == "on_target"


def test_a_role_with_an_accessibility_prefix_is_read_as_the_role() -> None:
    rows = table(el("AXButton", "Send", 0, 0, 80, 24))
    got = aim.check("click Send", 10, 10, rows)
    assert got.verdict == "on_target"


def test_the_smallest_named_element_under_a_point_is_the_one_reported() -> None:
    """A control drawn as a container of pieces: the piece is where the click lands."""
    rows = table(el("pane", "Results", 0, 0, 400, 300), el("text", "Row one", 10, 10, 200, 20))
    under = aim.named_under(rows, 20, 15)
    assert under is not None
    assert under[1]["title"] == "Row one"


def test_an_unnamed_piece_is_not_evidence_about_the_point() -> None:
    rows = table(SEARCH, {"role": "image", "x": 210, "y": 12, "w": 10, "h": 10})
    got = aim.check("Click the Search button", 215, 15, rows)
    assert got.verdict == "on_target"


@pytest.mark.parametrize("verdict", ["on_target", "wrong_target"])
def test_only_a_verdict_with_a_name_in_it_counts_as_a_check(verdict: str) -> None:
    rows = table(SEARCH, SAVE)
    point = (220, 20) if verdict == "on_target" else (320, 20)
    got = aim.check("Click the Search button", *point, rows)
    assert got.verdict == verdict
    assert got.checked is True
