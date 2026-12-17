"""Where an utterance starts and ends, decided by loudness alone.

The gate listens to 16-bit mono chunks and answers with three kinds of event:
`start` when speech has lasted long enough to be a word, `speech` with the
utterance so far, and `end` when it is over. No model, no microphone, no
dependencies: a level per chunk, compared with the room.

Two endings besides the obvious one:

* The hangover. `hangover_ms` of quiet closes the utterance, so a breath between
  two words does not cut a sentence in half. Five hundred milliseconds is the
  measured floor; less clipped the words people say after a pause.
* The steady-noise escape. A fan or a hum near the microphone is not quiet to a
  level test, so on its own it would hold the utterance open until it stopped or
  the ceiling arrived. Sound that has stayed at one level and at least
  `noise_escape_db` below the loudest part of the utterance for
  `noise_escape_ms` is the room, not a voice, and it closes the utterance; the
  room then becomes the new floor. Speech rises and falls from syllable to
  syllable by more than that, which is why it is never mistaken for the room.
"""

from __future__ import annotations

import array
import math
from dataclasses import dataclass, field

# Silence, in dBFS. A chunk quieter than this is not worth measuring.
FLOOR_DBFS = -120.0
# How much of a quiet chunk joins the room's level each time, and how much
# of the old level is kept. Both written exactly, so a chunk of silence moves the
# floor by a twentieth and nothing rounds it elsewhere.
FLOOR_STEP = 0.05
FLOOR_KEEP = 0.95
# How many chunks of recent past an utterance keeps, so its first consonant is
# not lost to the level test.
KEPT_CHUNKS = 10
# The samples per second a dBFS reading is taken against.
FULL_SCALE = 32768.0


def rms_dbfs(pcm: bytes) -> float:
    """Loudness of a chunk of 16-bit mono audio, in dBFS.

    An empty chunk, a chunk with no whole sample, and digital silence all read
    `FLOOR_DBFS`: there is no signal in them to measure.
    """
    samples = array.array("h")
    samples.frombytes(pcm[: len(pcm) - len(pcm) % 2])
    if not samples:
        return FLOOR_DBFS
    mean_square = sum(sample * sample for sample in samples) / len(samples)
    if mean_square <= 0:
        return FLOOR_DBFS
    return 20 * math.log10(math.sqrt(mean_square) / FULL_SCALE)


@dataclass
class VADEvent:
    """One thing the gate has to say: `start`, `speech` or `end`."""

    kind: str
    pcm: bytes = b""  # the utterance so far, or all of it on `end`
    t: float = 0.0  # seconds since the stream began


