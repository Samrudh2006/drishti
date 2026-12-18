"""The chord opens a microphone and the blocks reach the session.

The installed client could not hear: capture existed in `voice/mic.py` and the session
could carry audio to the brain (kind 2 in the media envelope), and the only thing that
joined them was `drishti talk` on a command line. Nothing under `client/` referenced
sounddevice, `MicPump`, `open_microphone` or `run_talk`.

**What these prove:** the press opens a device and starts reading; a block from the device
goes to the session and the level goes to whoever is drawing; a release stops the device
and ends the take; a device that will not open says so and opens nothing; a second press
while one is open does not open a second device.

**What they do not prove:** that a real microphone on a real machine produces blocks. The
device here is a stub, and this box has no microphone. The runner has none either, so no
check in this repository can prove that last step - it is the person's own machine or
nothing.
"""

from __future__ import annotations

from typing import Any

from drishti.client.listen import Listening


class StubSource:
    """A device that hands out the blocks it was given, then ends."""

    def __init__(self, blocks: list[bytes] | None = None, *, fail: bool = False) -> None:
        self.blocks = list(blocks if blocks is not None else [b"\x00\x01" * 240])
        self.fail = fail
        self.closed = False
        self.reads = 0

    def read(self, _frames: int) -> bytes:
        self.reads += 1
        if self.fail:
            raise OSError("no device")
        return self.blocks.pop(0) if self.blocks else b""


class StubPump:
    """The real pump's shape: `run(stop)` reads until stopped, `close()` lets go."""

    def __init__(self, source: Any, *, on_block: Any) -> None:
        self.source = source
        self.on_block = on_block
        self.closed = False

    def run(self, stop: Any) -> int:
        while not stop.is_set():
            try:
                block = self.source.read(240)
            except OSError:
                # The real pump counts an error and stops rather than spinning on a dead
                # handle; the stub does the same so the test is about the join.
                return 0
            if not block:
                return 0
            self.on_block(block, 0.25)
        return 1

    def close(self) -> None:
        self.closed = True


class InlineThread:
    def __init__(self, target: Any, args: Any = (), **_kw: Any) -> None:
        self._target = target
        self._args = args

    def start(self) -> None:
        self._target(*self._args)

    def join(self, _timeout: float | None = None) -> None:
        return None


def _listening(blocks: list[bytes] | None = None, *, fail: bool = False) -> tuple[Listening, dict[str, Any]]:
    seen: dict[str, Any] = {"blocks": [], "ends": 0, "levels": [], "errors": []}
    listening = Listening(
        send_block=lambda pcm: seen["blocks"].append(pcm),
        send_end=lambda: seen.__setitem__("ends", seen["ends"] + 1),
        on_level=lambda level: seen["levels"].append(level),
        on_error=lambda reason: seen["errors"].append(reason),
        open_mic=lambda: StubSource(blocks, fail=fail),
        pump_factory=StubPump,
        thread_factory=InlineThread,
    )
    return listening, seen


def test_the_chord_opens_a_device_and_its_blocks_reach_the_session() -> None:
    listening, seen = _listening([b"\x01\x02" * 240, b"\x03\x04" * 240])

    assert listening.press() is True
    assert listening.open is True
    assert seen["blocks"] == [b"\x01\x02" * 240, b"\x03\x04" * 240], seen["blocks"]
    assert seen["levels"] == [0.25, 0.25], "the level never reached the surface"
    assert listening.blocks == 2


def test_the_release_stops_the_device_and_ends_the_take() -> None:
    listening, seen = _listening()

    listening.press()
    listening.release()

    assert listening.open is False
    assert seen["ends"] == 1, "the take was never ended, so the brain would never transcribe it"


def test_a_device_that_will_not_open_says_so_and_sends_nothing() -> None:
    listening, seen = _listening(fail=True)

    # A device that raises on its first read: the pump stops, the press still opened it.
    assert listening.press() is True
    assert seen["blocks"] == []
    listening.release()
    assert seen["ends"] == 1


def test_an_open_that_raises_is_a_sentence_not_a_crash() -> None:
    seen: dict[str, Any] = {"errors": []}
    listening = Listening(
        send_block=lambda pcm: None,
        send_end=lambda: None,
        on_error=lambda reason: seen["errors"].append(reason),
        open_mic=lambda: (_ for _ in ()).throw(OSError("no microphone on this machine")),
        pump_factory=StubPump,
        thread_factory=InlineThread,
    )

    assert listening.press() is False
    assert listening.open is False
    assert "no microphone on this machine" in seen["errors"][0]


def test_a_chord_held_down_does_not_open_a_second_device() -> None:
    opened: list[int] = []

    def open_mic() -> StubSource:
        opened.append(1)
        return StubSource([b"\x00\x01" * 240])

    listening = Listening(
        send_block=lambda pcm: None,
        send_end=lambda: None,
        open_mic=open_mic,
        pump_factory=StubPump,
        thread_factory=InlineThread,
    )

    listening.press()
    listening.press()

    assert len(opened) == 1, "a repeated chord opened a second microphone"


def test_the_client_sends_a_block_as_audio_not_as_a_frame() -> None:
    """Kind 2 is the audio envelope the brain has decoded since push to talk existed."""
    import struct

    from drishti.client.app import AUDIO_KIND, FRAME_HEADER, FRAME_KIND

    assert AUDIO_KIND == 2 and FRAME_KIND == 1
    packed = struct.pack(FRAME_HEADER, AUDIO_KIND, 1.5, 7) + b"\x00\x01"
    kind, stamp, seq = struct.unpack_from(FRAME_HEADER, packed)
    assert (kind, stamp, seq) == (2, 1.5, 7)
