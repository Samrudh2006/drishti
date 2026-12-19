"""What the client does with the brain's voice: a queue it can stop.

The brain streams a reply to the client as media kind 3, and until now the client
threw every media frame away - `app.py` said so in one line, "nothing to do with it
yet". A reply therefore had no queue to stop, and the stop the brain needed to send
had nowhere to land, so a person talking over a reply could not end it and a cough
in the middle of one lost the words that arrived while it was stopped.

This is the state machine: feed a block, stop, start again. It is data and counting,
so it is tested without a speaker. The sink is where sound happens, and a machine
with no audio device keeps `RecordingSink`, which keeps what it was given and plays
nothing - the queue and the stop are the same either way.
"""

from __future__ import annotations

from typing import Any

# The three media kinds the brain sends. 1 and 2 are the client's own (a frame, the
# microphone); these two are the brain's voice and the two words about it.
VOICE_KIND = 3
VOICE_STOP = 4
VOICE_START = 5

# Eight seconds of 24 kHz mono PCM16. Longer than any sentence a reply is made of,
# short enough that a stuck sink cannot grow without a bound.
MAX_BLOCK_BYTES = 24_000 * 2 * 8


class RecordingSink:
    """A sink that keeps what it was given and plays nothing. Tests, and no device."""

    def __init__(self) -> None:
        self.blocks: list[bytes] = []
        self.stops = 0

    def play(self, pcm: bytes) -> None:
        self.blocks.append(pcm)

    def stop(self) -> None:
        self.stops += 1


class SoundDeviceSink:  # pragma: no cover - needs a device and the voice extra
    """A speaker through `sounddevice`, which is the optional voice extra."""

    def __init__(self) -> None:
        import sounddevice as sd  # type: ignore[import-not-found]

        self._stream = sd.RawOutputStream(samplerate=24_000, channels=1, dtype="int16")
        self._stream.start()

    def play(self, pcm: bytes) -> None:
        self._stream.write(pcm)

    def stop(self) -> None:
        # Whatever the device had buffered is dropped, and the stream is ready for
        # the next reply: stopping is about what is queued, not about going deaf.
        self._stream.stop()
        self._stream.start()


class VoiceOut:
    """The client's side of the reply: what it takes, what it drops, and when it stops."""

    def __init__(self, sink: Any = None, *, max_block: int = MAX_BLOCK_BYTES) -> None:
        self.sink = sink if sink is not None else RecordingSink()
        self.max_block = max_block
        self.stopped = False
        self.received = 0
        self.dropped = 0
        self.played_blocks = 0

    def receive(self, kind: int, payload: bytes) -> None:
        """One media frame from the brain, by kind."""
        if kind == VOICE_KIND:
            self.feed(payload)
        elif kind == VOICE_STOP:
            self.stop()
        elif kind == VOICE_START:
            self.start()

    def feed(self, pcm: bytes) -> int:
        """A block of the reply. Returns what was handed to the sink, 0 if dropped."""
        if not pcm:
            return 0
        self.received += len(pcm)
        if self.stopped:
            # A stopped reply stays stopped until the brain starts the next one: the
            # blocks still in flight are the rest of what the person just talked over.
            self.dropped += len(pcm)
            return 0
        if len(pcm) > self.max_block:
            pcm = pcm[: self.max_block]
        self.played_blocks += 1
        self.sink.play(pcm)
        return len(pcm)

    def stop(self) -> None:
        """A person is talking over the reply: drop what is queued and go quiet."""
        self.stopped = True
        self.sink.stop()

    def start(self) -> None:
        """A new reply is beginning: the client may speak again."""
        self.stopped = False
