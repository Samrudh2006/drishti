"""How the vendored drawing parser reads one line, before we own it.

The second half of the draw preparation: `parse` turns a draw line into a
Command, a Rejected, or None for prose. It needs three collaborators, so this
file passes the real ones a caller passes - the engine's Command and Rejected,
a bounds function, a size, and no element table unless a case asks for one.

MODULE names the module once, so the same file runs against the vendored one
today and against ours after the move.
"""

from __future__ import annotations

import importlib
from typing import Any

MODULE = "vendored.draw"

draw = importlib.import_module(MODULE)

from drishti.engine.commands import Command, Rejected  # noqa: E402

W, H = 1280, 800


def parse(verb: str, verb_word: str, rest: str, *, elements: Any = None, index: int = 0) -> Any:
    raw = f"{verb_word} {rest}".strip()
    return draw.parse(
        verb,
        verb_word,
        rest,
        raw,
        index,
        lambda x, y: 0 <= x < W and 0 <= y < H,
        (W, H),
        elements,
        Command,
    )


def test_a_clear_line_is_a_command_and_a_clear_with_words_is_prose() -> None:
    got = parse("clear", "clear", "")
    assert isinstance(got, Command) and got.verb == "clear"
    assert parse("clear", "clear", "the board") is None


def test_a_line_that_does_not_start_like_a_command_is_prose() -> None:
    """`Label the field` and `label the field` are both a sentence, not a line.

    A line only counts as a drawing when it starts with a number, an #N
    reference or a quoted string. Capitalising the verb is the other way out:
    it makes a bad argument prose instead of a refusal.
    """
    assert parse("label", "Label", "the field") is None
    assert parse("label", "label", "the field") is None
    assert parse("label", "Label", "10 10") is None  # bad args, but the verb is prose
    refused = parse("label", "label", "10 10")
    assert isinstance(refused, Rejected)
    assert refused.reason == 'label needs X Y "text" or #N "text"'


def test_a_box_in_bounds_is_a_command_with_its_rectangle() -> None:
    got = parse("box", "box", "100 200 300 400")
    assert isinstance(got, Command)
    assert (got.args["x"], got.args["y"], got.args["w"], got.args["h"]) == (100, 200, 300, 400)


def test_a_box_off_the_screenshot_is_refused_in_words() -> None:
    corner = parse("box", "box", "2000 10 10 10")
    assert isinstance(corner, Rejected)
    assert corner.reason == "box corner 2000,10 outside screenshot"
    past = parse("box", "box", "1200 10 300 10")
    assert isinstance(past, Rejected)
    assert past.reason == "box 1200,10 300x10 runs outside screenshot"


def test_a_box_needs_a_positive_size() -> None:
    got = parse("box", "box", "10 10 0 10")
    assert isinstance(got, Rejected)
    assert got.reason == "box needs positive W H"


def test_a_step_number_stops_at_ninety_nine() -> None:
    assert isinstance(parse("step", "step", "99 10 10"), Command)
    got = parse("step", "step", "100 10 10")
    assert isinstance(got, Rejected)
    assert got.reason == "step number must be 1-99"


def test_a_stroke_needs_pairs_of_points_and_stops_at_forty_eight() -> None:
    assert isinstance(parse("stroke", "stroke", "10 10 20 20"), Command)
    odd = parse("stroke", "stroke", "10 10 20")
    assert isinstance(odd, Rejected)
    assert odd.reason == "stroke needs 2-48 points: X1 Y1 X2 Y2 ..."
    too_long = parse("stroke", "stroke", " ".join(["1 1"] * (draw.MAX_STROKE_POINTS + 1)))
    assert isinstance(too_long, Rejected)
    assert too_long.reason == "stroke needs 2-48 points: X1 Y1 X2 Y2 ..."


def test_a_label_without_text_is_refused_and_a_label_with_text_is_a_command() -> None:
    assert isinstance(parse("label", "label", "10 10"), Rejected)
    got = parse("label", "label", '10 10 "Save"')
    assert isinstance(got, Command)
    assert got.args["text"] == "Save"


def test_a_line_takes_no_text() -> None:
    got = parse("line", "line", '10 10 20 20 "here"')
    assert isinstance(got, Rejected)
    assert got.reason == "line takes no text"


def test_an_element_reference_with_no_table_says_so() -> None:
    got = parse("box", "box", "#3")
    assert isinstance(got, Rejected)
    assert got.reason == "no element table this turn; use coordinates"


def test_a_verb_that_takes_coordinates_refuses_an_element_reference() -> None:
    got = parse("line", "line", "#3 20 20")
    assert isinstance(got, Rejected)
    assert got.reason == "line takes coordinates, not #N"


def test_a_lowercase_answer_carries_the_rest_as_its_text() -> None:
    got = parse("answer", "answer", "The menu is at the top")
    assert isinstance(got, Command)
    assert got.args["text"] == "The menu is at the top"


def test_an_unterminated_quote_is_refused() -> None:
    got = parse("label", "label", '10 10 "Save')
    assert isinstance(got, Rejected)
    assert got.reason == "unterminated quoted string"
