"""Deadlines without a thread per arm.

The client's watchdog is a deadline: if a command is still in flight past the
session's end, the process exits rather than hanging with no console to show it.
It used to be a `threading.Timer`, which starts a thread for every arm - and the
client arms one per session while the suite arms one per test, so threads were
being created inside threads that were themselves starting. On Windows,
CPython 3.11.9 aborted inside that shape: a new thread garbage-collecting in
`_set_tstate_lock` during its own bootstrap, `Windows fatal exception: code
0x80000003`, and the suite ended with an exit code instead of a summary.

The abort is CPython's. The thread-per-arm shape is ours, and this is the shape
without it: one daemon thread for the whole process, a heap of deadlines, and a
handle per arm that answers the same questions a `threading.Timer` does -
`cancel()`, `is_alive()`, `join()`, `finished`, and the `function` it will call.
A cancelled handle leaves no thread behind, because it never had one.
"""

from __future__ import annotations

import heapq
import itertools
import threading
import time
from collections.abc import Callable


class Deadline:
    """One armed deadline: when it is due, what it runs, and whether it is still armed."""

    def __init__(self, when: float, function: Callable[[], None], seq: int) -> None:
        self.when = when
        self.function = function
        self.seq = seq
        # Set when the deadline has fired or been cancelled, the same question a
        # Timer's own `finished` event answers.
        self.finished = threading.Event()
        self._armed = True

    def cancel(self) -> None:
        """Take this deadline off the clock. Idempotent, as `Timer.cancel` is."""
        with _SCHEDULER.lock:
            self._armed = False
        _SCHEDULER.wake.set()
        self.finished.set()

    def is_alive(self) -> bool:
        """Whether this deadline is still waiting to fire."""
        return not self.finished.is_set()

    def join(self, timeout: float | None = None) -> None:
        """Wait until it has fired or been cancelled."""
        self.finished.wait(timeout)


class _Scheduler:
    """The one thread that waits for every deadline in this process."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self._heap: list[tuple[float, int, Deadline]] = []
        self._seq = itertools.count()
        self._thread: threading.Thread | None = None

    def arm(self, delay: float, function: Callable[[], None]) -> Deadline:
        handle = Deadline(time.monotonic() + max(delay, 0.0), function, next(self._seq))
        with self.lock:
            heapq.heappush(self._heap, (handle.when, handle.seq, handle))
            if self._thread is None:
                self._thread = threading.Thread(
                    target=self._run, name="drishti-deadline", daemon=True
                )
                self._thread.start()
        self.wake.set()
        return handle

    def _next(self) -> Deadline | None:
        """The next armed deadline, dropping any that were cancelled."""
        with self.lock:
            while self._heap:
                when, _seq, handle = self._heap[0]
                if not handle._armed:
                    heapq.heappop(self._heap)
                    continue
                if when <= time.monotonic():
                    heapq.heappop(self._heap)
                    return handle
                return None
            return None

    def _wait(self) -> None:
        with self.lock:
            due = self._heap[0][0] - time.monotonic() if self._heap else None
        if due is None:
            self.wake.wait()
        elif due > 0:
            self.wake.wait(due)
        self.wake.clear()

    def _run(self) -> None:
        while True:
            handle = self._next()
            if handle is None:
                self._wait()
                continue
            try:
                handle.function()
            finally:
                handle.finished.set()


_SCHEDULER = _Scheduler()


def arm(delay: float, function: Callable[[], None]) -> Deadline:
    """Arm `function` to run after `delay` seconds, on the process's one deadline thread."""
    return _SCHEDULER.arm(delay, function)
