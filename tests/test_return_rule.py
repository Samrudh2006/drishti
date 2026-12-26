"""What Return does: pressed where the field owns its submit, named otherwise, and
honoured when the user asked for it in their own words."""

from __future__ import annotations

import pytest

from drishti.brain import returnrule as rule


def test_a_search_field_presses_return() -> None:
    decision = rule.decides("AXSearchField", explicit=False)
    assert decision.action == rule.PRESS
    assert "submits its own form" in decision.reason


@pytest.mark.parametrize("role", ["AXTextArea", "field", "edit", "button", "AXSecureTextField", None, ""])
def test_anything_else_names_the_control_instead(role: str | None) -> None:
    decision = rule.decides(role, explicit=False)
    assert decision.action == rule.NAME_THE_CONTROL
    assert "Return was not pressed" in decision.reason
    # The sentence has to point somewhere, or the task stops on a rule.
    assert "Click the Search or Submit button" in decision.reason


def test_the_users_own_words_are_not_gated() -> None:
    assert rule.says_return("search for flights and press enter")
    assert rule.says_return("type the address, then Return")
    assert rule.says_return("hit ENTER")
    decision = rule.decides("AXTextArea", explicit=True)
    assert decision.action == rule.EXPLICIT
    assert "asked for Return" in decision.reason


def test_submit_is_not_the_key() -> None:
    # "submit" asks for the outcome, not the keypress; it stays a guess and is gated.
    assert not rule.says_return("submit the form")
    assert not rule.says_return("")
    assert not rule.says_return("return the book to the library")


def test_an_unnameable_focus_is_not_a_submit() -> None:
    assert rule.decides(None, explicit=False).action == rule.NAME_THE_CONTROL


def test_an_explicit_return_still_wins_over_a_role_that_would_press_anyway() -> None:
    # The trace should say the user asked, not that the role happened to allow it.
    assert rule.decides("AXSearchField", explicit=True).action == rule.EXPLICIT


def test_a_combo_box_does_not_submit_itself_on_a_screen_with_a_credential_field() -> None:
    """A login autocomplete is a combo box too: there the Return is refused."""
    for role in ("AXComboBox", "combobox"):
        decision = rule.decides(role, explicit=False, secure_field=True)
        assert decision.action == rule.NAME_THE_CONTROL, decision
        assert "could sign in or pay" in decision.reason


def test_a_search_field_still_submits_on_a_screen_with_a_credential_field() -> None:
    """The combo box is the one held back: a field that declares itself a search still submits."""
    assert rule.decides("AXSearchField", explicit=False, secure_field=True).action == rule.PRESS


def test_the_users_own_words_are_honoured_even_on_a_screen_with_a_credential_field() -> None:
    assert rule.decides("AXComboBox", explicit=True, secure_field=True).action == rule.EXPLICIT
