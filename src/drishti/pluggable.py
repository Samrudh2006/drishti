"""Speech in and speech out behind one interface, with swappable backends.

Three backends each way:

- ``sherpa``   what ships today (Moonshine / SenseVoice in, Kokoro / VITS out)
- ``whisper``  faster-whisper in: multilingual, so Telugu and Tenglish survive
- ``command``  your own model as an executable: a wav path in, text out, or text
               on stdin and audio played by your program

Choosing one is a config change (``stt.backend``, ``tts.backend``), not a rewrite.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import wave
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import numpy as np


class SpeechError(RuntimeError):
    """A backend could not be built, or failed while running."""


# ------------------------------------------------------------------ speech in


def _samples(audio: Any) -> np.ndarray:
    """Float samples in [-1, 1], from either raw int16 PCM or a float array."""
    if isinstance(audio, (bytes, bytearray, memoryview)):
        raw = np.frombuffer(bytes(audio), dtype=np.int16)
        return raw.astype(np.float32) / 32768.0
    return np.asarray(audio, dtype=np.float32).reshape(-1)


class WhisperSTT:
    """faster-whisper behind the STT protocol. Multilingual by default."""

    name = "whisper"

    def __init__(
        self,
        model: Any | None = None,
        *,
        size: str = "small",
        device: str = "auto",
        compute_type: str = "auto",
        language: str | None = None,
        task: str = "transcribe",
        prompt: str = "",
        beam_size: int = 1,
        on_load: Callable[[str], None] | None = None,
    ) -> None:
        self.size = size
        self.device = device
        self.compute_type = compute_type
        self.language = language or None
        self.task = task
        # Whisper decides one language per call, so a sentence that is genuinely
        # Telugu and English is where it is least reliable. An initial prompt is
        # the only lever it offers: the words here prime it for mixed speech.
        self.prompt = prompt
        self.beam_size = beam_size
        self._model = model
        self._on_load = on_load
        # What the model decided it was hearing. Whisper picks one language per
        # call even when the speaker mixes two; keeping its answer is what lets
        # the product say which language it heard instead of guessing, and it is
        # the only evidence available for a mixed Telugu-English sentence.
        self.last_language = ""
        self.last_language_probability = 0.0

    def _load(self) -> Any:
        if self._model is not None:
            return self._model
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:  # pragma: no cover - depends on the machine
            raise SpeechError("faster-whisper is not installed. Run: pip install faster-whisper") from exc
        if self._on_load is not None:
            self._on_load(f"loading faster-whisper {self.size} on {self.device}")
        self._model = WhisperModel(self.size, device=self.device, compute_type=self.compute_type)
        return self._model

    def transcribe(
        self,
        audio: np.ndarray | bytes,
        sample_rate: int = 16_000,
        *,
        final: bool = True,
        language: str = "",
    ) -> str:
        """Text for this audio, in the shape the streaming transcriber calls it.

        The streaming layer hands over raw little-endian int16 PCM and expects
        this signature; a backend that only accepted float arrays would raise
        TypeError on every call, and the stream would swallow it and quietly
        produce no words at all. `final` is False for a partial: this backend
        transcribes whatever it is given either way.
        """
        samples = _samples(audio)
        if samples.size == 0:
            return ""
        if sample_rate != 16_000:
            samples = _resample(samples, sample_rate, 16_000)
        model = self._load()
        try:
            segments, info = model.transcribe(
                samples,
                language=(language or self.language) or None,
                initial_prompt=self.prompt or None,
                task=self.task,
                beam_size=self.beam_size,
                vad_filter=True,
                condition_on_previous_text=False,
            )
            joined = " ".join(str(getattr(seg, "text", "")).strip() for seg in segments)
            self.last_language = str(getattr(info, "language", "") or "")
            try:
                self.last_language_probability = float(getattr(info, "language_probability", 0.0) or 0.0)
            except (TypeError, ValueError):
                self.last_language_probability = 0.0
            return " ".join(joined.split())
        except Exception as exc:
            raise SpeechError(f"transcription failed: {exc}") from exc


class CommandSTT:
    """Your own recogniser as a program: receives a wav path, prints the text."""

    name = "command"

    def __init__(
        self,
        argv: Sequence[str],
        *,
        timeout_s: float = 60.0,
        runner: Callable[..., Any] | None = None,
    ) -> None:
        if not argv:
            raise SpeechError("stt.command is empty; give the program to run")
        self.argv = [str(part) for part in argv]
        self.timeout_s = timeout_s
        self._run = runner or subprocess.run

    def transcribe(
        self,
        audio: np.ndarray | bytes,
        sample_rate: int = 16_000,
        *,
        final: bool = True,
        language: str = "",
    ) -> str:
        samples = _samples(audio)
        if samples.size == 0:
            return ""
        with tempfile.TemporaryDirectory(prefix="Drishti-stt-") as folder:
            path = Path(folder) / "utterance.wav"
            write_wav(path, samples, sample_rate)
            try:
                completed = self._run(
                    self.argv + [str(path)],
                    capture_output=True,
                    text=True,
                    timeout=self.timeout_s,
                    check=False,
                )
            except FileNotFoundError as exc:
                raise SpeechError(f"cannot run {self.argv[0]}: {exc}") from exc
            except subprocess.TimeoutExpired as exc:
                raise SpeechError(f"{self.argv[0]} took longer than {self.timeout_s:.0f}s") from exc
        if getattr(completed, "returncode", 0) not in (0, None):
            detail = (getattr(completed, "stderr", "") or "").strip()[:200]
            raise SpeechError(f"{self.argv[0]} failed: {detail}")
        lines = [line.strip() for line in (completed.stdout or "").splitlines() if line.strip()]
        return lines[-1] if lines else ""


def write_wav(path: Path, samples: np.ndarray, sample_rate: int) -> Path:
    clipped = np.clip(np.asarray(samples, dtype=np.float32), -1.0, 1.0)
    pcm = (clipped * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(int(sample_rate))
        handle.writeframes(pcm.tobytes())
    return path


def _resample(samples: np.ndarray, source: int, target: int) -> np.ndarray:
    if source == target or samples.size == 0:
        return samples
    count = max(1, int(round(samples.size * float(target) / float(source))))
    positions = np.linspace(0, samples.size - 1, count)
    return np.asarray(np.interp(positions, np.arange(samples.size), samples), dtype=np.float32)


# ----------------------------------------------------------------- speech out


class CommandTTS:
    """Your own voice as a program: text on stdin, audio played by that program."""

    name = "command"

    def __init__(
        self,
        argv: Sequence[str],
        *,
        popen: Callable[..., Any] | None = None,
    ) -> None:
        if not argv:
            raise SpeechError("tts.command is empty; give the program to run")
        self.argv = [str(part) for part in argv]
        self._popen = popen or subprocess.Popen
        self._process: Any = None

    def speak(self, text: str) -> None:
        if not text.strip():
            return
        self.stop()
        try:
            self._process = self._popen(
                self.argv,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                text=True,
            )
            if self._process is not None and self._process.stdin is not None:
                self._process.stdin.write(text)
                self._process.stdin.close()
        except FileNotFoundError as exc:
            raise SpeechError(f"cannot run {self.argv[0]}: {exc}") from exc

    def stop(self) -> None:
        process, self._process = self._process, None
        if process is None:
            return
        try:
            process.terminate()
        except Exception:
            pass


# -------------------------------------------------------------------- factory


def make_stt_backend(
    config: dict[str, Any] | None = None,
    *,
    sherpa_loader: Callable[[], Any] | None = None,
    whisper_factory: Callable[..., Any] | None = None,
) -> Any:
    """Pick the speech-in backend from config. Never raises for a missing extra."""
    options = dict(config or {})
    choice = str(options.get("backend", "auto")).strip().lower()
    if choice in ("", "auto"):
        choice = "whisper" if shutil.which("python") and _has_module("faster_whisper") else "sherpa"
    if choice == "whisper":
        factory = whisper_factory or WhisperSTT
        return factory(
            size=str(options.get("model", "small")),
            device=str(options.get("device", "auto")),
            compute_type=str(options.get("compute_type", "auto")),
            language=str(options.get("language", "") or "") or None,
            task=str(options.get("task", "transcribe")),
            prompt=str(options.get("prompt", "") or ""),
        )
    if choice == "command":
        return CommandSTT(list(options.get("command") or []), timeout_s=float(options.get("timeout_s", 60.0)))
    if choice == "sherpa":
        if sherpa_loader is None:
            raise SpeechError(
                "the sherpa backend needs this build's own loader; set stt.backend to "
                "whisper or command, or pass sherpa_loader"
            )
        return sherpa_loader()
    raise SpeechError(f"unknown stt.backend {choice!r}; use whisper, sherpa or command")


def make_tts_backend(
    config: dict[str, Any] | None = None,
    *,
    sherpa_loader: Callable[[], Any] | None = None,
) -> Any:
    options = dict(config or {})
    choice = str(options.get("backend", "sherpa")).strip().lower()
    if choice in ("", "auto", "sherpa"):
        if sherpa_loader is None:
            raise SpeechError(
                "the sherpa backend needs this build's own loader; set tts.backend to command, or pass sherpa_loader"
            )
        return sherpa_loader()
    if choice == "command":
        return CommandTTS(list(options.get("command") or []))
    raise SpeechError(f"unknown tts.backend {choice!r}; use sherpa or command")


def _has_module(name: str) -> bool:
    import importlib.util

    return importlib.util.find_spec(name) is not None
