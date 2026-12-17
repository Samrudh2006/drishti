"""Clicking a control by its number, said in the four languages we answer.

"click 3" is the one phrase family that cannot be planned from the frame alone: the
number belongs to the app's own control list, so this family is only worth having if
it refuses cleanly when the list is missing, when the number is not on it, and when
the control is greyed out. Each of those is a test here, because the alternative - a
click at a guessed point - is the mistake the family exists to prevent.

The phrases are English, Telugu script, Hindi script and the romanized Telugu-English
he speaks. Anything else falls through to the model, and the tests say so.
"""

from __future__ import annotations

import pytest

from drishti import instant
from drishti.elements import parse_table
from drishti.engine.commands import parse_line


def table(*numbers: int, disabled: tuple[int, ...] = ()) -> object:
    """An element table with the numbers given, in a 1000x800 frame."""
    elements = []
    for i, n in enumerate(numbers):
        element = {"n": n, "role": "AXButton", "x": 40 + i * 100, "y": 60, "w": 80, "h": 30}
        if n in disabled:
            element["enabled"] = False
        elements.append(element)
    return parse_table({"table": "t1", "frame_seq": 7, "frame": [1000, 800], "elements": elements})


def matched(text: str) -> instant.Intent | None:
    return instant.match(text)


# ------------------------------------------------------------------ what it claims


@pytest.mark.parametrize(
    "said",
    [
        "click 3",
        "click number 3",
        "click no. 3",
        "click item 3",
        "click element 3",
        "click option 3",
        "click on 3",
        "select 3",
        "choose 3",
        "tap 3",
        "Click 3.",
        "please click 3",
        "hey Drishti, click 3",
    ],
)
def test_english_forms_name_a_control(said: str) -> None:
    got = matched(said)
    assert got is not None, said
    assert (got.kind, got.index) == ("element", 3)


@pytest.mark.parametrize(
    "said",
    ["3 నొక్కండి", "3 క్లిక్ చేయండి", "క్లిక్ 3", "3 పై క్లిక్ చేయండి", "3 ఎంచుకోండి"],
)
def test_telugu_forms_name_a_control(said: str) -> None:
    got = matched(said)
    assert got is not None, said
    assert (got.kind, got.index) == ("element", 3)


@pytest.mark.parametrize(
    "said",
    ["3 पर क्लिक करें", "3 पर क्लिक करो", "क्लिक 3", "3 दबाएं", "3 चुनें"],
)
def test_hindi_forms_name_a_control(said: str) -> None:
    got = matched(said)
    assert got is not None, said
    assert (got.kind, got.index) == ("element", 3)


@pytest.mark.parametrize(
    "said",
    ["3 click cheyandi", "3 click chey", "3 nokkandi", "3 click cheyyandi", "click number 3"],
)
def test_tenglish_forms_name_a_control(said: str) -> None:
    got = matched(said)
    assert got is not None, said
    assert (got.kind, got.index) == ("element", 3)


# ------------------------------------------------------- what it leaves to the model


@pytest.mark.parametrize(
    "said",
    [
        "click the third one",  # a word, not the app's number
        "click 3 and then 4",  # two things asked for: the planner holds both
        "cliquez 3",  # French: not one of the four, so not guessed at
        "点击 3",  # Chinese: not one of the four, so not guessed at
        "click 0",  # no control is numbered zero
        "click 100001",  # past the id bound the command parser accepts
    ],
)
def test_anything_else_goes_to_the_model(said: str) -> None:
    assert matched(said) is None


def test_press_three_stays_a_key_and_never_becomes_a_control() -> None:
    """On a keyboard "press 3" is the digit key; reading it as a control click
    would type into, or press, whatever is focused."""
    got = matched("press 3")
    assert got is not None and got.kind == "press"


def test_open_three_files_stays_an_open() -> None:
    got = matched("open 3 files")
    assert got is not None and got.kind == "open"


# --------------------------------------------------------------- what it turns into


def test_a_number_becomes_the_element_line_the_parser_reads() -> None:
    intent = matched("click 2")
    assert intent is not None
    lines = instant.plan(intent, 1000, 800, elements=table(1, 2, 3))
    assert lines == ["press #2"]
    parsed = parse_line(lines[0], width=1000, height=800, elements=table(1, 2, 3))
    assert getattr(parsed, "verb", None) == "el_press", parsed


def test_planning_needs_no_screenshot() -> None:
    """The whole point of a local command: no image, no model, one line."""
    intent = matched("click 1")
    assert intent is not None
    assert instant.plan(intent, 1280, 720, elements=table(1)) == ["press #1"]


def test_no_control_list_refuses_instead_of_guessing_a_point() -> None:
    intent = matched("click 1")
    assert intent is not None
    with pytest.raises(instant.InstantError) as caught:
        instant.plan(intent, 1000, 800, elements=None)
    assert "control list" in str(caught.value)
    assert "pointer" in str(caught.value)


def test_a_number_past_the_end_of_the_list_refuses_and_names_the_last_one() -> None:
    intent = matched("click 9")
    assert intent is not None
    with pytest.raises(instant.InstantError) as caught:
        instant.plan(intent, 1000, 800, elements=table(1, 2, 3))
    assert "no control 9" in str(caught.value)
    assert "stops at 3" in str(caught.value)


def test_a_greyed_out_control_is_not_clicked() -> None:
    intent = matched("click 2")
    assert intent is not None
    with pytest.raises(instant.InstantError) as caught:
        instant.plan(intent, 1000, 800, elements=table(1, 2, disabled=(2,)))
    assert "greyed out" in str(caught.value)
