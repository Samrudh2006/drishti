"""The energy gate as it behaves today, pinned before it is rewritten.

`tests/test_engine_utterance.py` says what the gate is for: an utterance opens on
speech, closes after the hangover, and a steady hum does not hold it open. It does
not say what the numbers are. This file does, because a rewrite that keeps the
story and changes a threshold would still pass those tests.

Everything here was measured from the module as it stands, not chosen: the noise
floor's five percent step, the ninety milliseconds of speech needed to open, the
ten chunks of pre-roll the start carries, the seven hundred and fifty milliseconds
of steady sound that end an utterance, and the fact that `flush` keeps the voiced
count. If a rewrite changes one of these, a person hears it as a clipped word or a
microphone that never stops listening.
"""

from __future__ import annotations

import struct

import pytest

from drishti.audio.vad import EnergyVAD, VADEvent, rms_dbfs

RATE = 16000


def pcm(amplitude: int, seconds: float = 0.1, rate: int = RATE) -> bytes:
    count = int(rate * seconds)
    return struct.pack(f"<{count}h", *([amplitude] * count))


def kinds(events: list[VADEvent]) -> list[str]:
    return [event.kind for event in events]


def test_the_settings_are_what_the_docstring_says_they_are() -> None:
    gate = EnergyVAD()
    assert gate.rate == 16000
    assert gate.margin_db == 12.0
    assert gate.min_db == -45.0
    assert gate.start_ms == 90
    assert gate.hangover_ms == 500
    assert gate.noise_escape_ms == 750
    assert gate.noise_escape_db == 10.0
    assert gate.noise_steady_db == 6.0
    assert gate.max_utterance_s == 20.0
    assert gate.noise_db == -60.0


def test_an_event_is_a_kind_a_recording_and_a_time() -> None:
    assert VADEvent("speech").kind == "speech"
    assert VADEvent("speech").pcm == b""
    assert VADEvent("speech").t == 0.0
    assert VADEvent("end", b"\x00\x00", 1.5) == VADEvent("end", b"\x00\x00", 1.5)


def test_a_chunk_of_silence_moves_the_floor_one_twentieth_of_the_way() -> None:
    """The floor is a slow average, so one quiet chunk cannot deafen the gate."""
    gate = EnergyVAD()
    quiet = rms_dbfs(pcm(40))
    assert quiet == pytest.approx(-58.2678, abs=1e-4)
    gate.feed(pcm(40))
    assert gate.noise_db == pytest.approx(-60.0 * 0.95 + quiet * 0.05, abs=1e-9)
    for _ in range(4):
        gate.feed(pcm(40))
    expected = -60.0
    for _ in range(5):
        expected = 0.95 * expected + 0.05 * quiet
    assert gate.noise_db == pytest.approx(expected, abs=1e-9)


def test_the_floor_only_moves_while_the_gate_is_shut() -> None:
    """Inside an utterance the floor is the room it opened in, not the voice."""
    gate = EnergyVAD()
    gate.feed(pcm(6000, 0.2))
    floor = gate.noise_db
    gate.feed(pcm(0, 0.1))
    assert gate.noise_db == floor


def test_ninety_milliseconds_of_speech_opens_the_utterance_and_eighty_does_not() -> None:
    short = EnergyVAD()
    assert short.feed(pcm(6000, 0.08)) == []
    long = EnergyVAD()
    assert kinds(long.feed(pcm(6000, 0.1))) == ["start"]


def test_the_start_is_stamped_with_everything_heard_so_far() -> None:
    gate = EnergyVAD()
    for _ in range(3):
        assert gate.feed(pcm(0, 0.1)) == []
    events = gate.feed(pcm(6000, 0.1))
    assert kinds(events) == ["start"]
    assert events[0].t == pytest.approx(0.4)
    assert events[0].pcm == b"", "the start announces the utterance, it does not carry it"


