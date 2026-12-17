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


def test_a_full_queue_drops_a_block_rather_than_blocking_the_callback() -> None:
    session = SlowSession()
    bridge = AudioBridge(session, max_blocks=2).start()
    block = b"\x00\x00" * 320
    bridge.on_block(block, 0.1)
    bridge.on_block(block, 0.1)
    bridge.on_block(block, 0.1)  # queue is full; the worker is stuck in push_audio
    assert bridge.dropped == 1, bridge.dropped
    session.release.set()
    bridge.close()
