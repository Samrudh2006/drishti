"""The speech backends are swappable, and swapping is a config change."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from drishti.pluggable import (
    CommandSTT,
    CommandTTS,
    SpeechError,
    WhisperSTT,
    make_stt_backend,
    make_tts_backend,
    write_wav,
)


class FakeSegment:
    def __init__(self, text: str) -> None:
        self.text = text


class FakeWhisper:
    def __init__(self, texts: list[str]) -> None:
        self.texts = texts
        self.calls: list[dict[str, Any]] = []

    def transcribe(self, audio: Any, **kwargs: Any) -> tuple[list[FakeSegment], Any]:
        self.calls.append({"audio": audio, **kwargs})
        return [FakeSegment(text) for text in self.texts], SimpleNamespace(language="te", language_probability=0.9)


def test_whisper_joins_segments_and_leaves_language_auto() -> None:
    model = FakeWhisper(["naku open chrome ", "kaavali"])
    stt = WhisperSTT(model=model, language=None)
    text = stt.transcribe(np.zeros(16000, dtype=np.float32), 16000)
    assert text == "naku open chrome kaavali"
    call = model.calls[0]
    assert call["language"] is None
    assert call["task"] == "transcribe"
    assert call["vad_filter"] is True


def test_whisper_can_be_pinned_to_a_language() -> None:
    model = FakeWhisper(["namaste"])
    WhisperSTT(model=model, language="hi").transcribe(np.zeros(8000, dtype=np.float32), 16000)
    assert model.calls[0]["language"] == "hi"


def test_empty_audio_returns_empty_text() -> None:
    assert WhisperSTT(model=FakeWhisper([])).transcribe(np.zeros(0, dtype=np.float32), 16000) == ""


def test_resampling_for_non_16k_audio() -> None:
    model = FakeWhisper(["ok"])
    WhisperSTT(model=model).transcribe(np.zeros(48000, dtype=np.float32), 48000)
    assert len(model.calls[0]["audio"]) == 16000


def test_command_stt_passes_a_wav_and_reads_the_last_line(tmp_path) -> None:
    seen: dict[str, Any] = {}

    def runner(argv: list[str], **kwargs: Any) -> Any:
        seen["argv"] = argv
        seen["exists"] = __import__("pathlib").Path(argv[-1]).exists()
        return SimpleNamespace(returncode=0, stdout="loading model\nnaku open chrome kaavali\n", stderr="")

    stt = CommandSTT(["mystt.exe", "--lang", "auto"], runner=runner)
    text = stt.transcribe(np.zeros(16000, dtype=np.float32), 16000)
    assert text == "naku open chrome kaavali"
    assert seen["exists"] is True
    assert seen["argv"][:2] == ["mystt.exe", "--lang"]


def test_command_stt_reports_a_failing_program() -> None:
    def runner(argv: list[str], **kwargs: Any) -> Any:
        return SimpleNamespace(returncode=2, stdout="", stderr="no model file")

    with pytest.raises(SpeechError) as caught:
        CommandSTT(["mystt"], runner=runner).transcribe(np.zeros(100, dtype=np.float32), 16000)
    assert "no model file" in str(caught.value)


def test_command_stt_needs_a_command() -> None:
    with pytest.raises(SpeechError):
        CommandSTT([])


def test_command_tts_feeds_text_on_stdin() -> None:
    written: list[str] = []

    class FakeStdin:
        def write(self, text: str) -> None:
            written.append(text)

        def close(self) -> None:
            written.append("<closed>")

    class FakeProcess:
        stdin = FakeStdin()

        def terminate(self) -> None:
            written.append("<terminated>")

    tts = CommandTTS(["myvoice.exe"], popen=lambda argv, **kwargs: FakeProcess())
    tts.speak("నాకు open chrome కావాలి")
    assert written[0] == "నాకు open chrome కావాలి"
    assert written[1] == "<closed>"


def test_factory_picks_whisper_and_command() -> None:
    made: dict[str, Any] = {}

    def factory(**kwargs: Any) -> Any:
        made.update(kwargs)
        return "whisper-backend"

    assert make_stt_backend({"backend": "whisper", "model": "small"}, whisper_factory=factory) == "whisper-backend"
    assert made["language"] is None
    assert made["task"] == "transcribe"

    command = make_stt_backend({"backend": "command", "command": ["mystt.exe"]})
    assert isinstance(command, CommandSTT)


def test_factory_rejects_an_unknown_backend() -> None:
    with pytest.raises(SpeechError):
        make_stt_backend({"backend": "magic"})


def test_tts_factory_defaults_to_sherpa_and_allows_command() -> None:
    assert make_tts_backend({}, sherpa_loader=lambda: "kokoro") == "kokoro"
    assert isinstance(make_tts_backend({"backend": "command", "command": ["v.exe"]}), CommandTTS)


def test_write_wav_roundtrip(tmp_path) -> None:
    import wave

    path = write_wav(tmp_path / "x.wav", np.zeros(800, dtype=np.float32), 16000)
    with wave.open(str(path), "rb") as handle:
        assert handle.getframerate() == 16000
        assert handle.getnframes() == 800


def test_whisper_keeps_the_language_it_decided_it_heard() -> None:
    """A mixed Telugu-English sentence: the only evidence is what the model decided.

    The product should be able to say which language it heard rather than guess,
    so the model's own answer is kept instead of thrown away.
    """
    model = FakeWhisper(["naku open chrome kaavali"])
    stt = WhisperSTT(model=model, language=None)
    stt.transcribe(np.zeros(16000, dtype=np.float32), 16000)
    assert stt.last_language == "te"
    assert stt.last_language_probability == pytest.approx(0.9)


def test_a_backend_that_reports_no_language_leaves_it_empty() -> None:
    class Quiet:
        def transcribe(self, audio: Any, **kwargs: Any) -> tuple[list[FakeSegment], Any]:
            return [FakeSegment("hello")], SimpleNamespace()

    stt = WhisperSTT(model=Quiet(), language=None)
    assert stt.transcribe(np.zeros(16000, dtype=np.float32), 16000) == "hello"
    assert stt.last_language == ""
    assert stt.last_language_probability == 0.0


def test_the_mixed_speech_prompt_reaches_the_recogniser() -> None:
    """Whisper picks one language per call; an initial prompt is the only lever.

    A sentence that is genuinely Telugu and English is where its single guess is
    weakest, so the words we prime it with are worth asserting on.
    """
    model = FakeWhisper(["chrome open chey"])
    prompt = "Telugu and English mixed, as spoken in Hyderabad: open chey, pause chey"
    stt = WhisperSTT(model=model, language=None, prompt=prompt)
    stt.transcribe(np.zeros(16000, dtype=np.float32), 16000)
    assert model.calls[0]["initial_prompt"] == prompt
    assert model.calls[0]["language"] is None


def test_without_a_prompt_none_is_sent() -> None:
    model = FakeWhisper(["hello"])
    WhisperSTT(model=model).transcribe(np.zeros(16000, dtype=np.float32), 16000)
    assert model.calls[0]["initial_prompt"] is None
