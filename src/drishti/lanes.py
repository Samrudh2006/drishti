"""Two lanes: one hears, one acts, and neither waits for the other.

The failure this fixes was found in review: talking while it works slows it down,
because the microphone and the action share one budget. Here they are two
threads with two queues, so a slow action never delays the waveform or the next
partial, and a long sentence never delays the step that is running.

What the lanes share is the session, and the rule is that neither ever waits on
the other. The transcriber belongs to the audio lane; the running task belongs to
the action lane; the only shared thing is what the pill shows, and for a display
the last write winning is the right trade - a lock held across a slow action
would put the microphone behind it, which is the exact failure this module exists
to fix.
"""

from __future__ import annotations

import queue
import threading
from dataclasses import dataclass
from typing import Any, Callable

from .live import LiveSession

STOP = None


@dataclass
class LaneStats:
    audio_blocks: int = 0
    transcripts_queued: int = 0
    actions_run: int = 0
    audio_errors: int = 0
    action_errors: int = 0
    rollovers: int = 0
    max_audio_wait_ms: float = 0.0


class Lanes:
    """The audio lane and the action lane, over one session."""

    def __init__(
        self,
        session: LiveSession,
        *,
        on_transcript: Callable[[str], None] | None = None,
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        self.session = session
        self.stats = LaneStats()
        self._audio_in: queue.Queue[Any] = queue.Queue()
        self._actions: queue.Queue[Any] = queue.Queue()
        self._threads: list[threading.Thread] = []
        self._on_transcript = on_transcript
        self._on_error = on_error
        self._running = False

    # -- lifecycle ---------------------------------------------------------

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._threads = [
            threading.Thread(target=self._audio_loop, name="drishti-audio", daemon=True),
            threading.Thread(target=self._action_loop, name="drishti-action", daemon=True),
        ]
        for thread in self._threads:
            thread.start()

    def stop(self, *, timeout: float = 2.0) -> None:
        self._audio_in.put(STOP)
        self._actions.put(STOP)
        for thread in self._threads:
            thread.join(timeout=timeout)
        self._running = False

    # -- input -------------------------------------------------------------

    def feed(self, pcm: bytes, level: float | None = None) -> None:
        """Audio in, with the level the waveform should show. Never blocks on an action."""
        self._audio_in.put((pcm, level))

    def submit(self, transcript: str) -> None:
        """A finished utterance, queued for the action lane."""
        self.stats.transcripts_queued += 1
        self._actions.put(transcript)

    def wait_idle(self, timeout: float = 5.0) -> bool:
        """Wait until both queues are empty. For tests and for shutdown."""
        deadline = threading.Event()
        waited = 0.0
        while waited < timeout:
            if self._audio_in.empty() and self._actions.empty():
                return True
            deadline.wait(0.02)
            waited += 0.02
        return False

    # -- the lanes ---------------------------------------------------------

    def _audio_loop(self) -> None:
        while True:
            item = self._audio_in.get()
            if item is STOP:
                return
            pcm, level = item
            try:
                transcripts = self.session.push_audio(pcm)
                if level is not None:
                    self.session.level(level)
                for transcript in transcripts:
                    if transcript.final:
                        self.submit(transcript.text)
                    elif self._on_transcript is not None:
                        self._on_transcript(transcript.text)
                self.stats.audio_blocks += 1
            except Exception as exc:  # a bad block must not kill the lane
                self.stats.audio_errors += 1
                if self._on_error is not None:
                    self._on_error(f"audio: {type(exc).__name__}: {exc}")

    def _action_loop(self) -> None:
        while True:
            item = self._actions.get()
            if item is STOP:
                return
            try:
                if self.session.needs_rollover():
                    # A fresh session that inherits the queue: the work continues,
                    # only the recogniser and the counters start again.
                    carried = self.session.rollover()
                    self.stats.rollovers += 1
                    for goal in carried:
                        self.submit(goal)
                self.session.act(item)
                self.stats.actions_run += 1
            except Exception as exc:
                self.stats.action_errors += 1
                if self._on_error is not None:
                    self._on_error(f"action: {type(exc).__name__}: {exc}")
