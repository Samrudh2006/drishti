"""Tamil and Tanglish: the third verb-final language the instant grammar reads.

Telugu and Hindi are rewritten word by word because the verb comes last; Tamil is the
same shape and now has the same treatment, with the words a Tamil speaker wrote in the
phrase list this build ships (upstream#999). The point of these tests is the boundary:
a verb-last sentence with an app name or a key is read, a Tamil sentence the grammar
cannot read goes to the planner, and no English sentence is claimed by the Tamil lane.
"""

from __future__ import annotations

import pytest

from drishti import instant


def match(said: str, app: str | None = "Google Chrome") -> instant.Intent | None:
    return instant.match(said, app=app, platform="linux")


@pytest.mark.parametrize(
    ("said", "kind", "text"),
    [
        ("chrome open pannu", "open", "chrome"),
        ("Safari-a thira", "open", "Safari"),
        ("Chrome-ஐ open பண்ணு", "open", "Chrome"),
        ("notepad திற", "open", "notepad"),
    ],
)
def test_a_verb_last_tamil_sentence_opens_the_app_it_names(said: str, kind: str, text: str) -> None:
    got = match(said)
    assert got is not None, said
    assert got.kind == kind and got.text == text


def test_the_case_suffix_on_a_name_is_not_part_of_the_name() -> None:
    got = match("Safari-a thira")
    assert got is not None and got.text == "Safari", "a name carrying -a is still the app's name"


@pytest.mark.parametrize(
    ("said", "keys"),
    [
        ("enter press pannu", ("return",)),
        ("cmd+s அமுக்கு", ("cmd", "s")),
    ],
)
def test_a_verb_last_tamil_sentence_presses_the_keys_it_names(said: str, keys: tuple[str, ...]) -> None:
    got = match(said)
    assert got is not None, said
    assert got.kind == "press" and got.keys == keys


def test_a_tamil_sentence_the_grammar_cannot_read_is_the_planners() -> None:
    """ "escape key azhuthu" has a word in it that is not part of a chord."""
    assert match("escape key azhuthu") is None


def test_a_bare_verb_is_not_a_command() -> None:
    """ "type pannu" must not type the word "pannu", and "pannu" alone is nothing."""
    assert match("type pannu") is None
    assert match("pannu") is None


def test_a_tamil_phrase_still_goes_through_the_phrase_table() -> None:
    got = match("keela scroll pannu")
    assert got is not None and got.kind == "scroll"
    assert got.language == "ta", "the phrase table's code, not the grammar's"


def test_english_is_not_claimed_by_the_tamil_lane() -> None:
    got = match("open chrome")
    assert got is not None and got.kind == "open" and got.text == "chrome"
    assert got.language != "tanglish"


def test_a_sentence_in_no_known_language_is_still_none() -> None:
    assert match("what is the weather") is None
