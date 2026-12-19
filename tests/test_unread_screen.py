"""The sentence for an unread screen says the screen, and never the control."""

from __future__ import annotations

from drishti.engine.unread_screen import SENTENCE, TITLE, WAY_BACK, for_unread


def test_it_names_the_screen_and_not_a_missing_control() -> None:
    said = for_unread()
    assert said.startswith(TITLE)
    assert SENTENCE in said
    assert WAY_BACK in said
    lowered = said.lower()
    assert "could not find" not in lowered, said
    assert "not found" not in lowered, said
    assert "missing" not in lowered, said


def test_a_refused_line_is_named_and_said_to_have_been_left_alone() -> None:
    said = for_unread('click #4')
    assert "click #4" in said
    assert "did not run" in said.lower()
    assert said.index("click #4") > said.index(SENTENCE), "the line is named after the cause"


def test_an_empty_line_is_not_named_at_all() -> None:
    assert "did not run" not in for_unread("").lower()
