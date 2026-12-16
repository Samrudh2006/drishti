"""When a person gives text to type, the done is checked against that text."""

from drishti.engine.textcheck import requested_text, typed_as_asked


def test_exactly_forces_the_comparison_past_a_determiner() -> None:
    asked = requested_text("type exactly the code 4471 into the box")
    assert asked == "the code 4471"
    assert typed_as_asked(asked, "the code 4471")
    assert not typed_as_asked(asked, "the code 4472")


def test_literally_keeps_the_whole_phrase_when_it_contains_in() -> None:
    asked = requested_text("type literally the meeting notes are in the drive")
    assert asked == "the meeting notes are in the drive"
    assert typed_as_asked(asked, "the meeting notes are in the drive")


def test_a_colon_hands_over_what_follows_it() -> None:
    assert requested_text("type the code: 4471") == "4471"


def test_a_colon_followed_by_a_description_is_still_not_literal() -> None:
    assert requested_text("type the draft: the notes are in the drive") is None


def test_a_name_with_no_literal_at_all_is_never_refused() -> None:
    assert requested_text("type the password") is None
    assert typed_as_asked(None, "anything")
