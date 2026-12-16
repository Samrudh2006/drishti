"""Streaming speech: decide when someone is talking, and hand back words as they land.

Two pieces, both ours:

* `EnergyVad` decides where speech starts and stops from the audio itself. It
  keeps an adaptive noise floor, so a fan or a hum becomes "silence" instead of
  triggering it, and it keeps a pre-roll buffer, so the first syllable of a word
  is not cut off by the moment the detector noticed it.
* `StreamingTranscriber` turns that into partial and final transcripts. A partial
  is what the user is still saying; a final is what they said. Partials are rate
  limited and de-duplicated, because every partial costs a model call and the
  same words arriving twice is pure waste.

Why this exists rather than "record, then transcribe": the client should be able
to show that it heard you while you are still speaking, and it should stop
transcribing the moment the room goes quiet instead of waiting for a fixed
recording length. It is also what makes an interrupted instruction work - the
final for one utterance is emitted before the next one starts.

Nothing here needs a microphone or a model: the audio comes in as frames and the
transcription is a callable, which is why the whole thing is tested here.
"""

from __future__ import annotations

import array
import math
from dataclasses import dataclass, field
from typing import Callable, Protocol, Sequence

SAMPLE_RATE = 16000
FRAME_MS = 20
FRAME_BYTES = SAMPLE_RATE * FRAME_MS // 1000 * 2  # 16-bit mono


class TranscribeBackend(Protocol):
    """Whatever actually turns audio into words: whisper, sherpa, a command."""

    def transcribe(self, pcm: bytes, *, sample_rate: int, final: bool, language: str = "") -> str:
        """Text for this audio. `final` is False for a partial, True for the end."""


@dataclass(frozen=True)
class VadConfig:
    frame_ms: int = FRAME_MS
    sample_rate: int = SAMPLE_RATE
    # A frame is speech when its RMS is this many times the noise floor.
    open_ratio: float = 3.0
    # ...and above this floor, so a silent room's own noise cannot open it.
    min_rms: float = 180.0
    # How fast the noise floor follows the room. Slow: it must not follow speech.
    floor_alpha: float = 0.05
    # Speech this long opens an utterance.
    min_speech_ms: int = 120
    # Silence this long closes it, so a pause between words does not.
    hangover_ms: int = 500
    # Audio kept before the first speech frame, so the first syllable survives.
    preroll_ms: int = 200
    # A monologue is cut here, so an utterance cannot grow without bound.
    max_utterance_ms: int = 15000


@dataclass
class SpeechEvent:
    kind: str  # "start" | "end"
    at_ms: int
    reason: str = ""


def rms(pcm: bytes) -> float:
    """Root-mean-square of 16-bit little-endian mono samples."""
    if len(pcm) < 2:
        return 0.0
    samples = array.array("h")
    samples.frombytes(pcm[: len(pcm) - (len(pcm) % 2)])
    if not samples:
        return 0.0
    total = 0
    for value in samples:
        total += value * value
    return math.sqrt(total / len(samples))


