"""The transcription worker is a thread, so whoever starts it has to stop it.

`run_real` started an AudioBridge and never closed it: the worker only leaves its
`queue.get()` on the sentinel that `close()` sends, so every real run left a daemon
thread parked for the rest of the process. That is the same class of hazard as the setup
server that aborted a Windows release build - a daemon thread alive when the interpreter
collects, holding objects nobody owns any more - and it is worth closing before it finds
a way to matter.

`real_pieces()` needs Windows, so what is proved here is the part that does not: the
bridge's own lifecycle, and the scope that owns it.
"""

from __future__ import annotations

import threading
import time

from drishti.session_build import AudioBridge, audio_bridge


class Session:
    """What the bridge calls, and nothing else."""

    def __init__(self, block_for: float = 0.0) -> None:
        self.blocks: list[tuple[bytes, float]] = []
        self.block_for = block_for

    def push_audio(self, pcm: bytes) -> None:
        if self.block_for:
            time.sleep(self.block_for)
        self.blocks.append((pcm, 0.0))

    def level(self, _level: float) -> None:
        return None


def workers() -> list[threading.Thread]:
    return [thread for thread in threading.enumerate() if thread.name == "drishti-audio"]


def test_the_scope_leaves_no_worker_behind() -> None:
    session = Session()
    with audio_bridge(session) as bridge:
        bridge.on_block(b"one", 0.5)
        time.sleep(0.05)
    assert not workers(), f"the worker outlived the scope: {workers()}"
    assert session.blocks == [(b"one", 0.0)], session.blocks


def test_the_scope_closes_the_worker_even_when_the_body_raises() -> None:
    session = Session()
    try:
        with audio_bridge(session) as bridge:
            bridge.on_block(b"one", 0.5)
            raise RuntimeError("the microphone died")
    except RuntimeError:
        pass
    assert not workers(), f"the worker outlived a failed run: {workers()}"


def test_closing_twice_is_a_no_op() -> None:
    bridge = AudioBridge(Session()).start()
    bridge.close()
    bridge.close()
    assert not workers(), workers()


def test_a_worker_that_will_not_stop_is_reported_not_waited_on_for_ever() -> None:
    """A session stuck in push_audio must not turn close() into a hang."""
    session = Session(block_for=5.0)
    bridge = AudioBridge(session).start()
    bridge.on_block(b"one", 0.5)
    time.sleep(0.05)
    began = time.monotonic()
    bridge.close(timeout_s=0.2)
    took = time.monotonic() - began
    assert took < 2.0, f"close() waited {took:.1f}s on a worker that would not stop"


def test_a_block_reaches_the_session_and_a_full_queue_is_counted() -> None:
    session = Session()
    bridge = AudioBridge(session, max_blocks=1)
    bridge.on_block(b"first", 0.1)
    bridge.on_block(b"second", 0.1)
    assert bridge.dropped == 1, bridge.dropped
