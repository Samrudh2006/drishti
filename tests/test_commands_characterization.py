"""What the command language does, pinned before we replace it.

These tests are written against the module the product uses today and they do not
change when the module under them does: the target is chosen in one place, so the
same file runs against the upstream parser now and against ours after the swap.
That is what makes "behaviour did not change" a fact rather than a hope.

Nothing here is a design opinion. Every assertion is the current behaviour, exact
strings included, because the lines the brain sends and the reasons it refuses them
are seen by the model, the client and the person reading a failure.
"""

from __future__ import annotations

import importlib
import os

import pytest

TARGET = os.environ.get("DRISHTI_COMMANDS_MODULE", "drishti.engine.commands")
commands = importlib.import_module(TARGET)

Command = commands.Command
Rejected = commands.Rejected


class Table:
    """The element table the model was shown this turn."""

    table = "t1"

    def __init__(self, rows: dict[int, dict]) -> None:
        self.rows = rows

    def get(self, n: int) -> dict | None:
        return self.rows.get(n)


ELEMENTS = Table(
    {
        2: {"role": "button", "title": "Save", "enabled": True},
        3: {"role": "textfield", "title": "Search", "enabled": True},
        4: {"role": "button", "title": "Grey", "enabled": False},
    }
)


def one(line: str, **kwargs):
    return commands.parse_line(line, index=0, **kwargs)


# --------------------------------------------------------------- the surface
# One accepted line per verb: the line, the verb it becomes, and its arguments.
ACCEPTED = [
    ("move 640 360", "move", {"x": 640, "y": 360}),
    ("click 10, 20", "click", {"x": 10, "y": 20, "button": "left", "count": 1}),
    ("double 5 6", "double", {"x": 5, "y": 6}),
    ("drag 1 2 3 4", "drag", {"x1": 1, "y1": 2, "x2": 3, "y2": 4}),
    ("scroll 5 6 -3 120", "scroll", {"x": 5, "y": 6, "dx": -3, "dy": 120}),
    ("inspect 1 2 30 40", "inspect", {"x": 1, "y": 2, "w": 30, "h": 40}),
    ("copy 1 2 30 40", "copy", {"x": 1, "y": 2, "w": 30, "h": 40}),
    ('type "hello"', "type", {"text": "hello"}),
    ("type hello", "type", {"text": "hello"}),
    ("press return", "press", {"keys": ["return"]}),
    ("wait 250", "wait", {"ms": 250}),
    ('say "done"', "say", {"text": "done"}),
    ('done "all of it"', "done", {"text": "all of it"}),
    ('note "remember this"', "note", {"text": "remember this"}),
    ('open "Notepad"', "open", {"text": "Notepad"}),
    ('point 10 20 "here"', "point_at", {"x": 10, "y": 20, "label": "here"}),
    ("task add buy milk", "task", {"op": "add", "text": "buy milk"}),
    ("task activate 12", "task", {"op": "activate", "id": 12}),
    ("task done 12", "task", {"op": "done", "id": 12}),
]


@pytest.mark.parametrize("line,verb,args", ACCEPTED)
def test_every_verb_reads_as_this(line: str, verb: str, args: dict) -> None:
    parsed = one(line)
    assert isinstance(parsed, Command), parsed
    assert parsed.verb == verb, (parsed.verb, verb)
    for key, value in args.items():
        assert parsed.args[key] == value, (key, parsed.args, args)


def test_the_verbs_that_post_nothing_are_still_commands() -> None:
    for line, verb in (('say "hi"', "say"), ('done "x"', "done"), ('note "x"', "note")):
        parsed = one(line)
        assert isinstance(parsed, Command) and parsed.verb == verb


# ------------------------------------------------------------------- aliases
ALIASES = [
    ("doubleclick 1 2", "double"),
    ("double_click 1 2", "double"),
    ("dblclick 1 2", "double"),
    ("mouse_move 1 2", "move"),
    ("hover 1 2", "move"),
    ("sleep 100", "wait"),
    ("write hello", "type"),
    ("key return", "press"),
    ("hotkey ctrl+t", "press"),
    ("keypress return", "press"),
    ("finish all done", "done"),
]


@pytest.mark.parametrize("line,verb", ALIASES)
def test_the_other_names_mean_the_same_verb(line: str, verb: str) -> None:
    parsed = one(line)
    assert isinstance(parsed, Command), parsed
    assert parsed.verb == verb


def test_a_right_click_is_a_click_with_the_right_button() -> None:
    parsed = one("rightclick 5 5")
    assert isinstance(parsed, Command)
    assert parsed.args["button"] == "right"


