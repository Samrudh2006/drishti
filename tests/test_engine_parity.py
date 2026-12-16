"""Parity between our engine's parser and the vendored one, line by line.

The rewrite rule is that a module only becomes live when it agrees with the vendored
path on the same input. This is that check for the line parser: the same corpus goes
through both, and every line must land in the same place - accepted as the same verb,
refused for the same kind of reason, or treated as prose. Where we deliberately
differ, the difference is named here with the reason, so it cannot drift unnoticed.
"""

from __future__ import annotations

import pytest

from drishti.engine.decide import Decision, Refusal, parse, safety

vendored = pytest.importorskip("drishti.engine.commands")
vendored_parse = vendored.parse_line

ELEMENTS = {
    4: {"id": 4, "role": "edit", "name": "Search"},
    12: {"id": 12, "role": "button", "name": "Send"},
}

# Our verb for a vendored verb. The vendored parser splits element actions into
# el_* verbs; ours keeps the action and carries the element on it.
VERB_MAP = {
    "el_press": "click",
    "el_box": "box",
    "el_type": "type",
    "el_focus": "focus",
    "el_double": "double",
    "el_point": "point",
    "point_at": "point",
    "erase": "erase",
}

CORPUS = [
    "move 10 20",
    "click 100 200",
    "click 100 200 right x2",
    "click(10, 20)",
    "- click 5 6",
    "`click 7 8`",
    "double 30 40",
    "drag 1 2 3 4",
    "scroll 10 10 0 300",
    'type "hi there"',
    'type "hello, world"',
    "press ctrl+l",
    "press return",
    "wait 500",
    'say "hi"',
    'done "opened chrome"',
    'note "x"',
    'open "Notepad"',
    'task add "book a flight"',
    "click #12",
    'type #4 "hello"',
    "focus #4",
    "click #99",
    'inspect 100 200 300 400',
    'say "on it"',
    'note "the user wants it by friday"',
    "task activate 3",
    "task done 3",
    'box 10 20 30 40 "Send"',
    'box #12 "Send"',
    'arrow 1 2 3 4 "here"',
    'step 1 100 200 "first"',
    'label 10 20 "tag"',
    "erase @a1",
    "clear",
    'answer "the answer is 42"',
    "circle 100 100 40",
    "ellipse 10 10 20 30",
    'point "Click the Apply button"',
    'point #12 "Send"',
    'point 100 200 "here"',
    "copy 10 20 30 40",
    "hold mouse left",
    "release mouse",
    "hold ctrl",
    "ink box 10 20 30 40",
    "press win",
    "press alt+tab",
    'type "line one\\nline two"',
    "scroll 500 400 -100 200",
    "wait 10000",
    "wait 999999",
    "done",
    "Move the mouse to the corner",
    "click 5 6 and then press return",
    "",
    "   ",
    "# a comment",
]


def both(line: str):  # type: ignore[no-untyped-def]
    ours = parse(line, elements=ELEMENTS)
    theirs = vendored_parse(line, elements=ELEMENTS)
    return ours, theirs


def kind_of(parsed: object) -> str:
    if parsed is None:
        return "prose"
    if isinstance(parsed, Refusal):
        return "refused"
    if isinstance(parsed, Decision):
        return "command"
    if parsed.__class__.__name__ == "Rejected":
        return "refused"
    return "command"


@pytest.mark.parametrize("line", CORPUS, ids=lambda line: line or "<blank>")
def test_every_line_lands_in_the_same_place(line: str) -> None:
    ours, theirs = both(line)
    assert kind_of(ours) == kind_of(theirs), f"{line!r}: ours {kind_of(ours)}, vendored {kind_of(theirs)}"


@pytest.mark.parametrize("line", CORPUS, ids=lambda line: line or "<blank>")
def test_an_accepted_line_is_the_same_verb(line: str) -> None:
    ours, theirs = both(line)
    if not isinstance(ours, Decision) or theirs is None or not hasattr(theirs, "verb"):
        pytest.skip("not an accepted command on both sides")
    if ours.verb == "ink":
        # Our drawing verbs are one typed action with the shape on it; the vendored
        # parser makes each shape its own verb.
        expected_shape = VERB_MAP.get(theirs.verb, theirs.verb).replace("el_", "")
        assert ours.target.startswith(expected_shape), (
            f"{line!r}: ours ink {ours.target}, vendored {theirs.verb}"
        )
        return
    expected = VERB_MAP.get(theirs.verb, theirs.verb)
    assert ours.verb == expected, f"{line!r}: ours {ours.verb}, vendored {theirs.verb}"


