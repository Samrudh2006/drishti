"""The element vocabulary: what the model reads, and what an action is allowed to be."""

from __future__ import annotations

import json

import pytest

from drishti.structure.elements import (
    Action,
    ActionError,
    Element,
    Rect,
    Snapshot,
    StaleSnapshot,
    actions_in,
    dump,
    element_from_json,
    parse_action,
    summarise,
    tree_from_json,
)


def save_button() -> Element:
    return Element("btn-save", "button", "Save", Rect(10, 20, 80, 30))


def search_box() -> Element:
    return Element("edit-search", "edit", "Search", Rect(0, 0, 200, 28), value="rock")


def test_the_vocabulary_is_numbered_lines_with_roles_names_and_actions() -> None:
    snapshot = Snapshot([save_button(), search_box()])
    text = snapshot.render()
    assert text.splitlines()[0] == f"# screen {snapshot.token}"
    assert '[1] button "Save" (click)' in text
    assert "[2] edit \"Search\" value='rock' (click, focus, type)" in text


def test_depth_indents_and_disabled_is_marked() -> None:
    snapshot = Snapshot([Element("x", "button", "Ok", enabled=False, depth=2)])
    line = snapshot.render().splitlines()[1]
    assert line.startswith("    [1] button")
    assert line.endswith("[disabled]")


def test_a_long_name_is_cut_rather_than_flooding_the_prompt() -> None:
    snapshot = Snapshot([Element("x", "text", "word " * 60)])
    line = snapshot.render().splitlines()[1]
    assert len(line) < 140
    assert "\u2026" in line


def test_a_newline_in_a_name_cannot_break_the_line_format() -> None:
    snapshot = Snapshot([Element("x", "text", "two\nlines")])
    assert len(snapshot.render().splitlines()) == 2


def test_repeated_identical_elements_are_collapsed() -> None:
    many = [Element(f"b{i}", "button", "Close") for i in range(10)]
    snapshot = Snapshot(many)
    assert len(snapshot) == 3


def test_a_long_tree_is_truncated_with_a_count() -> None:
    many = [Element(f"e{i}", "button", f"Button {i}") for i in range(200)]
    text = Snapshot(many).render(max_lines=10)
    assert "more elements not shown" in text
    # The header, ten element lines, and the line that admits the rest.
    assert len(text.splitlines()) == 12


def test_a_wide_tree_is_truncated_by_characters() -> None:
    many = [Element(f"e{i}", "button", f"Button number {i}") for i in range(200)]
    text = Snapshot(many).render(max_chars=200)
    assert len(text) < 300
    assert "not shown" in text


def test_resolving_an_index_returns_the_element() -> None:
    snapshot = Snapshot([save_button(), search_box()])
    assert snapshot.resolve(Action("click", 1)).eid == "btn-save"
    assert snapshot.resolve(Action("type", 2, "jazz")).eid == "edit-search"


def test_an_unknown_index_says_what_the_range_is() -> None:
    snapshot = Snapshot([save_button()])
    with pytest.raises(ActionError, match=r"no element 9 in this snapshot \(1\.\.1\)"):
        snapshot.resolve(Action("click", 9))


def test_an_action_the_element_does_not_support_is_refused_by_name() -> None:
    snapshot = Snapshot([save_button()])
    with pytest.raises(ActionError, match=r"is a button named 'Save'; it supports click, not type"):
        snapshot.resolve(Action("type", 1, "hello"))


def test_a_disabled_element_is_refused() -> None:
    snapshot = Snapshot([Element("x", "button", "Send", enabled=False)])
    with pytest.raises(ActionError, match="disabled"):
        snapshot.resolve(Action("click", 1))


def test_typing_nothing_into_an_empty_box_is_refused() -> None:
    snapshot = Snapshot([Element("x", "edit", "Name")])
    with pytest.raises(ActionError, match="needs text to type"):
        snapshot.resolve(Action("type", 1, ""))


def test_typing_nothing_into_a_filled_box_is_a_clear() -> None:
    snapshot = Snapshot([Element("x", "edit", "Name", value="already here")])
    assert snapshot.resolve(Action("type", 1, "")).eid == "x"


def test_an_index_from_an_old_snapshot_is_refused_not_guessed() -> None:
    first = Snapshot([save_button()])
    second = Snapshot([search_box()])
    with pytest.raises(StaleSnapshot, match="read it again"):
        second.resolve(Action("click", 1), token=first.token)


def test_the_same_snapshot_accepts_its_own_token() -> None:
    snapshot = Snapshot([save_button()])
    assert snapshot.resolve(Action("click", 1), token=snapshot.token).eid == "btn-save"


@pytest.mark.parametrize(
    "text,expected",
    [
        ("click(3)", Action("click", 3)),
        ('type(3, "hello")', Action("type", 3, "hello")),
        ("type(3, 'hello')", Action("type", 3, "hello")),
        ("scroll(2, down)", Action("scroll", 2, "down")),
        ("  CLICK( 4 )  ", Action("click", 4)),
        ("set_value(7, 42)", Action("set_value", 7, "42")),
    ],
)
def test_actions_parse(text: str, expected: Action) -> None:
    assert parse_action(text) == expected


@pytest.mark.parametrize(
    "text,message",
    [
        ("", "empty action"),
        ("click 3", r"looks like click\(3\)"),
        ("click(three)", "must be a whole number"),
        ("click(0)", "start at 1"),
        ("2click(1)", "not an action name"),
    ],
)
def test_bad_actions_are_refused_with_a_reason(text: str, message: str) -> None:
    with pytest.raises(ActionError, match=message):
        parse_action(text)


def test_actions_are_picked_out_of_model_output() -> None:
    text = "I will save the file first.\n- click(2)\n`type(3, \"report\")`\nDone."
    assert actions_in(text) == [Action("click", 2), Action("type", 3, "report")]


def test_a_dumped_tree_survives_a_round_trip() -> None:
    elements = [save_button(), Element("t", "text", "Hi", depth=1)]
    back = tree_from_json(json.loads(dump(elements)))
    assert back == elements


def test_a_dumped_tree_accepts_reader_spellings() -> None:
    element = element_from_json({"automation_id": "a1", "control_type": "Button", "name": "Go", "rect": [1, 2, 3, 4]})
    assert (element.eid, element.role, element.rect) == ("a1", "button", Rect(1, 2, 3, 4))


def test_a_dumped_tree_must_be_a_list() -> None:
    with pytest.raises(ActionError, match="list of elements"):
        tree_from_json("nonsense")


def test_summarise_counts_what_the_model_is_shown() -> None:
    counts = summarise([save_button(), search_box(), Element("t", "text", "hi")])
    assert counts["elements"] == 3
    assert counts["actionable"] == 2
    assert counts["role:button"] == 1


def test_rect_centre_and_emptiness() -> None:
    assert Rect(10, 20, 80, 30).center == (50, 35)
    assert Rect(0, 0, 0, 30).is_empty()
    assert not Rect(0, 0, 1, 1).is_empty()