# --------------------------------------------------------------------- prose
@pytest.mark.parametrize(
    "line",
    ["", "   ", "# a comment", "// also a comment", "Move the mouse to the button", "Type the query into the box"],
)
def test_prose_and_comments_are_not_commands(line: str) -> None:
    assert one(line) is None


def test_an_unknown_word_that_looks_like_a_command_is_refused_by_name() -> None:
    """It used to vanish as prose. A model that invents a verb has to hear about it."""
    parsed = one("teleport 1 2")
    assert isinstance(parsed, Rejected), parsed
    assert "teleport" in parsed.reason
    assert isinstance(one("frobnicate"), Rejected)


def test_a_sentence_with_an_unknown_first_word_is_still_prose() -> None:
    for line in ("here is what I did next", "Move the mouse to the button", "Type the query into the box"):
        assert one(line) is None, line


# ------------------------------------------------------------------- refusals
REFUSED = [
    ("click 10 20 sideways", "unknown click option"),
    ("drag 1 2", "drag needs X1 Y1 X2 Y2"),
    ("scroll 1 2 3", "scroll needs X Y DX DY"),
    ("inspect 1 2 0 4", "inspect needs positive W H"),
    ("copy 1 2 3 4", "copy needs W and H of at least 8"),
    ("press", "press needs KEY[+KEY]"),
    ("wait 99999", "wait must be 0-10000 ms"),
    ("type", "type needs text"),
    ('type "unterminated', "unterminated quoted string"),
    ("open", "open needs an app"),
    ("task", "a task line needs add, activate or done"),
    ("task activate twelve", "task activate needs a numeric ID"),
]


@pytest.mark.parametrize("line,reason", REFUSED)
def test_a_bad_line_is_refused_with_words(line: str, reason: str) -> None:
    parsed = one(line)
    assert isinstance(parsed, Rejected), parsed
    assert reason in parsed.reason, (parsed.reason, reason)


def test_coordinates_outside_the_frame_are_refused_when_the_frame_is_known() -> None:
    assert isinstance(one("click 5000 10", width=100, height=100), Rejected)
    assert isinstance(one("click 50 50", width=100, height=100), Command)


def test_a_type_line_longer_than_the_limit_is_refused() -> None:
    parsed = one("type " + "x" * 2001)
    assert isinstance(parsed, Rejected)
    assert "longer than 2000" in parsed.reason


# ------------------------------------------------------------ element lines
def test_an_element_line_reads_the_row_it_names() -> None:
    parsed = one("press #2", elements=ELEMENTS)
    assert isinstance(parsed, Command)
    assert parsed.verb == "el_press"
    assert parsed.args["el"] == 2 and parsed.args["table"] == "t1"
    assert parsed.args["element"]["title"] == "Save"


def test_typing_into_an_element_keeps_its_text() -> None:
    parsed = one('type #3 "hello"', elements=ELEMENTS)
    assert isinstance(parsed, Command)
    assert (parsed.verb, parsed.args["text"]) == ("el_type", "hello")


def test_focusing_and_pointing_at_an_element() -> None:
    focused = one("focus #2", elements=ELEMENTS)
    pointed = one("point #2", elements=ELEMENTS)
    assert isinstance(focused, Command) and focused.verb == "el_focus"
    assert isinstance(pointed, Command) and pointed.verb == "el_point"


def test_an_element_line_without_a_table_is_refused() -> None:
    parsed = one("press #2")
    assert isinstance(parsed, Rejected)
    assert "no element table" in parsed.reason


def test_an_element_that_is_not_in_the_table_is_refused() -> None:
    parsed = one("press #9", elements=ELEMENTS)
    assert isinstance(parsed, Rejected)
    assert "no element #9" in parsed.reason


def test_a_disabled_element_is_refused_for_acting_but_not_for_pointing() -> None:
    assert isinstance(one("press #4", elements=ELEMENTS), Rejected)
    assert isinstance(one("point #4", elements=ELEMENTS), Command)


# --------------------------------------------------------------- the drawing
def test_a_drawing_verb_reads_as_a_drawing() -> None:
    parsed = one('box 1 2 30 40 "here"')
    assert isinstance(parsed, Command)
    assert parsed.verb in commands.draw.ALL_DRAW_VERBS


def test_ink_takes_a_shape_and_refuses_without_one() -> None:
    assert isinstance(one('ink box 1 2 30 40 "here"'), Command)
    refused = one("ink sideways 1 2")
    assert isinstance(refused, Rejected)
    assert "ink needs a shape" in refused.reason


