"""The audio callback must never wait on transcription.

Measured failure this guards: with the chain's detection and recognition running
inside the PortAudio callback, on one core, reads began failing and `MicPump`
stopped - it stops on the first failed read - so the microphone died silently
while the app looked fine.
"""

from __future__ import annotations

import threading
import time

from drishti.session_build import AudioBridge
from tests.threads_alive import live, outlived


class SlowSession:
    """push_audio takes as long as a model call, which is the point."""

    def __init__(self) -> None:
        self.seen: list[bytes] = []
        self.levels: list[float] = []
        self.release = threading.Event()

    def push_audio(self, pcm: bytes) -> None:
        self.release.wait(2.0)
        self.seen.append(pcm)

    def level(self, level: float) -> None:
        self.levels.append(level)


def test_the_audio_callback_returns_before_the_model_does() -> None:
    before = live()
    session = SlowSession()
    bridge = AudioBridge(session).start()
    block = b"\x00\x00" * 320  # 20 ms at 16 kHz
    started = time.perf_counter()
    bridge.on_block(block, 0.4)
    took = time.perf_counter() - started
    assert took < 0.05, f"the callback took {took * 1000:.0f} ms while the model was busy"
    session.release.set()
    bridge.close()
    assert session.seen == [block], "the block never reached the session"
    assert session.levels == [0.4]
    assert not outlived(before), f"the worker outlived the bridge: {outlived(before)}"


def test_a_full_queue_drops_a_block_rather_than_blocking_the_callback() -> None:
    before = live()
    session = SlowSession()
    bridge = AudioBridge(session, max_blocks=2).start()
    block = b"\x00\x00" * 320
    bridge.on_block(block, 0.1)
    bridge.on_block(block, 0.1)
    bridge.on_block(block, 0.1)  # queue is full; the worker is stuck in push_audio
    assert bridge.dropped == 1, bridge.dropped
    session.release.set()
    bridge.close()
    assert not outlived(before), f"the worker outlived a full-queue bridge: {outlived(before)}"


def test_a_download_sentence_reaches_the_pill_once_the_session_exists() -> None:
    """The line is painted, not printed: that is the difference this test pins."""
    from drishti.session_build import PillSay

    printed: list[str] = []

    class Pill:
        def __init__(self) -> None:
            self.said: list[str] = []

        def say(self, text: str) -> None:
            self.said.append(text)

    class Session:
        def __init__(self) -> None:
            self.pill = Pill()
            self.painted = 0

        def paint(self) -> None:
            self.painted += 1

    say = PillSay(fallback=printed.append)
    say("Telugu speech needs a one-time 186 MB model. Downloading it now.")
    assert printed and not say.session, "before the session the line falls back to the console"
    session = Session()
    say.session = session
    say("Telugu speech is ready.")
    assert session.pill.said == ["Telugu speech is ready."], session.pill.said
    assert session.painted == 1, "the pill was not repainted, so the sentence is invisible"
