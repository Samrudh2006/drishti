"""What a recording is, before anything is planned: speech or silence, and stop.

Two pure modules decide whether a recording is worth transcribing and whether
the whole of it was "stop", plus the energy gate that finds the end of an
utterance. None of it needs a microphone.

Both modules are named once each, so pointing them at our copies runs the same
tests.
"""

from __future__ import annotations

import importlib
import os
import struct
from typing import Any

import pytest

UTTERANCE = os.environ.get("DRISHTI_UTTERANCE_MODULE", "vendored.audio.utterance")
VAD = os.environ.get("DRISHTI_VAD_MODULE", "vendored.audio.vad")


def utterance() -> Any:
    return importlib.import_module(UTTERANCE)


def vad() -> Any:
    return importlib.import_module(VAD)


def pcm(amplitude: int, seconds: float = 0.1, rate: int = 16000) -> bytes:
    """16-bit mono samples at one level."""
    count = int(rate * seconds)
    return struct.pack(f"<{count}h", *([amplitude] * count))


# -------------------------------------------------------------------- silence


def test_silence_is_not_speech() -> None:
    assert utterance().heard_speech(pcm(0), 16000) is False
    assert utterance().heard_speech(b"", 16000) is False


def test_a_loud_moment_is_speech() -> None:
    assert utterance().heard_speech(pcm(3000), 16000) is True


def test_one_loud_moment_in_a_quiet_recording_is_enough() -> None:
    quiet = pcm(0, 0.2)
    loud = pcm(8000, 0.05)
    assert utterance().heard_speech(quiet + loud + quiet, 16000) is True


def test_a_quiet_room_is_not_a_voice() -> None:
    assert utterance().heard_speech(pcm(50), 16000) is False


# ----------------------------------------------------------------- transcript


@pytest.mark.parametrize(
    ("said", "cleaned"),
    [
        ("[BLANK_AUDIO]", ""),
        ("[ Silence ]", ""),
        ("(coughs)", ""),
        ("*laughs*", ""),
        ("\u266a \u266b", ""),
        ("open [BLANK_AUDIO] the settings", "open the settings"),
        ("  open   the settings  ", "open the settings"),
        ("", ""),
        (None, ""),
    ],
)
def test_a_transcript_keeps_the_words_and_drops_the_noise_tags(said: str | None, cleaned: str) -> None:
    assert utterance().clean_transcript(said) == cleaned


# ----------------------------------------------------------------- stop words


@pytest.mark.parametrize(
    "said",
    ["stop", "Stop.", "STOP!", "stop stop", "ok stop", "please stop", "stop please", "arrête", "hey stop"],
)
def test_a_whole_utterance_of_stop_is_a_stop(said: str) -> None:
    assert utterance().is_stop(said) is True


@pytest.mark.parametrize(
    "said",
    ["stop the timer", "don't stop", "open the settings", "", "stops", "stop the stop button"],
)
def test_a_stop_word_inside_a_task_is_not_a_stop(said: str) -> None:
    assert utterance().is_stop(said) is False


def test_a_noise_tag_alone_is_not_a_stop() -> None:
    assert utterance().is_stop("[BLANK_AUDIO]") is False


# ---------------------------------------------------------------- the energy gate


def test_the_loudness_of_a_chunk_is_in_dbfs() -> None:
    assert vad().rms_dbfs(pcm(0)) == -120.0
    assert vad().rms_dbfs(b"") == -120.0
    assert vad().rms_dbfs(pcm(32767)) == pytest.approx(0.0, abs=0.1)
    assert vad().rms_dbfs(pcm(3277)) == pytest.approx(-20.0, abs=0.2)


def test_an_utterance_opens_on_speech_and_closes_after_the_hangover() -> None:
    gate = vad().EnergyVAD()
    kinds = [event.kind for event in gate.feed(pcm(6000, 0.2))]
    assert kinds == ["start"], "speech opens the utterance"

    closed: list[str] = []
    for _ in range(12):  # 12 x 0.1 s of silence, past the 500 ms hangover
        closed += [event.kind for event in gate.feed(pcm(0, 0.1))]
    assert "end" in closed


def test_silence_alone_never_opens_an_utterance() -> None:
    gate = vad().EnergyVAD()
    assert gate.feed(pcm(0, 0.5)) == []


def test_the_utterance_carries_the_audio_it_heard() -> None:
    gate = vad().EnergyVAD()
    gate.feed(pcm(6000, 0.2))
    events = gate.flush()
    assert events and events[-1].kind == "end"
    assert events[-1].pcm, "the end event carries the whole utterance"
    assert events[-1].t >= 0.0


def test_a_steady_hum_is_not_an_utterance_that_never_ends() -> None:
    """A fan close to the mic is not silence to an energy gate, so a steady
    sound below the speech level ends the utterance rather than holding it open."""
    gate = vad().EnergyVAD()
    gate.feed(pcm(6000, 0.2))
    seen: list[str] = []
    for _ in range(40):  # 4 s of a hum just under the speech level
        seen += [event.kind for event in gate.feed(pcm(1200, 0.1))]
    assert "end" in seen


def test_an_event_says_what_it_is_and_when() -> None:
    event = vad().VADEvent(kind="start")
    assert (event.kind, event.pcm, event.t) == ("start", b"", 0.0)
