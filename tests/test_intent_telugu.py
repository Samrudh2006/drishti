"""A Telugu speaker's commands, measured before any of this was written.

Every case here is a sentence the classifier was actually run on, and the answers below
are the ones it gave at the time this file was added - the two that are wrong, and the
ones that must not change while they are fixed.

The bug was not a missing word list. `_words()` kept only Latin letters, so a
Telugu-script word was dropped before any list was consulted: every list we might have
written would have changed nothing. The first two tests say that directly - a script
instruction has to reach the list at all - and the rest are the words and endings.
"""

from __future__ import annotations

import pytest

from drishti import intent
from drishti.audio import utterance

SCRIPT_COMMANDS = (
    "స్క్రీన్ షాట్ తీసుకో",  # take a screenshot
    "ఓపెన్ చెయ్యి",  # open it
    "ఆ పేజీ చూడు",  # look at that page
    "పేరు మార్చు",  # change the name
    "ఎంటర్ కొట్టు",  # hit enter
    "ఫైల్ పంపు",  # send the file
    "మొదలుపెట్టు",  # start it
)

POLITE = (
    "స్క్రీన్ షాట్ తీసుకోండి",
    "ఓపెన్ చేయండి",
    "ఆ పేజీ చూడండి",
    "పేరు మార్చండి",
    "ఫైల్ పంపండి",
)

NEGATIVE = (
    "చెయ్యకు",  # don't do it
    "ఆపకు",  # don't stop it
    "తీసుకోకు",  # don't take it - the positive stem తీసుకో is inside this word
)


def test_a_script_word_reaches_the_word_list_at_all() -> None:
    words = intent._words("స్క్రీన్ షాట్ తీసుకో")
    assert "తీసుకో" in words, f"the tokenizer dropped the script word: {words}"


@pytest.mark.parametrize("said", SCRIPT_COMMANDS)
def test_a_telugu_script_command_is_an_instruction(said: str) -> None:
    got = intent.classify(said)
    assert got.kind == "instruction", got.line()
    assert got.confidence >= 0.85, got.line()


@pytest.mark.parametrize("said", POLITE)
def test_the_polite_ending_is_the_same_instruction(said: str) -> None:
    got = intent.classify(said)
    assert got.kind == "instruction", got.line()
    assert got.confidence == intent.classify(SCRIPT_COMMANDS[0]).confidence or got.confidence >= 0.85


@pytest.mark.parametrize("said", NEGATIVE)
def test_the_negative_ending_wins_over_the_stem(said: str) -> None:
    """A refusal is an aside at 0.9 on the same path the romanised negations use, so it
    is never actionable and never a guess."""
    got = intent.classify(said)
    assert got.kind == "aside", got.line()
    assert got.confidence == 0.9, got.line()
    assert not got.actionable, got.line()


@pytest.mark.parametrize("said", ("chrome open chey vaddu", "ఓపెన్ చేయవద్దు", "ఫైల్ పంపవద్దు"))
def test_a_refusal_never_acts_even_with_an_imperative_in_it(said: str) -> None:
    got = intent.classify(said)
    assert not got.actionable, got.line()


def test_the_romanised_forms_keep_working_and_gain_their_variants() -> None:
    for said in ("screenshot teesko", "screenshot teesuko", "file pampu", "open chey", "open cheyyi"):
        got = intent.classify(said)
        assert got.kind == "instruction", f"{said}: {got.line()}"


def test_a_telugu_stop_word_stops_the_microphone() -> None:
    for said in ("ఆపు", "ఆపండి", "రుకో", "రుకోండి", "ఆగు", "ఆగండి"):
        assert utterance.is_stop(said), said
    assert utterance.is_stop("ఆపు ఆపు")
    assert not utterance.is_stop("స్క్రీన్ షాట్ తీసుకో")
