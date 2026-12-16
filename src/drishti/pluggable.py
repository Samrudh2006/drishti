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
        beam_size: int = 1,
        on_load: Callable[[str], None] | None = None,
    ) -> None:
        self.size = size
        self.device = device
        self.compute_type = compute_type
        self.language = language or None
        self.task = task
        self.beam_size = beam_size
        self._model = model
        self._on_load = on_load

    def _load(self) -> Any:
        if self._model is not None:
            return self._model
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:  # pragma: no cover - depends on the machine
            raise SpeechError(
                "faster-whisper is not installed. Run: pip install faster-whisper"
            ) from exc
        if self._on_load is not None:
            self._on_load(f"loading faster-whisper {self.size} on {self.device}")
        self._model = WhisperModel(self.size, device=self.device, compute_type=self.compute_type)
        return self._model

    def transcribe(self, audio: np.ndarray, sample_rate: int) -> str:
        samples = np.asarray(audio, dtype=np.float32).reshape(-1)
        if samples.size == 0:
            return ""
        if sample_rate != 16_000:
            samples = _resample(samples, sample_rate, 16_000)
        model = self._load()
        try:
            segments, _info = model.transcribe(
                samples,
                language=self.language,
                task=self.task,
                beam_size=self.beam_size,
                vad_filter=True,
                condition_on_previous_text=False,
            )
            joined = " ".join(str(getattr(seg, "text", "")).strip() for seg in segments)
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

    def transcribe(self, audio: np.ndarray, sample_rate: int) -> str:
        samples = np.asarray(audio, dtype=np.float32).reshape(-1)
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
                "the sherpa backend needs this build's own loader; set tts.backend to "
                "command, or pass sherpa_loader"
            )
        return sherpa_loader()
    if choice == "command":
        return CommandTTS(list(options.get("command") or []))
    raise SpeechError(f"unknown tts.backend {choice!r}; use sherpa or command")


def _has_module(name: str) -> bool:
    import importlib.util

    return importlib.util.find_spec(name) is not None