class EnergyVad:
    """Frame-by-frame speech detection with an adaptive floor and a hangover."""

    def __init__(self, config: VadConfig | None = None) -> None:
        self.config = config or VadConfig()
        self._frame_bytes = self.config.sample_rate * self.config.frame_ms // 1000 * 2
        self._preroll: list[bytes] = []
        self._preroll_frames = max(1, self.config.preroll_ms // self.config.frame_ms)
        self._floor = 0.0
        self._speaking = False
        self._speech_run = 0
        self._silence_run = 0
        self._utterance: list[bytes] = []
        self._utterance_ms = 0
        self._t_ms = 0
        self._pending_start = 0

    @property
    def speaking(self) -> bool:
        return self._speaking

    def frames(self, pcm: bytes) -> list[bytes]:
        """Split incoming audio into whole frames, carrying the remainder."""
        size = self._frame_bytes
        return [pcm[i : i + size] for i in range(0, len(pcm) - size + 1, size)]

    def push(self, pcm: bytes) -> list[SpeechEvent]:
        """Feed audio; get the speech start/end events it completes."""
        events: list[SpeechEvent] = []
        for frame in self.frames(pcm):
            events.extend(self.push_frame(frame))
        return events

    def push_frame(self, frame: bytes) -> list[SpeechEvent]:
        level = rms(frame)
        self._t_ms += self.config.frame_ms
        events: list[SpeechEvent] = []
        if self._floor == 0.0:
            # Start from the quieter of the first frame and the minimum: a loud
            # first frame must not teach the detector that loud is the floor.
            self._floor = max(1.0, min(level, self.config.min_rms))
        threshold = max(self.config.min_rms, self._floor * self.config.open_ratio)
        speech = level > threshold
        if not self._speaking:
            if not speech:
                # Only silence teaches the floor what the room sounds like.
                self._floor += self.config.floor_alpha * (level - self._floor)
                self._preroll.append(frame)
                if len(self._preroll) > self._preroll_frames:
                    self._preroll.pop(0)
                self._speech_run = 0
                return events
            self._speech_run += 1
            if self._speech_run * self.config.frame_ms < self.config.min_speech_ms:
                self._preroll.append(frame)
                if len(self._preroll) > self._preroll_frames:
                    self._preroll.pop(0)
                return events
            self._speaking = True
            self._silence_run = 0
            self._utterance = list(self._preroll) + [frame]
            self._utterance_ms = len(self._utterance) * self.config.frame_ms
            self._preroll.clear()
            events.append(SpeechEvent("start", self._t_ms, "speech"))
            return events

        self._utterance.append(frame)
        self._utterance_ms += self.config.frame_ms
        if speech:
            self._silence_run = 0
        else:
            self._silence_run += 1
        if self._silence_run * self.config.frame_ms >= self.config.hangover_ms:
            events.append(SpeechEvent("end", self._t_ms, "silence"))
            self._speaking = False
        elif self._utterance_ms >= self.config.max_utterance_ms:
            events.append(SpeechEvent("end", self._t_ms, "too_long"))
            self._speaking = False
        return events

    def current_audio(self) -> bytes:
        """The audio of the utterance in progress, without consuming it."""
        return b"".join(self._utterance)

    def close(self) -> None:
        """Mark the utterance finished without an end event (used when flushing)."""
        self._speaking = False

    def take_utterance(self) -> bytes:
        """The audio collected so far, and forget it."""
        audio = b"".join(self._utterance)
        self._utterance = []
        self._utterance_ms = 0
        self._silence_run = 0
        return audio


@dataclass
class Transcript:
    text: str
    final: bool
    at_ms: int = 0
    language: str = ""
    # How sure the recogniser was of the language it decided it was hearing, 0..1.
    # 1.0 means "the backend does not report one", not "certain": a backend with
    # nothing to say about it must not be treated as confident or as unsure.
    confidence: float = 1.0


@dataclass
class StreamStats:
    frames: int = 0
    utterances: int = 0
    partials: int = 0
    finals: int = 0
    errors: int = 0
    backend_ms: float = 0.0
    last_error: str | None = None


class StreamingTranscriber:
    """Turns frames into partials while someone speaks and a final when they stop."""

    def __init__(
        self,
        backend: TranscribeBackend,
        *,
        vad: EnergyVad | None = None,
        partial_every_ms: int = 400,
        language: str = "",
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.backend = backend
        self.vad = vad or EnergyVad()
        self.partial_every_ms = max(self.vad.config.frame_ms, int(partial_every_ms))
        self.language = language
        self._clock = clock
        self._since_partial_ms = 0
        self._last_partial = ""
        self._t_ms = 0
        self.stats = StreamStats()
        self.events: list[SpeechEvent] = []

    def _now(self) -> float:
        if self._clock is not None:
            return self._clock()
        import time

        return time.monotonic()

    def push(self, pcm: bytes) -> list[Transcript]:
        """Feed audio; get the partials and finals it produces, in order."""
        out: list[Transcript] = []
        for frame in self.vad.frames(pcm):
            self.stats.frames += 1
            self._t_ms += self.vad.config.frame_ms
            for event in self.vad.push_frame(frame):
                self.events.append(event)
                if event.kind == "start":
                    self.stats.utterances += 1
                    self._since_partial_ms = 0
                    self._last_partial = ""
                else:
                    final = self._transcribe(final=True)
                    if final is not None:
                        out.append(final)
            if not self.vad.speaking:
                continue
            self._since_partial_ms += self.vad.config.frame_ms
            if self._since_partial_ms >= self.partial_every_ms:
                self._since_partial_ms = 0
                partial = self._transcribe(final=False)
                if partial is not None:
                    out.append(partial)
        return out

    def _transcribe(self, *, final: bool) -> Transcript | None:
        audio = self.vad.take_utterance() if final else self.vad.current_audio()
        if not audio:
            return None
        started = self._now()
        try:
            text = self.backend.transcribe(
                audio, sample_rate=self.vad.config.sample_rate, final=final, language=self.language
            )
            confidence = float(getattr(self.backend, "last_language_probability", 1.0) or 1.0)
        except Exception as exc:  # a model that fails must not end the stream
            self.stats.errors += 1
            self.stats.last_error = f"{type(exc).__name__}: {exc}"
            if final:
                self.vad.take_utterance()
            return None
        finally:
            self.stats.backend_ms += (self._now() - started) * 1000.0
        text = " ".join((text or "").split())
        if not text:
            return None
        if final:
            self.stats.finals += 1
            self._last_partial = ""
        else:
            if text == self._last_partial:
                return None
            self._last_partial = text
            self.stats.partials += 1
        return Transcript(
            text=text,
            final=final,
            at_ms=self._t_ms,
            language=self.language or str(getattr(self.backend, "last_language", "") or ""),
            confidence=confidence,
        )

    def flush(self) -> Transcript | None:
        """End the utterance in progress, if any, so a final is never lost."""
        if not self.vad.speaking:
            return None
        self.vad.close()
        return self._transcribe(final=True)


def join_transcripts(transcripts: Sequence[Transcript]) -> str:
    """The finals only: what was actually said, without the half-sentences."""
    return " ".join(t.text for t in transcripts if t.final)


@dataclass
class ScriptedBackend:
    """A backend that answers from a list, for tests and for `--dry-run` demos."""

    answers: list[str] = field(default_factory=list)
    calls: list[tuple[int, bool]] = field(default_factory=list)

    def transcribe(self, pcm: bytes, *, sample_rate: int, final: bool, language: str = "") -> str:
        self.calls.append((len(pcm), final))
        if not self.answers:
            return ""
        # The last answer repeats, so a test only writes the words it cares about.
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
