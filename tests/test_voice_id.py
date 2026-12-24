"""Is the person talking the person this machine belongs to?

`voice/echo.py` separates our own voice from a person's and says plainly that music or
noise we did not play counts as a person - so a television does too. `voice/speaker.py` is
the gate in front of it: the enrolled speaker's voice starts a turn, another voice does
not.

These tests use two synthesised voices with different spectra. That proves the mechanism
and the wiring; it says nothing about accuracy on a microphone, and the module says so
where a person reads it.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest

from drishti.voice import speaker
from drishti.voice.echo import PersonVoice

RATE = 16000


def voice(freq: float, *, blocks: int = 4, block_ms: int = 200, amplitude: float = 0.2) -> list[bytes]:
    """Blocks of one synthesised voice: a tone with harmonics, which is a spectrum."""
    out: list[bytes] = []
    size = int(RATE * block_ms / 1000)
    for index in range(blocks):
        t = np.arange(size, dtype=np.float32) / RATE
        # A harmonic stack with its own envelope: two "voices" differ in the shape of
        # their spectrum, which is the part a fingerprint compares.
        signal = amplitude * (
            np.sin(2 * math.pi * freq * t)
            + 0.5 * np.sin(2 * math.pi * freq * 2 * t)
            + 0.25 * np.sin(2 * math.pi * freq * 3 * t)
            + (0.1 * index) * np.sin(2 * math.pi * freq * 0.5 * t)
        )
        out.append((signal * 32767).astype(np.int16).tobytes())
    return out


HIM = 180.0
SOMEONE_ELSE = 850.0


def enrolled() -> speaker.Enrolment:
    return speaker.Enrolment.from_blocks(voice(HIM, blocks=8))


def test_his_own_voice_is_recognised() -> None:
    gate = speaker.SpeakerGate(enrolment=enrolled())
    verdicts = [gate.judge(block, block_ms=200) for block in voice(HIM)]
    assert verdicts[-1] == speaker.ENROLLED, verdicts
    assert speaker.SOMEONE_ELSE not in verdicts


def test_another_voice_is_refused_after_enough_of_it() -> None:
    gate = speaker.SpeakerGate(enrolment=enrolled())
    verdicts = [gate.judge(block, block_ms=200) for block in voice(SOMEONE_ELSE, blocks=6)]
    assert verdicts[-1] == speaker.SOMEONE_ELSE, verdicts
    # The first block must not refuse: one odd block is not a stranger, which is why the
    # verdict is held back for CONSECUTIVE_MS.
    assert verdicts[0] == speaker.NOT_SURE, verdicts


def test_one_block_of_a_stranger_does_not_refuse_the_person() -> None:
    gate = speaker.SpeakerGate(enrolment=enrolled())
    assert gate.judge(voice(SOMEONE_ELSE, blocks=1)[0], block_ms=200) == speaker.NOT_SURE
    # And his own voice clears the count, so the next stranger block starts again.
    gate.judge(voice(HIM, blocks=1)[0], block_ms=200)
    assert gate.judge(voice(SOMEONE_ELSE, blocks=1)[0], block_ms=200) == speaker.NOT_SURE


def test_a_person_voice_turn_fires_only_for_the_enrolled_speaker() -> None:
    """The property the gate exists for: another voice does not start a turn."""
    fired: list[str] = []
    gate = speaker.SpeakerGate(enrolment=enrolled())
    person = PersonVoice(_OtherVoiceOnly(), on_person=lambda: fired.append("turn"), speaker=gate)
    heard = [person.heard(block) for block in voice(SOMEONE_ELSE, blocks=6)]
    assert "other_voice" in heard, heard
    assert fired == [], "a voice that is not his started a turn"
    for block in voice(HIM, blocks=4):
        person.heard(block)
    assert fired == ["turn"], "his own voice did not start exactly one turn"


def test_without_the_gate_the_same_blocks_do_start_a_turn() -> None:
    """The gate is what makes the difference: removing it changes the behaviour."""
    fired: list[str] = []
    person = PersonVoice(_OtherVoiceOnly(), on_person=lambda: fired.append("turn"))
    for block in voice(SOMEONE_ELSE, blocks=6):
        person.heard(block)
    assert fired, "without the gate the echo gate alone should have called this a person"


def test_the_off_switch_lets_every_voice_through(monkeypatch: pytest.MonkeyPatch) -> None:
    """A gate that will not let him talk to his own assistant is the worse failure."""
    monkeypatch.setenv(speaker.ENV_SWITCH, "off")
    gate = speaker.SpeakerGate(enrolment=enrolled())
    assert gate.active is False
    assert all(gate.judge(block, block_ms=200) == speaker.NOT_SURE for block in voice(SOMEONE_ELSE, blocks=6))


def test_a_profile_round_trips_and_a_foreign_one_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "voice-profile.json"
    enrolled().save(path)
    loaded = speaker.Enrolment.load(path)
    assert loaded.blocks == 8
    assert speaker.SpeakerGate(enrolment=loaded).active
    path.write_text(json.dumps({"vector": [1.0, 0.0], "blocks": 3}), encoding="utf-8")
    with pytest.raises(ValueError):
        speaker.Enrolment.load(path)


def test_no_enrolment_means_no_refusal() -> None:
    """Before anything is enrolled the gate must change nothing at all."""
    gate = speaker.load_gate(path=Path("/nonexistent/voice-profile.json"))
    assert gate.active is False
    assert gate.judge(voice(SOMEONE_ELSE, blocks=1)[0], block_ms=200) == speaker.NOT_SURE


def test_blocks_with_no_speech_cannot_be_enrolled() -> None:
    with pytest.raises(ValueError):
        speaker.Enrolment.from_blocks([b"\x00\x00" * 400, b""])


class _OtherVoiceOnly:
    """A stand-in for the echo gate that always answers "a person".

    It is the honest stand-in here: the real gate answers "other" for anything it did not
    play, which is exactly why a television gets through it.
    """

    def classify(self, pcm: bytes, *, now: float = 0.0) -> str:
        return "other"
