"""Streaming speech: the detector, the partials, and the final that must not be lost."""

from __future__ import annotations

import math
import struct
from typing import Any

from drishti.voice.stream import (
    EnergyVad,
    ScriptedBackend,
    StreamingTranscriber,
    Transcript,
    VadConfig,
    join_transcripts,
    rms,
)


def tone(ms: int, amplitude: int = 4000, sample_rate: int = 16000, freq: float = 220.0) -> bytes:
    """A sine at `amplitude`, as 16-bit little-endian mono."""
    count = int(sample_rate * ms / 1000)
    return b"".join(
        struct.pack("<h", int(amplitude * math.sin(2 * math.pi * freq * i / sample_rate))) for i in range(count)
    )


def silence(ms: int, sample_rate: int = 16000, amplitude: int = 0) -> bytes:
    return b"\x00\x00" * int(sample_rate * ms / 1000) if amplitude == 0 else tone(ms, amplitude, sample_rate, 0.0)


def test_rms_of_silence_is_zero_and_of_a_tone_is_about_its_amplitude_over_root_two() -> None:
    assert rms(silence(20)) == 0.0
    assert rms(b"") == 0.0
    assert 4000 / math.sqrt(2) * 0.95 < rms(tone(20)) < 4000 / math.sqrt(2) * 1.05


def test_silence_alone_never_opens_an_utterance() -> None:
    vad = EnergyVad()
    assert vad.push(silence(2000)) == []
    assert not vad.speaking


def test_speech_opens_after_the_minimum_and_closes_after_the_hangover() -> None:
    vad = EnergyVad()
    events = vad.push(tone(300) + silence(800))
    kinds = [e.kind for e in events]
    assert kinds == ["start", "end"]
    assert events[0].reason == "speech"
    assert events[1].reason == "silence"


def test_a_pause_between_words_does_not_end_the_utterance() -> None:
    vad = EnergyVad()
    events = vad.push(tone(300) + silence(300) + tone(300))
    assert [e.kind for e in events] == ["start"]
    assert vad.speaking
    assert [e.kind for e in vad.push(silence(600))] == ["end"]


def test_the_first_syllable_is_kept_by_the_preroll() -> None:
    vad = EnergyVad()
    vad.push(silence(300))  # the room, so the floor is real
    vad.push(tone(200))
    audio = vad.current_audio()
    # The utterance starts with pre-roll silence, not with the first loud frame.
    assert len(audio) > len(tone(200))
    assert vad.speaking


def test_a_quiet_room_does_not_trigger_and_a_fan_does_not_either() -> None:
    vad = EnergyVad(VadConfig(min_rms=180.0, open_ratio=3.0))
    assert vad.push(silence(1000, amplitude=40)) == []
    assert not vad.speaking


def test_a_long_monologue_is_cut_rather_than_growing_forever() -> None:
    vad = EnergyVad(VadConfig(max_utterance_ms=600))
    events = vad.push(tone(2000))
    # Continuous speech is cut at the cap, and the next window opens after it.
    assert events[0].kind == "start"
    assert events[1].kind == "end" and events[1].reason == "too_long"


def test_partials_arrive_while_speaking_and_a_final_when_it_stops() -> None:
    backend = ScriptedBackend(answers=["open", "open chrome", "open chrome and search"])
    transcriber = StreamingTranscriber(backend, partial_every_ms=200)
    out = transcriber.push(tone(400) + silence(800))
    assert out[-1].final is True
    assert out[-1].text == "open chrome and search"
    assert all(not t.final for t in out[:-1])
    # Partials grow while the words arrive, and the same text is not repeated.
    assert [t.text for t in out[:-1]][:2] == ["open", "open chrome"]
    assert transcriber.stats.utterances == 1
    assert transcriber.stats.finals == 1
    assert join_transcripts(out) == "open chrome and search"


def test_the_same_partial_twice_is_not_sent_twice() -> None:
    backend = ScriptedBackend(answers=["hello", "hello", "hello there", "hello there"])
    transcriber = StreamingTranscriber(backend, partial_every_ms=100)
    out = transcriber.push(tone(600) + silence(700))
    assert [t.text for t in out if not t.final] == ["hello", "hello there"]
    assert out[-1].final is True


def test_partials_are_rate_limited_so_the_model_is_not_called_every_frame() -> None:
    backend = ScriptedBackend(answers=["a"] * 50)
    transcriber = StreamingTranscriber(backend, partial_every_ms=400)
    transcriber.push(tone(2000))
    # 2 seconds of speech at one partial per 400 ms, not one per 20 ms frame.
    assert transcriber.stats.partials <= 6
    assert len(backend.calls) <= 7