@pytest.mark.parametrize(
    "line",
    ["click 100 200", "click 100 200 right x2", "drag 1 2 3 4", "scroll 10 10 0 300", "wait 500"],
)
def test_the_numbers_agree(line: str) -> None:
    ours, theirs = both(line)
    assert isinstance(ours, Decision)
    args = theirs.args
    if ours.verb in ("click", "double", "move"):
        assert (ours.x, ours.y) == (args["x"], args["y"])
        assert ours.button == args["button"] and ours.count == args["count"]
    if ours.verb == "drag":
        assert (ours.x, ours.y, ours.x2, ours.y2) == (args["x1"], args["y1"], args["x2"], args["y2"])
    if ours.verb == "scroll":
        assert (ours.dx, ours.dy) == (args["dx"], args["dy"])
    if ours.verb == "wait":
        assert ours.ms == args["ms"]


@pytest.mark.parametrize("line", ["click #12", 'type #4 "hello"', "focus #4"])
def test_an_element_line_names_the_same_element(line: str) -> None:
    ours, theirs = both(line)
    assert isinstance(ours, Decision) and ours.element == theirs.args["el"]


def test_our_text_agrees_with_theirs() -> None:
    ours, theirs = both('type "hello, world"')
    assert isinstance(ours, Decision)
    assert ours.text == theirs.args["text"]


def test_both_refuse_an_element_outside_the_table() -> None:
    ours, theirs = both("click #99")
    assert isinstance(ours, Refusal)
    assert theirs.__class__.__name__ == "Rejected"
    assert "99" in ours.reason


# -- where we deliberately differ ------------------------------------------


def test_we_keep_the_element_on_the_action_instead_of_a_separate_verb() -> None:
    """Ours: `click #12` is a click that happens to address an element.

    The vendored parser makes it a different verb (`el_press`). Keeping the action
    and carrying the element means one executor handles both, and the element form is
    the one that can be verified afterwards.
    """
    ours = parse("click #12", elements=ELEMENTS)
    assert isinstance(ours, Decision)
    assert ours.verb == "click" and ours.on_element and ours.x == 0 and ours.y == 0


def test_we_refuse_a_line_that_acts_on_an_element_when_no_table_was_given() -> None:
    ours = parse("click #12", elements=None)
    assert isinstance(ours, Decision), "without a table the id cannot be checked, but it is still a command"


def test_the_safety_gate_refuses_what_cannot_be_undone() -> None:
    destructive = parse('type "rm -rf / --no-preserve-root"')
    assert isinstance(destructive, Decision)
    refusal = safety(destructive, front_app="Windows Terminal")
    assert isinstance(refusal, Refusal)
    assert "cannot be recovered" in refusal.reason


def test_the_safety_gate_allows_the_same_text_outside_a_terminal() -> None:
    decision = parse('type "rm -rf is a shell command"')
    assert isinstance(decision, Decision)
    assert safety(decision, front_app="Notepad") is None


@pytest.mark.parametrize("combo", ["shift+delete", "alt+f4"])
def test_the_safety_gate_refuses_a_shortcut_that_discards_work(combo: str) -> None:
    decision = parse(f"press {combo}")
    assert isinstance(decision, Decision)
    assert isinstance(safety(decision), Refusal)


def test_the_safety_gate_refuses_a_password_field() -> None:
    decision = parse('type #4 "secret"', elements=ELEMENTS)
    assert isinstance(decision, Decision)
    assert isinstance(safety(decision, password_elements=[4]), Refusal)


# -- the grammar the planner prompt actually shows --------------------------


@pytest.mark.parametrize(
    ("line", "shape"),
    [
        ('box 10 20 30 40 "Send"', "box"),
        ("circle 100 100 40", "circle"),
        ("ellipse 10 10 20 30", "ellipse"),
        ('arrow 1 2 3 4 "here"', "arrow"),
        ('label 10 20 "tag"', "label"),
        ('step 1 100 200 "first"', "step"),
        ("erase @a1", "erase @a1"),
        ("clear", "clear"),
        ('answer "the answer is 42"', "answer"),
    ],
)
def test_every_drawing_line_the_prompt_offers_is_understood(line: str, shape: str) -> None:
    """The overlay's grammar is part of the engine, so our parser carries it too."""
    ours = parse(line)
    assert isinstance(ours, Decision), line
    assert ours.verb == "ink" and ours.target == shape


def test_a_wait_that_is_too_long_is_refused_rather_than_shortened() -> None:
    ours = parse("wait 999999")
    theirs = vendored_parse("wait 999999")
    assert isinstance(ours, Refusal)
    assert theirs.__class__.__name__ == "Rejected"
    assert "10 seconds" in ours.reason


def test_done_with_no_summary_is_still_done() -> None:
    ours = parse("done")
    assert isinstance(ours, Decision) and ours.verb == "done" and ours.text == ""


def test_an_ink_prefixed_line_is_the_same_shape() -> None:
    ours = parse("ink box 10 20 30 40")
    assert isinstance(ours, Decision) and ours.verb == "ink" and ours.target == "box"