def test_the_utterance_carries_the_ten_chunks_before_the_speech() -> None:
    """A word's first consonant starts below the threshold, so the gate keeps the
    recent past and prepends it when the utterance opens."""
    gate = EnergyVAD()
    for _ in range(12):  # more than the ten it keeps
        gate.feed(pcm(0, 0.1))
    gate.feed(pcm(6000, 0.1))
    (end,) = gate.flush()
    assert end.kind == "end"
    assert len(end.pcm) == 10 * 1600 * 2, "ten chunks, the voiced one among them"


def test_a_speech_event_carries_the_whole_utterance_and_its_time() -> None:
    gate = EnergyVAD()
    assert kinds(gate.feed(pcm(6000, 0.2))) == ["start"]
    (speech,) = gate.feed(pcm(6000, 0.1))
    assert (speech.kind, len(speech.pcm), speech.t) == ("speech", 9600, pytest.approx(0.3))


def test_a_caller_that_does_not_want_the_running_snapshot_still_gets_the_end() -> None:
    gate = EnergyVAD()
    gate.feed(pcm(6000, 0.2))
    assert gate.feed(pcm(6000, 0.1), emit_speech=False) == []
    for _ in range(6):
        seen = gate.feed(pcm(0, 0.1), emit_speech=False)
        if seen:
            break
    assert kinds(seen) == ["end"]
    assert len(seen[0].pcm) == 8 * 1600 * 2, "the utterance to the moment it closed"


def test_the_hangover_is_half_a_second_of_silence() -> None:
    gate = EnergyVAD()
    gate.feed(pcm(6000, 0.2))
    closed_at = None
    for chunk in range(10):
        if "end" in kinds(gate.feed(pcm(0, 0.1))):
            closed_at = chunk
            break
    assert closed_at == 4, "five chunks of 0.1 s reach the 500 ms hangover"


def test_a_voice_that_never_stops_is_still_cut_off_at_the_ceiling() -> None:
    gate = EnergyVAD(max_utterance_s=0.5)
    seen: list[str] = []
    for _ in range(4):
        seen += kinds(gate.feed(pcm(6000, 0.1)))
    assert seen == ["start", "speech", "speech", "speech"]
    assert kinds(gate.feed(pcm(6000, 0.1))) == ["speech", "end"]


def test_a_steady_hum_ends_the_utterance_and_becomes_the_new_floor() -> None:
    """A fan under the speech level is not silence, so the hangover never fires;
    the escape is what closes the utterance, and the floor rises to it."""
    gate = EnergyVAD()
    gate.feed(pcm(6000, 0.2))
    hum = rms_dbfs(pcm(1200))
    closed_at = None
    for chunk in range(20):
        if "end" in kinds(gate.feed(pcm(1200, 0.1))):
            closed_at = chunk
            break
    assert closed_at == 7, "eight chunks of 0.1 s reach the 750 ms escape"
    assert gate.noise_db == pytest.approx(hum, abs=1e-9)


def test_the_escape_can_be_switched_off() -> None:
    gate = EnergyVAD(noise_escape_ms=0)
    gate.feed(pcm(6000, 0.2))
    seen: list[str] = []
    for _ in range(10):
        seen += kinds(gate.feed(pcm(1200, 0.1)))
    assert "end" not in seen


def test_a_flush_with_nothing_open_says_nothing() -> None:
    assert EnergyVAD().flush() == []


def test_a_flush_hands_over_the_audio_and_leaves_the_voiced_count_alone() -> None:
    """The count of voiced samples is not cleared by a flush, so speech right
    after one opens an utterance sooner than a cold start would."""
    gate = EnergyVAD()
    gate.feed(pcm(6000, 0.2))
    assert kinds(gate.flush()) == ["end"]
    events = gate.feed(pcm(6000, 0.05))
    assert kinds(events) == ["start"], "fifty milliseconds is under the ninety, but the count survived"
    assert events[0].t == pytest.approx(0.25)


def test_an_empty_chunk_is_not_an_event_and_not_a_sample() -> None:
    gate = EnergyVAD()
    assert gate.feed(b"") == []
    assert gate.feed(pcm(6000, 0.1))[0].t == pytest.approx(0.1)


def test_a_half_sample_is_not_a_sample() -> None:
    assert rms_dbfs(b"\x01") == -120.0
    assert rms_dbfs(pcm(0)) == -120.0
