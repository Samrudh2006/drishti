"""One worker per reader, and a deadline on every piece of work it is handed.

A UI Automation call can block for ever: a provider mid-crash, a modal dialog that
never answers, a console window another session owns. The reader has to keep the
brain answering while that happens, and it has to stop waiting on it.

Both halves are needed and they answer different failures. Off the loop keeps the
brain alive; the deadline keeps the task from waiting for ever. A thread does not
bound a call, and a deadline on the calling thread does not free it.

What this replaces: `UiaReader._read_with_deadline` starts a daemon thread per read
and leaves it behind when the read times out. One abandoned thread is the price of a
provider that hangs once. A provider that hangs every time pays that price on every
read, and the process accumulates a thread per read until it dies - a hang turned
into a slow death. So there is one thread here, reused for every read, and a timeout
puts the reader into a degraded window: while it lasts, work is not even submitted,
because a second submission would queue behind the wedged call and time out too. When
the window passes, the next read is tried once on a fresh thread.
"""

from __future__ import annotations

import queue
import threading
import time
from typing import Any, Callable

__all__ = ["DEGRADED_S", "Outcome", "Worker"]

# How long a reader stays degraded after a read timed out. Long enough that a wedged
# provider costs a person one slow task rather than every task; short enough that a
# provider that recovers is believed again without a restart.
DEGRADED_S = 60.0


class Outcome:
    """What came of one submission: the work's answer, or why there is none."""

    __slots__ = ("state", "value", "error")

    def __init__(self, state: str, value: Any = None, error: BaseException | None = None) -> None:
        self.state = state
        self.value = value
        self.error = error

    @property
    def ok(self) -> bool:
        return self.state == "done"

    def __repr__(self) -> str:  # pragma: no cover - read in a failure message
        return f"Outcome({self.state!r})"


class Worker:
    """A single thread that runs what it is handed, and a deadline on each hand-over.

    `submit` returns as soon as the work answers, the deadline passes, or the reader is
    inside a degraded window. It never raises for the deadline: "unread" is an answer
    the caller must act on, not an exception to be swallowed by a `try/except` that
    treats it as an empty window.
    """

    def __init__(self, *, name: str = "uia-read", degraded_s: float = DEGRADED_S, clock: Callable[[], float] = time.monotonic) -> None:
        self._name = name
        self._degraded_s = degraded_s
        self._clock = clock
        self._lock = threading.Lock()
        self._jobs: queue.Queue[tuple[Callable[[], Any] | None, dict[str, Any], threading.Event]] = queue.Queue()
        self._thread: threading.Thread | None = None
        # Threads this worker abandoned inside a call that never returned. They are
        # not joined while wedged, but they are still this worker's, so `stop` is
        # where they are told to end when their call finally does.
        self._abandoned: list[threading.Thread] = []
        self._degraded_until = 0.0
        self.timeouts = 0

    # -- what a caller asks -------------------------------------------------

    def degraded(self) -> bool:
        """True while a timeout is still recent enough that submitting is pointless."""
        with self._lock:
            return self._clock() < self._degraded_until

    def submit(self, work: Callable[[], Any], deadline_s: float) -> Outcome:
        """Run `work` on the worker and wait up to `deadline_s` for its answer."""
        with self._lock:
            if self._clock() < self._degraded_until:
                return Outcome("degraded")
            thread = self._thread
            if thread is None or not thread.is_alive():
                thread = threading.Thread(target=self._serve, name=self._name, daemon=True)
                self._thread = thread
                thread.start()

        box: dict[str, Any] = {}
        answered = threading.Event()
        # The desktop lock is taken here, on the caller's thread, and held only for as long
        # as this caller waits. A provider that never answers therefore cannot hold the
        # lock: the caller's deadline expires, the lock is released, and the degraded
        # window below is what keeps anything else out while the abandoned thread finishes.
        from .desktop_lock import held

        with held(deadline_s) as got:
            if not got:
                return Outcome("busy")
            self._jobs.put((work, box, answered))
            finished = answered.wait(max(0.0, deadline_s))
        if not finished:
            with self._lock:
                self.timeouts += 1
                self._degraded_until = self._clock() + self._degraded_s
                # The worker is still inside the wedged call. Forget it: a later read
                # starts a fresh thread rather than queueing behind work that may never
                # finish. This is the one abandoned thread per degraded window.
                if self._thread is thread:
                    self._thread = None
                    self._abandoned.append(thread)
            return Outcome("timeout")
        error = box.get("error")
        if isinstance(error, BaseException):
            return Outcome("error", error=error)
        return Outcome("done", value=box.get("value"))

    # -- the thread ---------------------------------------------------------

    def stop(self, timeout_s: float = 1.0) -> None:
        """Ask the worker to end, and wait for it.

        A worker with nothing to do is a thread waiting on its queue for ever, which is
        a leak to anyone counting threads - the suite's audit named it after every test
        that built one. A caller that is finished with the reader says so, and the
        thread ends instead of outliving the thing that made it. A thread wedged inside
        a call that never returns is not joinable and is left where it is, which is the
        same rule the deadline keeps.
        """
        with self._lock:
            thread, self._thread = self._thread, None
            threads = ([thread] if thread is not None else []) + self._abandoned
            self._abandoned = []
        for _ in threads:
            self._jobs.put((None, {}, threading.Event()))
        for each in threads:
            each.join(timeout_s)

    def _serve(self) -> None:
        while True:
            work, box, answered = self._jobs.get()
            if work is None:  # stop(): the queue's sentinel, not a job
                return
            try:
                box["value"] = work()
            except BaseException as exc:  # reported on the calling thread
                box["error"] = exc
            finally:
                answered.set()
