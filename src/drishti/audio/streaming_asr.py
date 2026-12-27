"""Streaming speech recognition over a Whisper checkpoint, one chunk at a time.

Whisper is not a streaming model. One call takes a window of audio and answers
with the whole sentence in it, so there is nothing to hand out while a person is
still talking. Streaming here is the caller's loop: audio arrives in small
blocks, every `chunk_seconds` of new audio is decoded on its own, and the text
is published as each chunk lands, with the words so far handed to the next chunk
as a prompt so it knows where it is in the sentence.

Two ways to carry context between chunks, and the choice is measured rather than
assumed:

* Re-decode overlapping audio, and cut the replayed words off the new hypothesis
  by their timestamps. Exact, but it needs word-level timestamps, and on one CPU
  core those cost 3-4x a plain decode (a 4 s window: 2.6 s -> 10.1 s, measured,
  `evals/stt/RESULTS.md`). A streaming path that cannot keep up is not streaming.
* Overlap the text, not the audio: the committed text becomes the next chunk's
  `initial_prompt`. A plain decode, no alignment, and the cost of the choice is
  visible where it matters - a word split across a chunk boundary.

This is the second one. `evals/stt/stream_bench.py` measures what it costs in
word error rate against the same model decoding the same clip in one pass, so
the boundary loss is a number and not a hope.

Nothing here owns a thread. `push` only accumulates audio and `decode` is the
blocking call, so a caller with a microphone callback can push from that
callback and decode from its own loop.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

import numpy as np

SAMPLE_RATE = 16000
# A word said this many times in a row is a decode loop, not speech. Whisper
# loops when a chunk is a fragment cut mid-sentence, and the loop is the loudest
# failure in the streaming measurements (`RESULTS.md`): the text after it is
# usually more loop. Runs this long are collapsed to one word.
LOOP_REPEATS = 4


@dataclass
class StreamingConfig:
    """What to run, and how finely to cut the audio.

    `chunk_seconds` is the latency knob and the cost knob at once: a decode runs
    after this much new audio, so it sets how quickly a first word can appear,
    and it divides the cost of one decode over the audio it covers. A chunk
    longer than `max_chunk_seconds` is decoded early rather than waiting for a
    full one, so a long utterance cannot build an unbounded buffer.
    """

    model: str
    language: str = "te"
    chunk_seconds: float = 2.0
    max_chunk_seconds: float = 20.0
    # Audio held back so the last decode of an utterance is never a fragment.
    # A chunk of a second or less, decoded alone with a prompt in front of it, is
    # where this model loops ("word word word ..."); the measurements in
    # `RESULTS.md` show it on the end of several clips. The carry is decoded with
    # the audio after it instead, which costs at most this much extra latency at
    # the end of an utterance and nothing during it.
    carry_seconds: float = 1.0
    compute_type: str = "int8"
    cpu_threads: int = 1
    beam_size: int = 1
    sample_rate: int = SAMPLE_RATE
    # Characters of already-published text handed to the next decode as a prompt.
    # Capped because Whisper's prompt is prepended to the decoder's context: a
    # long one both costs time and starts to outweigh the audio.
    prompt_characters: int = 200
    # Injectable for tests and for a different backend: it takes a window of
    # 16 kHz mono float32 audio and answers with its text and how long the decode
    # took.
    transcribe: Callable[[np.ndarray, str | None], tuple[str, float]] | None = None


@dataclass
class Partial:
    """One thing the transcriber has to say about the audio so far."""

    text: str
    is_final: bool
    audio_seconds: float
    decode_seconds: float
    decodes: int
    # How many runs of a repeated word were collapsed in this partial's chunk.
    loops: int = 0


def collapse_loops(text: str) -> tuple[str, int]:
    """Collapse a word repeated `LOOP_REPEATS` times or more into one, and say how many runs went.

    This repairs a known decode failure, not a quality trick: the words either
    side of the run are kept, so a clip whose stream looped still scores the words
    it did hear. A count of zero means the decode did not loop.
    """
    words = text.split()
    kept: list[str] = []
    collapsed = 0
    index = 0
    while index < len(words):
        run = 1
        while index + run < len(words) and words[index + run] == words[index]:
            run += 1
        if run >= LOOP_REPEATS:
            kept.append(words[index])
            collapsed += 1
        else:
            kept.extend(words[index:index + run])
        index += run
    return " ".join(kept), collapsed


class StreamingTranscriber:
    """Turns a stream of 16 kHz mono audio into growing text.

    Call `push` with whatever arrived, `decode` when `ready` says so, and
    `finish` at the end of the utterance. `decode` returns None when there was
    nothing to decode yet, and a `Partial` otherwise.
    """

    def __init__(self, config: StreamingConfig) -> None:
        self.config = config
        self._model: Any = None
        self._buffer = np.zeros(0, dtype=np.float32)
        self._received_seconds = 0.0
        self._decoded_until = 0.0
        self._text = ""
        self._decodes = 0
        self._decode_seconds = 0.0
        self._loops = 0

    # -- audio in ---------------------------------------------------------

    def push(self, pcm: bytes | np.ndarray) -> None:
        """Add audio: 16-bit mono bytes, or float32 samples already scaled to [-1, 1]."""
        if isinstance(pcm, (bytes, bytearray, memoryview)):
            samples = np.frombuffer(bytes(pcm), dtype="<i2").astype(np.float32) / 32768.0
        else:
            samples = np.asarray(pcm, dtype=np.float32).reshape(-1)
        if samples.size == 0:
            return
        self._buffer = np.concatenate((self._buffer, samples))
        self._received_seconds += samples.size / self.config.sample_rate

    @property
    def audio_seconds(self) -> float:
        """Seconds of audio received since the first push."""
        return self._received_seconds

    @property
    def text(self) -> str:
        """Everything published so far."""
        return self._text

    def ready(self) -> bool:
        """True when enough new audio has arrived to be worth another decode."""
        pending = self._buffer.size / self.config.sample_rate
        return (pending >= self.config.chunk_seconds + self.config.carry_seconds
                or pending >= self.config.max_chunk_seconds)

    # -- text out ---------------------------------------------------------

    def decode(self) -> Partial | None:
        """Decode the audio that has arrived since the last decode.

        Blocking: this is the expensive call, and it is the caller's job to keep
        it off the audio callback's thread.
        """
        if not self.ready():
            return None
        return self._decode(final=False)

    def finish(self) -> Partial:
        """Decode whatever is left, so the last words are published."""
        if self._buffer.size == 0:
            return self._emit(final=True)
        return self._decode(final=True)

    def _decode(self, final: bool) -> Partial:
        carry = 0 if final else int(self.config.carry_seconds * self.config.sample_rate)
        window = self._buffer[: self._buffer.size - carry] if carry else self._buffer
        text, seconds = self._run(window)
        self._decodes += 1
        self._decode_seconds += seconds
        self._decoded_until = self._received_seconds
        self._buffer = self._buffer[self._buffer.size - carry:] if carry else np.zeros(0, dtype=np.float32)
        chunk, loops = collapse_loops(text.strip())
        self._loops += loops
        if chunk:
            self._text = f"{self._text} {chunk}".strip() if self._text else chunk
        return self._emit(final=final)

    def _emit(self, final: bool) -> Partial:
        return Partial(
            text=self._text,
            is_final=final,
            audio_seconds=self._received_seconds,
            decode_seconds=self._decode_seconds,
            decodes=self._decodes,
            loops=self._loops,
        )

    def _run(self, window: np.ndarray) -> tuple[str, float]:
        if self.config.transcribe is not None:
            return self.config.transcribe(window, self._prompt())
        return self._transcribe(window)

    def _transcribe(self, window: np.ndarray) -> tuple[str, float]:
        """Decode one chunk with faster-whisper, on CPU, with no VAD.

        No VAD on purpose: the caller already decided what is speech (the
        microphone path has its own gate), and a second gate here would drop the
        first syllable of a chunk it was handed mid-utterance.
        """
        import time

        if self._model is None:
            from faster_whisper import WhisperModel

            self._model = WhisperModel(
                self.config.model,
                device="cpu",
                compute_type=self.config.compute_type,
                cpu_threads=self.config.cpu_threads,
                num_workers=1,
            )
        started = time.perf_counter()
        segments, _info = self._model.transcribe(
            window,
            language=self.config.language,
            beam_size=self.config.beam_size,
            temperature=0,
            condition_on_previous_text=False,
            vad_filter=False,
            without_timestamps=True,
            initial_prompt=self._prompt(),
        )
        text = " ".join(segment.text.strip() for segment in segments)
        return text, time.perf_counter() - started

    def _prompt(self) -> str | None:
        """The tail of the published text, so the next chunk starts in context."""
        if not self._text:
            return None
        return self._text[-self.config.prompt_characters:]
