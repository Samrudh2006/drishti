"""Two lanes: a slow action must not hold up the microphone."""

from __future__ import annotations

import threading
import time

from drishti.lanes import Lanes
from drishti.live import LiveSession
from drishti.voice.stream import ScriptedBackend, StreamingTranscriber


def make_session(runner, answers=None) -> LiveSession:
    # The transcript has to be a real instruction, or the intent gate refuses it
    # before the action lane ever sees it.
    return LiveSession(
        transcriber=StreamingTranscriber(ScriptedBackend(answers=answers or ["open chrome"]), partial_every_ms=50),
        run_goal=runner,
    )


def test_the_audio_lane_keeps_running_while_a_slow_action_runs() -> None:
    started = threading.Event()
    release = threading.Event()

    def slow(goal: str, language: str = "") -> dict[str, object]:
        started.set()
        release.wait(3.0)
        return {"ok": True, "summary": goal}

    session = make_session(slow)
    lanes = Lanes(session)
    lanes.start()
    try:
        lanes.submit("open chrome")
        assert started.wait(2.0), "the action never started"
        # The action is blocked. Audio must still be consumed.
        before = lanes.stats.audio_blocks
        for _ in range(5):
            lanes.feed(b"\x00\x00" * 320, 0.0)
        deadline = time.monotonic() + 2.0
        while lanes.stats.audio_blocks < before + 5 and time.monotonic() < deadline:
            time.sleep(0.02)
        assert lanes.stats.audio_blocks >= before + 5
    finally:
        release.set()
        lanes.stop()


def test_a_final_transcript_is_queued_for_the_action_lane() -> None:
    goals: list[str] = []
    session = make_session(lambda goal, language="": goals.append(goal) or {"ok": True})
    session.hold_started()
    lanes = Lanes(session)
    lanes.start()
    try:
        # A burst of loud audio, then silence, is what the detector needs to close
        # an utterance and emit a final.
        for _ in range(20):
            lanes.feed(b"\x10\x20" * 320, 0.2)
        for _ in range(40):
            lanes.feed(b"\x00\x00" * 320, 0.0)
        deadline = time.monotonic() + 3.0
        while not goals and time.monotonic() < deadline:
            time.sleep(0.02)
        assert goals, "the final transcript never reached the action lane"
    finally:
        lanes.stop()


def test_a_failing_action_does_not_stop_the_lane() -> None:
    def boom(goal: str) -> dict[str, object]:
        raise RuntimeError("model down")

    session = make_session(boom)
    lanes = Lanes(session)
    lanes.start()
    try:
        lanes.submit("open chrome")
        lanes.submit("open chrome")
        deadline = time.monotonic() + 3.0
        while lanes.stats.actions_run < 2 and time.monotonic() < deadline:
            time.sleep(0.02)
        assert lanes.stats.actions_run >= 2
        # The session turns a raising runner into a failed step rather than an
        # exception, so the lane keeps going and the failure is on the record.
        assert session.stats.failed >= 1
    finally:
        lanes.stop()


def test_stop_ends_both_threads() -> None:
    session = make_session(lambda goal, language="": {"ok": True})
    lanes = Lanes(session)
    lanes.start()
    lanes.stop()
    assert lanes._running is False
    assert all(not thread.is_alive() for thread in lanes._threads)


def test_the_action_lane_rolls_over_and_carries_the_queue() -> None:
    from drishti.live import RolloverPolicy

    goals: list[str] = []

    def runner(goal: str, language: str = "") -> dict[str, object]:
        goals.append(goal)
        return {"ok": True, "summary": goal}

    session = make_session(runner)
    session.policy = RolloverPolicy(max_utterances=1, max_seconds=3600)
    lanes = Lanes(session)
    lanes.start()
    try:
        lanes.submit("open chrome")
        deadline = time.monotonic() + 3.0
        while lanes.stats.actions_run < 1 and time.monotonic() < deadline:
            time.sleep(0.02)
        lanes.submit("open chrome")
        deadline = time.monotonic() + 3.0
        while lanes.stats.actions_run < 2 and time.monotonic() < deadline:
            time.sleep(0.02)
        assert lanes.stats.rollovers >= 1
        assert session.stats.rollovers >= 1
        assert len(goals) >= 2
    finally:
        lanes.stop()