@dataclass
class EnergyVAD:
    """A loudness gate with a room level, a hangover and a steady-noise escape."""

    rate: int = 16000
    margin_db: float = 12.0  # how far above the room counts as speech
    min_db: float = -45.0  # and never lower than this, however quiet the room
    start_ms: int = 90  # speech this long opens an utterance
    hangover_ms: int = 500  # quiet this long closes it
    noise_escape_ms: int = 750  # steady sound this long closes it too (0: never)
    noise_escape_db: float = 10.0  # at least this far under the loudest part
    noise_steady_db: float = 6.0  # and steady within this range the whole time
    max_utterance_s: float = 20.0  # the ceiling, whatever else is true
    noise_db: float = -60.0  # the room, as it stands
    _voiced_samples: int = 0
    _quiet_samples: int = 0
    _steady_samples: int = 0
    _steady_low: float = 0.0
    _steady_high: float = 0.0
    _loudest_db: float = FLOOR_DBFS
    _open: bool = False
    _audio: bytearray = field(default_factory=bytearray)
    _recent: list[bytes] = field(default_factory=list)
    _heard_samples: int = 0

    # -- what the caller sees ------------------------------------------------

    def feed(self, pcm: bytes, *, emit_speech: bool = True) -> list[VADEvent]:
        """Take one chunk and answer with what changed.

        `emit_speech=False` drops the running snapshot for callers that only
        want the boundaries; the `end` event still carries the whole utterance.
        """
        if not pcm:
            return []
        samples = len(pcm) // 2
        self._heard_samples += samples
        level = rms_dbfs(pcm)
        voiced = self._is_voice(level)
        if not self._open:
            if not voiced:
                self._room_moves(level)
            return self._waiting(pcm, samples, level, voiced)
        return self._listening(pcm, samples, level, voiced, emit_speech)

    def flush(self) -> list[VADEvent]:
        """End whatever is open, because the stream has stopped.

        The voiced count is deliberately left as it stands: a flush is the end of
        a stream, not a reason to forget how much speech just happened.
        """
        if not self._open or not self._audio:
            return []
        self._open = False
        audio = bytes(self._audio)
        self._audio = bytearray()
        return [VADEvent("end", audio, self._now)]

    # -- the two halves of feed() -------------------------------------------

    def _waiting(self, pcm: bytes, samples: int, level: float, voiced: bool) -> list[VADEvent]:
        """Before an utterance: keep the recent past, count the speech, maybe open."""
        self._recent = (self._recent + [pcm])[-KEPT_CHUNKS:]
        if voiced:
            self._voiced_samples += samples
            self._loudest_db = max(self._loudest_db, level)
        else:
            self._voiced_samples = 0
            self._loudest_db = FLOOR_DBFS
        if self._voiced_samples * 1000 < self.start_ms * self.rate:
            return []
        self._open = True
        self._quiet_samples = 0
        self._steady_samples = 0
        self._audio = bytearray(b"".join(self._recent))
        return [VADEvent("start", t=self._now)]

    def _listening(
        self, pcm: bytes, samples: int, level: float, voiced: bool, emit_speech: bool
    ) -> list[VADEvent]:
        """Inside an utterance: extend it, watch for its two quiet endings, close it."""
        self._audio.extend(pcm)
        if voiced:
            self._loudest_db = max(self._loudest_db, level)
            self._quiet_samples = 0
            self._watch_steady(level, samples)
        else:
            self._quiet_samples += samples
        out: list[VADEvent] = []
        if emit_speech:
            out.append(VADEvent("speech", bytes(self._audio), self._now))
        escaped = self.noise_escape_ms > 0 and self._steady_samples * 1000 >= self.noise_escape_ms * self.rate
        if escaped:
            # The steady sound is the room now: the next request has to rise
            # above it, and the room on its own opens nothing.
            self.noise_db = max(self.noise_db, self._steady_high)
        hangover_over = self._quiet_samples * 1000 >= self.hangover_ms * self.rate
        at_ceiling = len(self._audio) / 2 / self.rate >= self.max_utterance_s
        if hangover_over or escaped or at_ceiling:
            out.append(VADEvent("end", bytes(self._audio), self._now))
            self._open = False
            self._voiced_samples = 0
            self._loudest_db = FLOOR_DBFS
            self._audio = bytearray()
            self._recent = []
        return out

    # -- the pieces they are made of ----------------------------------------

    def _is_voice(self, level: float) -> bool:
        """A chunk is speech when it clears the room by `margin_db` and the floor."""
        return level > max(self.min_db, self.noise_db + self.margin_db)

    def _room_moves(self, level: float) -> None:
        """Follow a quiet chunk a twentieth of the way: the room changes slowly,
        and one quiet moment must not deafen the gate."""
        self.noise_db = FLOOR_KEEP * self.noise_db + FLOOR_STEP * level

    def _watch_steady(self, level: float, samples: int) -> None:
        """Track the run of quiet, steady sound that the escape is looking for.

        Speech-loud chunks break the run; silence neither extends it nor breaks
        it, because the hangover is what silence is for.
        """
        if level > self._loudest_db - self.noise_escape_db:
            self._steady_samples = 0
            return
        low = min(self._steady_low, level)
        high = max(self._steady_high, level)
        if self._steady_samples and high - low <= self.noise_steady_db:
            self._steady_low, self._steady_high = low, high
            self._steady_samples += samples
            return
        self._steady_low = self._steady_high = level
        self._steady_samples = samples

    @property
    def _now(self) -> float:
        return self._heard_samples / self.rate