# ------------------------------------------------------------- the string form
FORMATTED = [
    ("move 640 360", "move 640 360"),
    ("click 10 20", "click 10 20 left"),
    ("click 10 20 right x2", "click 10 20 right x2"),
    ("drag 1 2 3 4", "drag 1 2 3 4"),
    ("scroll 5 6 -3 120", "scroll 5 6 -3 120"),
    ("inspect 1 2 30 40", "inspect 1 2 30 40"),
    ('point 10 20 "here"', 'point 10 20 "here"'),
]


@pytest.mark.parametrize("line,canonical", FORMATTED)
def test_a_pointer_line_has_one_canonical_form(line: str, canonical: str) -> None:
    parsed = one(line)
    assert isinstance(parsed, Command)
    assert commands.format_command(parsed) == canonical


def test_a_line_that_is_not_a_pointer_keeps_the_words_it_arrived_with() -> None:
    parsed = one('say "hello there"')
    assert isinstance(parsed, Command)
    assert commands.format_command(parsed) == parsed.raw


# ------------------------------------------------------------------ the grid
def test_a_line_on_the_grid_is_converted_to_pixels_and_rewritten() -> None:
    parsed = one("click 500 500")
    assert isinstance(parsed, Command)
    converted = commands.grid_to_frame(parsed, 1000, 800)
    assert isinstance(converted, Command)
    assert (converted.args["x"], converted.args["y"]) == (500, 400)
    assert converted.raw == "click 500 400 left"
    assert converted.source == "click 500 500"


# ------------------------------------------------------------- streamed text
def test_the_streaming_parser_returns_a_command_as_soon_as_the_line_ends() -> None:
    """The brain streams the model's answer, so a complete line is a command at once."""
    parser = commands.LineParser()
    first = parser.feed('click 10 20\ntype "hello"\n')
    assert [parsed.verb for parsed in first] == ["click", "type"]
    assert parser.feed('say "still coming') == []
    trailing = parser.flush()
    assert len(trailing) == 1 and isinstance(trailing[0], Rejected), trailing
    assert "unterminated" in trailing[0].reason


# ------------------------------------------------------- the rest of the surface
def test_parse_report_says_which_lines_it_could_not_read() -> None:
    """A dropped line has to be countable, not inferred from a short list."""
    text = 'click 10 20\nthis is prose\nteleport 1 2\n'
    parsed, unread = commands.parse_report(text)
    assert [item.verb for item in parsed if isinstance(item, Command)] == ["click"]
    assert any(isinstance(item, Rejected) for item in parsed), parsed
    assert unread == ["this is prose"], unread


def test_parse_all_reads_a_whole_answer_in_one_call() -> None:
    parsed = commands.parse_all('click 10 20\n\ntype "hello"\n')
    assert [item.verb for item in parsed] == ["click", "type"], parsed
    # A blank line is nothing at all, and an invented verb is a refusal, not a
    # silent drop - see the refusal tests above.
    assert commands.parse_all("\n\n") == []


def test_quote_escapes_what_the_parser_reads_back() -> None:
    text = 'a "quoted" \\ word\nand a newline'
    quoted = commands.quote(text)
    assert quoted.startswith('"') and quoted.endswith('"')
    assert commands.parse_line("type " + quoted).args["text"] == text


def test_the_coordinate_space_comes_from_the_config_then_the_provider() -> None:
    class Provider:
        coordinate_space = commands.NORM1000

    class Plain:
        pass

    assert commands.coordinate_space(Provider()) == commands.NORM1000
    assert commands.coordinate_space(Plain()) == commands.PIXELS
    assert commands.coordinate_space(Provider(), "pixels") == commands.PIXELS
    assert commands.coordinate_space(Provider(), "auto") == commands.NORM1000
    with pytest.raises(ValueError):
        commands.coordinate_space(Provider(), "inches")


def test_a_model_name_decides_the_grid_by_convention() -> None:
    assert commands.model_space("google/gemini-3.1-flash-lite") == commands.NORM1000
    assert commands.model_space("qwen3-vl:8b") == commands.NORM1000
    assert commands.model_space("openai/gpt-6-luna") == commands.PIXELS


def test_an_element_is_described_by_what_a_person_would_call_it() -> None:
    el = {"role": "button", "title": "Save", "enabled": True}
    assert commands.element_name(el) == "Save"
    assert commands.element_role(el) == "button"
    assert "Save" in commands.element_describe(el)


def test_a_command_that_names_an_element_reports_it_back() -> None:
    parsed = one("press #2", elements=ELEMENTS)
    assert isinstance(parsed, Command)
    assert commands.command_element(parsed)["title"] == "Save"
    assert commands.element_text(parsed) == 'button "Save"'  # what a model is told it is pointing at
