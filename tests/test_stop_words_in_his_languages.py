"""Stopping it in the languages this product claims, including his own.

`tests/test_utterance_characterization.py` pinned a gap: the stop list carried Hindi
and had no Telugu in it, so a Telugu speaker saying "ఆపు" was treated as ordinary
speech and went on to the planner. Drishti is Telugu first, and the word a person
says to stop it is the one word that has to work.

The rule these tests hold to is the one Telugu itself uses: the **ending** decides,
not the stem. The same stem ఆప- is a stop as "ఆపు" and as the polite "ఆపండి", and is
not a stop as "ఆపకండి" (do not stop). Hindi and English get the same treatment, so a
negated stop is never read as a stop in any of them.
"""

from __future__ import annotations

import pytest

from drishti.audio import utterance

# Telugu: the imperative, the polite form, and the other verbs people use.
TELUGU_STOP = (
    "ఆపు",
    "ఆపండి",
    "ఆగు",
    "ఆగండి",
    "రుకో",
    "రుకోండి",
    "చాలు",
)
# The same stems with a negative ending: "do not stop" asks for the opposite.
TELUGU_NEGATED = (
    "ఆపకండి",
    "ఆపవద్దు",
    "ఆపు వద్దు",
    "ఆగకండి",
)
# How he actually types and speaks it, in Latin letters.
TENGLISH_STOP = ("aapu", "aapandi", "aagandi", "ruko", "chaalu")
TENGLISH_NEGATED = ("aapakandi", "aapavaddhu", "aapu vaddu")

HINDI_STOP = ("रुको", "रुकिए", "रुकिये", "बंद करो", "बंद कीजिए")
HINDI_NEGATED = ("मत रुको", "रुको मत", "बंद मत करो")

ENGLISH_STOP = ("stop", "please stop", "stop it", "cancel")
ENGLISH_NEGATED = ("don't stop", "do not stop", "never stop")


@pytest.mark.parametrize("said", TELUGU_STOP)
def test_a_telugu_stop_is_a_stop(said: str) -> None:
    assert utterance.is_stop(said) is True


@pytest.mark.parametrize("said", TENGLISH_STOP)
def test_the_same_words_in_latin_letters_are_a_stop(said: str) -> None:
    """He speaks Tenglish, and the recogniser hands back Latin letters for it."""
    assert utterance.is_stop(said) is True


@pytest.mark.parametrize("said", HINDI_STOP + ENGLISH_STOP)
def test_the_other_languages_we_claim_are_stops_in_both_forms(said: str) -> None:
    assert utterance.is_stop(said) is True


@pytest.mark.parametrize("said", TELUGU_NEGATED)
def test_a_telugu_negative_ending_beats_the_stem(said: str) -> None:
    """ఆపకండి shares the stem of ఆపు and means the opposite; the ending decides."""
    assert utterance.is_stop(said) is False


@pytest.mark.parametrize("said", TENGLISH_NEGATED)
def test_a_tenglish_negative_is_not_a_stop(said: str) -> None:
    assert utterance.is_stop(said) is False


@pytest.mark.parametrize("said", HINDI_NEGATED + ENGLISH_NEGATED)
def test_a_negated_stop_is_never_a_stop(said: str) -> None:
    assert utterance.is_stop(said) is False


@pytest.mark.parametrize("said", ["దయచేసి ఆపండి", "సార్ ఆపండి", "कृपया रुकिए", "dayachesi aapandi"])
def test_the_polite_words_around_it_do_not_hide_a_stop(said: str) -> None:
    assert utterance.is_stop(said) is True


@pytest.mark.parametrize("said", ["ఆపు ఆపు", "ఆపండి ఆపండి", "रुको रुको", "aapu aapu"])
def test_a_stop_said_twice_is_still_a_stop(said: str) -> None:
    assert utterance.is_stop(said) is True


@pytest.mark.parametrize(
    "said",
    [
        "పాట ఆపు",  # stop the song: a media command, not a stop
        "స్క్రీన్ షాట్ తీసుకో",
        "ఆపు అని చెప్పాను",  # "I said stop": a sentence about a stop
        "आप कैसे हैं",
        "stop the timer",
    ],
)
def test_a_sentence_that_mentions_stopping_is_not_a_stop(said: str) -> None:
    """Whole utterances only: this is the distinction the module exists for."""
    assert utterance.is_stop(said) is False
