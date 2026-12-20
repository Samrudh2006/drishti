"""The frames the loop has just seen, kept for a moment and waited on.

Capture runs on its own thread and pushes frames into this ring; the brain, on the
event loop, asks it two kinds of question: what have you got (newest, latest, the
first frame that changed after a moment), and wait until something is true (a frame
arrives, or the screen shows the effect of an action).

Three details are the whole difficulty, and each is here on purpose:

* the ring is bounded and ordered: newest last, oldest dropped, so a reader can ask
  for "the last three" and mean it;
* a reader is registered *under the same lock that scans*, so a frame cannot arrive
  in the gap between "nothing matched" and "I am listening", which would otherwise be
  a hang that happens once a week;
* waking crosses threads: a push happens on the capture thread, the waiter lives on
  the event loop, so it is woken through `call_soon_threadsafe` on the loop it
  registered with. A closed loop is not an error.
"""

from __future__ import annotations

import asyncio
import threading
from collections import deque
from collections.abc import Callable

from drishti.engine.types import Frame

# A reader waiting for a frame: the loop it lives on, and the flag that wakes it.
_Waiter = tuple[asyncio.AbstractEventLoop, asyncio.Event]


class FrameRing:
    """The last few frames, with a way to wait for the next one."""

    def __init__(self, size: int = 8):
        self._frames: deque[Frame] = deque(maxlen=size)
        self._lock = threading.Lock()
        self._waiters: set[_Waiter] = set()
        self._seq = 0
        self.last_changed_t: float | None = None
        # How many frames have been marked changed. Unlike last_changed_t this never
        # ties with a clock reading taken just before it, which coarse Windows clocks
        # can do.
        self.changes = 0
        # The unbroken run of frames the CLIENT's own gate says are the same picture as
        # the one before: the session time of the first frame in the run and of the last
        # one. Both None when the run broke. A frame the model was shown inside this
        # window is a frame whose pixels are still the screen, which is the one fact that
        # can keep a line safe on a machine slower than the staleness bound.
        self.unchanged_since: float | None = None
        self.unchanged_until: float | None = None

    # -- what capture does ---------------------------------------------------

    def push(self, frame: Frame, *, seq: int | None = None) -> Frame:
        """Add a frame, numbering it, and wake everyone waiting."""
        with self._lock:
            self._seq = self._seq + 1 if seq is None else seq
            frame.seq = self._seq
            self._frames.append(frame)
            if frame.changed:
                self.last_changed_t = frame.t
                self.changes += 1
            waiting = self._drain()
        self._wake(waiting)
        return frame

    def unchanged_run(self, matched: bool, t: float, *, from_t: float | None = None) -> None:
        """Extend or break the run of frames the client says match their predecessor.

        `matched` is the client's own answer, never an inference: a frame that does not
        carry it breaks the run, because "nobody said" is not "the screen held still".

        `from_t` is the frame it matched - the one before it. It is the run's start when
        the run begins here, because the claim is about both pictures: the frame that
        just arrived says the frame before it is still the screen. Starting the run at
        the arriving frame instead left the first frame of every session outside the run,
        and a task whose model was shown that frame was refused for its age - measured on
        the real lane before this argument existed.
        """
        if not matched:
            self.unchanged_since = None
            self.unchanged_until = None
            return
        if self.unchanged_since is None:
            self.unchanged_since = t if from_t is None else float(from_t)
        self.unchanged_until = t

    def held_still_at(self, captured: float | None) -> float | None:
        """When the screen was last seen holding these pixels, or None.

        `captured` is the time of the frame in question. The answer is the last look
        that matched, and only when the frame is inside the current unbroken run: a
        frame taken before the run began was a picture of a screen that has since
        changed, and it gets None rather than a later time.
        """
        since, until = self.unchanged_since, self.unchanged_until
        if since is None or until is None or captured is None:
            return None
        return until if since <= float(captured) <= until else None

    def notify(self) -> None:
        """Wake readers after a kept frame changed in place.

        The pixels and the metadata arrive separately: a frame already in the ring can
        start matching a predicate without any new push, and this is how a reader is
        told to look again.
        """
        with self._lock:
            waiting = self._drain()
        self._wake(waiting)

    def _drain(self) -> set[_Waiter]:
        """Take every waiter, under the lock, so a burst wakes each reader once."""
        waiting, self._waiters = self._waiters, set()
        return waiting

    @staticmethod
    def _wake(waiting: set[_Waiter]) -> None:
        """Wake each reader on the loop it registered with."""
        for loop, ready in waiting:
            try:
                loop.call_soon_threadsafe(ready.set)
            except RuntimeError:
                if not loop.is_closed():
                    raise

    # -- what the loop asks --------------------------------------------------

    def latest(self, n: int = 1) -> list[Frame]:
        """The last `n` frames, newest last; fewer if the ring holds fewer."""
        with self._lock:
            return list(self._frames)[-n:] if n > 0 else []

    def newest(self) -> Frame | None:
        with self._lock:
            return self._frames[-1] if self._frames else None

    @property
    def seq(self) -> int:
        return self._seq

    def changed_after(self, t: float) -> Frame | None:
        """The first kept frame marked changed whose capture time is after `t`."""
        with self._lock:
            for held in self._frames:
                if held.changed and held.t > t:
                    return held
        return None

    async def wait_for(
        self, predicate: Callable[[Frame], bool], timeout: float, poll: float | None = None
    ) -> Frame | None:
        """Wait for a frame that matches `predicate`, or give up after `timeout`.

        Without `poll` this sleeps until a push or a notify wakes it. With `poll` it
        looks again every `poll` seconds, for predicates that can become true without
        any frame event at all.
        """
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            with self._lock:
                for held in self._frames:
                    if predicate(held):
                        return held
                left = deadline - loop.time()
                if left <= 0:
                    return None
                ready: asyncio.Event | None = None
                if poll is None:
                    # Registered under the scan lock, so a push cannot slip into the
                    # gap between finding nothing and starting to listen.
                    ready = asyncio.Event()
                    self._waiters.add((loop, ready))
            if poll is not None:
                await asyncio.sleep(min(poll, left))
                continue
            # Registered under the lock above, which only the poll-is-None path reaches.
            assert ready is not None
            try:
                async with asyncio.timeout_at(deadline):
                    await ready.wait()
            except TimeoutError:
                # A push may have won the lock just before the timeout fired; scan
                # once more against the same deadline rather than reporting nothing.
                continue
            finally:
                with self._lock:
                    self._waiters.discard((loop, ready))

    async def wait_first(self, timeout: float = 5.0) -> Frame | None:
        return await self.wait_for(lambda held: True, timeout)

    async def wait_change_after(self, t: float, timeout: float, client_t: float | None = None) -> Frame | None:
        """The first frame marked changed that shows the screen after an action.

        `t` is session time: for a client, when its acknowledgement arrived. With
        `client_t` - when the client posted the input on its own clock - a frame whose
        meta carries `captured` (when its pixels were taken, same clock) is judged by
        that instead. Such a frame can reach the brain before the acknowledgement
        does, and one captured before the input never counts, however late it arrives.
        """
        return await self.wait_for(lambda held: held.changed and shows_after(held, t, client_t), timeout)


def shows_after(frame: Frame, t: float, client_t: float | None) -> bool:
    """Whether `frame` shows the screen after the action at session time `t`.

    A client's own capture time wins when there is one, because it is the only clock
    that says when the pixels were taken rather than when they arrived.
    """
    captured = frame.meta.get("captured")
    if client_t is not None and isinstance(captured, (int, float)) and not isinstance(captured, bool):
        return captured > client_t
    return frame.t > t
