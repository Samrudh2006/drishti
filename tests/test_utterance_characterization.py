"""What a transcript is, decided on real sentences before the module is rewritten.

`tests/test_engine_utterance.py` pins the shape of the three functions - silence is
not speech, noise tags come out, a whole utterance of "stop" is a stop and a stop word
inside a task is not. What it does not do is put a person's own language in front of
the module, and this is the module that decides whether what someone said is a stop
command. Drishti is Telugu first, so the sentences here are the ones a Telugu speaker
actually says, mixed with English the way people speak, plus Hindi and English for
comparison.

Every decision below was measured from the module as it stands, not chosen. One of them
used to be a pinned gap: **Telugu stop words were not recognised** - "ఆపు", "ఆపండి" and
"రుకో" all came back as ordinary speech, while the Hindi "रुको" was a stop. That was
pinned here so a rewrite could not change it by accident, and it was reported to the
parent as a decision rather than fixed, because adding a language is a change in what
Drishti hears.

The decision was taken, and the gap is closed: the Telugu words are stops now, and a
negative ending ("ఆపకండి", "do not stop") is still not one. The matrix for that -
both languages, both forms, the negatives, and the Latin spellings he actually speaks -
lives in `tests/test_stop_words_in_his_languages.py`.
"""

from __future__ import annotations

import struct

import pytest

from drishti.audio import utterance

# What a Telugu speaker says to stop, and to ask for something.
TELUGU_STOP = ("ఆపు", "ఆపండి", "రుకో")
TELUGU_TASK = ("స్క్రీన్ షాట్ తీసుకో", "క్రోమ్ ఓపెన్ చెయ్")
HINDI_STOP = ("रुको", "बंद करो")
HINDI_TASK = ("स्क्रीनशॉट लो",)
ENGLISH_STOP = ("stop", "Stop.", "cancel", "never mind")
ENGLISH_TASK = ("stop the timer", "take a screenshot", "open Chrome")
# How the same person mixes the two in one sentence.
MIXED = ("screenshot తీసుకో", "stop చేయి", "open Chrome ప్లీజ్", "రుకో అని చెప్పాను")


@pytest.mark.parametrize("said", ENGLISH_STOP)
def test_an_english_stop_is_a_stop(said: str) -> None:
    assert utterance.is_stop(said) is True


@pytest.mark.parametrize("said", ENGLISH_TASK)
def test_an_english_task_is_not_a_stop(said: str) -> None:
    assert utterance.is_stop(said) is False


@pytest.mark.parametrize("said", HINDI_STOP)
def test_a_hindi_stop_is_a_stop(said: str) -> None:
    assert utterance.is_stop(said) is True


@pytest.mark.parametrize("said", HINDI_TASK)
def test_a_hindi_task_is_not_a_stop(said: str) -> None:
    assert utterance.is_stop(said) is False


@pytest.mark.parametrize("said", TELUGU_STOP)
def test_a_telugu_stop_is_a_stop(said: str) -> None:
    """The gap this file used to pin, closed. Drishti is Telugu first, and the word a
    Telugu speaker says to stop it is the one word that has to work."""
    assert utterance.is_stop(said) is True


@pytest.mark.parametrize("said", TELUGU_TASK)
def test_a_telugu_task_is_not_a_stop(said: str) -> None:
    assert utterance.is_stop(said) is False


@pytest.mark.parametrize("said", MIXED)
def test_a_mixed_sentence_is_a_task_not_a_stop(said: str) -> None:
    """One sentence, two languages: it is not a whole-utterance stop, so it goes to
    the planner with both languages intact."""
    assert utterance.is_stop(said) is False
    assert utterance.clean_transcript(said) == said


def test_a_stop_repeated_is_still_a_stop() -> None:
    assert utterance.is_stop("stop stop") is True
    assert utterance.is_stop("रुको रुको") is True


def test_a_noise_tag_is_never_a_stop_and_leaves_nothing_behind() -> None:
    assert utterance.clean_transcript("[BLANK_AUDIO]") == ""
    assert utterance.is_stop("[BLANK_AUDIO]") is False
    assert utterance.is_stop("(coughs)") is False


def test_polite_wrapping_does_not_hide_a_stop() -> None:
    assert utterance.is_stop("please stop") is True
    assert utterance.is_stop("stop please") is True


def test_a_script_is_kept_as_it_was_said() -> None:
    """Nothing transliterates: a Telugu sentence comes back in Telugu."""
    for said in (*TELUGU_STOP, *TELUGU_TASK, *HINDI_STOP, *MIXED):
        assert utterance.clean_transcript(said) == said


# -- what counts as a recording worth transcribing ---------------------------


def pcm(amplitude: int, seconds: float = 0.1, rate: int = 16000) -> bytes:
    count = int(rate * seconds)
    return struct.pack(f"<{count}h", *([amplitude] * count))


def test_silence_is_not_worth_transcribing() -> None:
    assert utterance.heard_speech(pcm(0, 0.5), 16000) is False
    assert utterance.heard_speech(b"", 16000) is False


def test_a_quiet_room_is_not_a_voice_but_a_loud_moment_is() -> None:
    assert utterance.heard_speech(pcm(50, 0.5), 16000) is False
    assert utterance.heard_speech(pcm(3000, 0.1), 16000) is True


def test_one_loud_moment_inside_a_quiet_recording_is_enough() -> None:
    assert utterance.heard_speech(pcm(0, 0.2) + pcm(8000, 0.05) + pcm(0, 0.2), 16000) is True