def test_a_backend_failure_is_counted_and_does_not_end_the_stream() -> None:
    class Flaky:
        def __init__(self) -> None:
            self.calls = 0

        def transcribe(self, pcm: bytes, *, sample_rate: int, final: bool, language: str = "") -> str:
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("model not loaded")
            return "recovered"

    transcriber = StreamingTranscriber(Flaky(), partial_every_ms=100)
    out = transcriber.push(tone(400) + silence(800))
    assert transcriber.stats.errors == 1
    assert "model not loaded" in (transcriber.stats.last_error or "")
    assert out[-1].final is True
    assert out[-1].text == "recovered"


def test_an_empty_transcription_is_not_sent() -> None:
    transcriber = StreamingTranscriber(ScriptedBackend(answers=["", ""]), partial_every_ms=100)
    assert transcriber.push(tone(300) + silence(800)) == []


def test_flush_produces_a_final_for_speech_still_in_progress() -> None:
    transcriber = StreamingTranscriber(ScriptedBackend(answers=["half a sentence"]), partial_every_ms=10_000)
    transcriber.push(tone(300))
    final = transcriber.flush()
    assert final is not None and final.final and final.text == "half a sentence"
    assert transcriber.flush() is None


def test_the_language_is_passed_to_the_backend_and_kept_on_the_transcript() -> None:
    seen: list[str] = []

    class Recorder:
        def transcribe(self, pcm: bytes, *, sample_rate: int, final: bool, language: str = "") -> str:
            seen.append(language)
            return "namaste"

    transcriber = StreamingTranscriber(Recorder(), language="te", partial_every_ms=100)
    out = transcriber.push(tone(300) + silence(800))
    assert seen and set(seen) == {"te"}
    assert out[-1].language == "te"


def test_the_audio_handed_to_a_final_contains_the_whole_utterance() -> None:
    calls: list[tuple[int, bool]] = []

    class Sizer:
        def transcribe(self, pcm: bytes, *, sample_rate: int, final: bool, language: str = "") -> str:
            calls.append((len(pcm), final))
            return "x"

    transcriber = StreamingTranscriber(Sizer(), partial_every_ms=200)
    transcriber.push(tone(300) + silence(800))
    partial_bytes, final_bytes = calls[0][0], calls[-1][0]
    assert calls[-1][1] is True
    assert final_bytes > partial_bytes


def test_join_transcripts_keeps_only_what_was_actually_said() -> None:
    transcripts = [
        Transcript("open", final=False),
        Transcript("open chrome", final=False),
        Transcript("open chrome now", final=True),
    ]
    assert join_transcripts(transcripts) == "open chrome now"


def test_a_second_utterance_gets_its_own_final() -> None:
    backend = ScriptedBackend(answers=["first", "second"])
    transcriber = StreamingTranscriber(backend, partial_every_ms=10_000)
    first = transcriber.push(tone(300) + silence(800))
    second = transcriber.push(tone(300) + silence(800))
    assert [t.text for t in first] == ["first"]
    assert [t.text for t in second] == ["second"]
    assert transcriber.stats.utterances == 2
    assert transcriber.stats.finals == 2


def test_the_real_whisper_backend_can_be_driven_by_the_stream() -> None:
    """The voice path on his machine: WhisperSTT behind StreamingTranscriber.

    The streaming layer calls its backend with raw PCM and the keywords
    sample_rate, final and language. A backend whose signature did not match
    would raise TypeError on every call, the stream would swallow it into its
    error count, and the product would hear nothing at all - which is exactly
    what this test exists to catch.
    """
    from types import SimpleNamespace

    from drishti.pluggable import WhisperSTT

    class Segment:
        def __init__(self, text: str) -> None:
            self.text = text

    class Model:
        def transcribe(self, audio: Any, **kwargs: Any) -> tuple[list[Segment], Any]:
            assert kwargs.get("language") is None  # auto-detect unless told
            return [Segment("naku open chrome kaavali")], SimpleNamespace(language="te", language_probability=0.8)

    stt = WhisperSTT(model=Model(), language=None)
    transcriber = StreamingTranscriber(stt, partial_every_ms=200)
    out = transcriber.push(tone(500) + silence(900))
    assert out, f"the stream produced nothing: {transcriber.stats}"
    assert out[-1].final is True
    assert out[-1].text == "naku open chrome kaavali", out[-1].text
    assert transcriber.stats.errors == 0, transcriber.stats.last_error
    assert stt.last_language == "te"
