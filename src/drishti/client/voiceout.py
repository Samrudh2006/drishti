"""What the client does with the brain's voice: a queue it can pause, and resume.

The brain streams a reply to the client as media kind 3, and until this module the
client threw every media frame away - `app.py` said so in one line, "nothing to do
with it yet". A reply therefore had nothing to hold and the stop the brain sends had
nowhere to land, so a person talking over a reply could not end it and a cough in the
middle of one lost the words that arrived while it was stopped.

A stop is a pause here, not a discard: the blocks the client is holding stay held,
and the next `voice_start` plays them in order. What a resume recovers is only the
audio that was already generated, which is a fraction of the reply - the brain
cancels its speech on a stop, so the rest of the reply was never synthesized and
there is nothing to play. That limit is the honest half of this module, and the
README says it in the same words.

Everything here is data and counting, so it is tested without a speaker. The sink is
where sound happens, and it is the only difference between a runner and a laptop: a
machine with no audio device keeps `RecordingSink`, which keeps what it was given and
plays nothing.
"""

from __future__ import annotations

from typing import Any

# The three media kinds the brain sends. 1 and 2 are the client's own (a frame, the
# microphone); these are the brain's voice and the two words about it.
VOICE_KIND = 3
VOICE_STOP = 4
VOICE_START = 5

# Eight seconds of 24 kHz mono PCM16. Longer than any sentence a reply is made of,
# short enough that a paused reply cannot grow without a bound.
MAX_HELD_BYTES = 24_000 * 2 * 8


class RecordingSink:
    """A sink that keeps what it was given and plays nothing. Tests, and no device."""

    def __init__(self) -> None:
        self.blocks: list[bytes] = []
        self.pauses = 0
        self.resumes = 0

    def play(self, pcm: bytes) -> None:
        self.blocks.append(pcm)

    def pause(self) -> None:
        self.pauses += 1

    def resume(self) -> None:
        self.resumes += 1


class SoundDeviceSink:  # pragma: no cover - needs a device and the voice extra
    """A speaker through `sounddevice`, which is the optional voice extra.

    The device holds only what it is playing. The words that survive a pause are in
    `VoiceOut`, not here, so pausing the device is all this has to do.
    """

    def __init__(self) -> None:
        import sounddevice as sd  # type: ignore[import-not-found]

        self._stream = sd.RawOutputStream(samplerate=24_000, channels=1, dtype="int16")
        self._stream.start()

    def play(self, pcm: bytes) -> None:
        self._stream.write(pcm)

    def pause(self) -> None:
        self._stream.stop()

    def resume(self) -> None:
        self._stream.start()


class VoiceOut:
    """The client's side of the reply: what it takes, what it holds, and when it plays."""

    def __init__(self, sink: Any = None, *, max_held: int = MAX_HELD_BYTES) -> None:
        self.sink = sink if sink is not None else RecordingSink()
        self.max_held = max_held
        self.paused = False
        self.held: list[bytes] = []
        self.held_bytes = 0
        self.received = 0
        self.lost = 0
        self.played_blocks = 0
        self.resumed_blocks = 0

    def receive(self, kind: int, payload: bytes) -> None:
        """One media frame from the brain, by kind."""
        if kind == VOICE_KIND:
            self.feed(payload)
        elif kind == VOICE_STOP:
            self.pause()
        elif kind == VOICE_START:
            self.resume()

    def feed(self, pcm: bytes) -> int:
        """A block of the reply. Returns what was played or held, 0 if it was lost."""
        if not pcm:
            return 0
        self.received += len(pcm)
        if self.paused:
            # Nothing is played while a person is talking over the reply, and nothing
            # is thrown away either: the block waits for the next start.
            return self._hold(pcm)
        self.played_blocks += 1
        self.sink.play(pcm)
        return len(pcm)

    def _hold(self, pcm: bytes) -> int:
        room = self.max_held - self.held_bytes
        if room <= 0:
            # The bound is reached: the newest block is dropped rather than the oldest,
            # so what is kept is the reply from where the pause began and not a hole in
            # the middle of it. Counted, because a silent gap is worse than a short one.
            self.lost += len(pcm)
            return 0
        kept = pcm[:room]
        self.held.append(kept)
        self.held_bytes += len(kept)
        self.lost += len(pcm) - len(kept)
        return len(kept)

    def pause(self) -> None:
        """A person is talking over the reply: stop playing, and hold the rest."""
        self.paused = True
        self.sink.pause()

    def resume(self) -> None:
        """The next reply begins: play what was held, in the order it arrived."""
        self.paused = False
        self.sink.resume()
        held, self.held, self.held_bytes = self.held, [], 0
        for block in held:
            self.played_blocks += 1
            self.resumed_blocks += 1
            self.sink.play(block)
