"""Which path an element action takes, and whether the pointer moves.

No desktop needed: the caller passes the pattern names the control reported, so
the decision is ordinary data. These are the cases that decide whether "the
pointer stays put" is true, so the interesting ones are the refusals and the
fallbacks rather than the happy path.
"""

from __future__ import annotations

import pytest

from drishti.structure.patterns import choose_press, choose_type, needs_cursor


def test_a_button_that_offers_invoke_is_pressed_without_the_pointer() -> None:
    plan = choose_press("button", {"invoke"})
    assert (plan.action, plan.pattern, plan.cursor) == ("invoke", "invoke", False)


def test_a_button_with_no_pattern_is_a_click_and_says_so() -> None:
    plan = choose_press("button", set())
    assert plan.action == "click"
    assert plan.cursor is True
    assert "no usable pattern" in plan.why


def test_a_disabled_button_is_refused_rather_than_clicked() -> None:
    """A click on a disabled control is a wasted action and a confusing frame."""
    plan = choose_press("button", {"invoke"}, disabled=True)
    assert plan.action == "refuse"
    assert plan.cursor is False
    assert "disabled" in plan.why


def test_a_list_item_that_offers_selection_is_selected() -> None:
    plan = choose_press("listitem", {"selectionitem", "invoke"})
    assert (plan.action, plan.pattern, plan.cursor) == ("select", "selectionitem", False)


def test_a_checkbox_that_offers_toggle_is_toggled() -> None:
    plan = choose_press("checkbox", {"toggle"})
    assert (plan.action, plan.pattern, plan.cursor) == ("toggle", "toggle", False)


def test_a_combobox_that_only_offers_expand_is_expanded() -> None:
    plan = choose_press("combobox", {"expand"})
    assert (plan.action, plan.pattern, plan.cursor) == ("expand", "expand", False)


def test_an_unexpected_role_still_uses_a_pattern_the_control_offers() -> None:
    """The control is the thing that does the work, so it outranks our role table."""
    plan = choose_press("pane", {"invoke"})
    assert plan.action == "invoke"
    assert plan.cursor is False


def test_a_field_with_a_value_pattern_is_set_without_typing() -> None:
    plan = choose_type("edit", {"value"})
    assert (plan.action, plan.pattern, plan.cursor) == ("set_value", "value", False)
    assert plan.follow_up is None


def test_a_search_box_can_ask_for_a_return_after_the_value() -> None:
    """SetValue does not type, and a search box that listens for keys needs one.

    The Return is a keystroke, so the pointer still does not move.
    """
    plan = choose_type("edit", {"value"}, needs_return=True)
    assert plan.action == "set_value"
    assert plan.follow_up == "return"
    assert plan.cursor is False


def test_a_read_only_field_is_refused_rather_than_typed_at() -> None:
    """Keys into a read-only field are ignored by the control, so refusing is honest."""
    plan = choose_type("edit", {"value"}, readonly=True)
    assert plan.action == "refuse"
    assert plan.cursor is False
    assert "read-only" in plan.why


def test_a_field_with_no_value_pattern_is_typed_at_and_moves_the_pointer() -> None:
    plan = choose_type("edit", set())
    assert plan.action == "type"
    assert plan.cursor is True


def test_a_disabled_field_is_refused() -> None:
    assert choose_type("edit", {"value"}, disabled=True).action == "refuse"


def test_an_unknown_pattern_name_is_ignored() -> None:
    plan = choose_press("button", {"somethingnew"})
    assert plan.action == "click"


@pytest.mark.parametrize(
    "role", ["button", "edit", "listitem", "checkbox", "combobox", "document", "pane", "slider", "unknown"]
)
def test_every_plan_says_whether_the_pointer_moves(role: str) -> None:
    """The label is the measurement: no plan is allowed to be silent about it."""
    for plan in (choose_press(role, {"invoke", "value", "selectionitem", "toggle", "expand"}), choose_press(role, set())):
        assert isinstance(plan.cursor, bool)
        assert plan.why


def test_the_cursor_count_is_the_number_that_gets_reported() -> None:
    plans = [choose_press("button", {"invoke"}), choose_press("button", set()), choose_type("edit", set())]
    assert needs_cursor(plans) == 2
    assert needs_cursor([]) == 0
