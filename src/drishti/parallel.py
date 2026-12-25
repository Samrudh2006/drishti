"""Several asks at once: the ones that never touch the screen run together.

He asked for this on Dec 16 and picked it himself from the two options the
assistant offered: "indulo 1 select chesa nenu" - direct-tool tasks in parallel,
screen tasks queued. Until now the queue has been strictly one at a time, so
three file asks said in one breath cost the sum of the three, and the second one
waited for a document it has nothing to do with.

Two rules decide where an ask runs, and both are the engine's own rules rather
than a second opinion kept here:

* An ask whose own verb acts on the screen, or that names a window, is a screen
  task. It takes the one slot and runs in order: two of those at once would
  fight over the same keyboard, the same pointer and the same foreground window.
* An ask the direct lanes answer - a file to build, a file to change - posts no
  command at all, so two of them cannot collide. Those run side by side.

The lane owns the store rows for the asks it runs, so each one starts and ends
where the person can see it. It never touches the session's active task, its
`current` id or its plan job: those belong to the screen, and the whole point of
this module is that the screen work is not delayed by a document being written.

An ask that turns out to need the screen after all - a file that cannot be built
from the words, an edit whose path does not exist - is put back in the queue
rather than driven here. Running it here would put a second task on a screen the
active task is using, which is the failure this module exists to prevent.
"""

from __future__ import annotations

import asyncio
import re
import sys
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

# What a run's ending means for the row. The engine's own words for a run that
# finished: `done` acted, `asked` put a question to the person, `planned` delivered a
# plan and was never allowed to act. Every other status is a failure, and the session
# says it in plain words from the same list.
FINISHED = ("done", "asked", "planned")


def said(result: Any) -> tuple[bool, str]:
    """What one ask said, as (finished, summary), whichever shape answered.

    The lane's `run_one` answers two ways: with a dict when the lane itself gave up
    (a timeout, an exception), and with the engine's Result when a direct ask actually
    ran. Reading `.get` off a Result raised AttributeError inside the task, and nothing
    retrieved it: the row of a run that had finished stayed `running` for ever, and no
    line anywhere said so.
    """
    if isinstance(result, Mapping):
        return bool(result.get("ok")), str(result.get("summary", ""))
    status = str(getattr(result, "status", ""))
    ok = status in FINISHED
    summary = str(getattr(result, "summary", "") or "")
    if not ok and not summary:
        summary = str(getattr(result, "error", "") or "") or status
    return ok, summary


# Three at once: a fourth file being written at the same time buys nothing a person
# can feel, and each one holds a model call and a file handle while it runs.
MAX_PARALLEL = 3

# What the lane waits for one ask before it ends it as stopped. A file build asks a
# model for a whole document; two minutes is generous for that and still bounded, so
# a provider that never answers cannot hold a row open for the rest of the session.
TASK_TIMEOUT_S = 120.0

# What a shutdown waits for the asks it cancelled before it closes the store they
# write to. Upstream's close waits two seconds for the pumps it cancelled and then
# abandons an overrunning one; the same bound applies here, because an ask that
# ignores its cancel must not be able to hold the session open for ever.
CLOSE_WAIT_S = 2.0

# Verbs whose whole meaning is a place on the screen. `deliver._SCREEN_VERBS` covers the
# typing family; this one also covers the pointer and the app, because the router has a
# known misroute - "click the save button in google sheets" comes back as an artifact,
# since "sheets" is read as a file noun before the screen is consulted - and the lane
# must not turn that into a file built beside a click nobody made.
_SCREEN_FIRST = re.compile(
    r"^\s*(?:please\s+)?(?:click|double|triple|right|tap|press|drag|hover|scroll|select|focus|"
    r"open|close|launch|play|pause|resume|next|skip|send|save|submit|delete|remove|move|"
    r"resize|minimize|minimise|maximize|maximise|switch|wait)\b",
    re.IGNORECASE,
)


def is_direct(text: str) -> bool:
    """Whether this ask is answered off the screen, so it may run beside another.

    The answer has to be yes for both halves: the engine's own screen tests must not
    claim the ask, and one of the direct lanes must claim it. A word that merely
    sounds like a file ("a report on the crash") is not enough - `deliver.route` and
    `codetool` are what decide, and they are what the engine will actually run.
    """
    if not isinstance(text, str) or not text.strip():
        return False
    from .deliver import capability, route
    from .engine.session import asks_for_the_screen, names_a_window

    if asks_for_the_screen(text) or names_a_window(text):
        return False
    if _SCREEN_FIRST.match(text):
        return False
    try:
        if route(text) == "artifact" and capability(text) is not None:
            return True
    except Exception:
        pass
    try:
        from . import codetool

        if codetool.parse(text) is not None or codetool.parse_goal(text) is not None:
            return True
        if codetool.parse_create(text) is not None:
            return True
    except Exception:
        pass
    return False


def partition(goals: Sequence[str]) -> tuple[list[str], list[str]]:
    """The asks that may run together, and the ones that take the screen in turn."""
    direct: list[str] = []
    serial: list[str] = []
    for goal in goals:
        (direct if is_direct(goal) else serial).append(goal)
    return direct, serial


@dataclass(frozen=True)
class Ran:
    """One ask the lane carried, and what came of it."""

    goal: str
    task: Any
    ok: bool
    summary: str
    # The ask needed the screen after all: its row is back in the queue and the
    # session will run it in order with the screen work.
    declined: bool = False


class ParallelLane:
    """Runs the direct-tool asks of one utterance at the same time.

    `run_one(goal, task)` is the session's own direct run: it returns the result
    mapping the engine already returns, or None when the ask needs the screen.
    `on_change` is called after every row changes, so the person sees the queue move.
    """

    def __init__(
        self,
        store: Any,
        *,
        run_one: Callable[[str, Any], Awaitable[Any]],
        max_parallel: int = MAX_PARALLEL,
        owner: str = "",
        on_change: Callable[[], None] | None = None,
        timeout: float = TASK_TIMEOUT_S,
    ) -> None:
        self.store = store
        self._run_one = run_one
        self.max_parallel = max(1, int(max_parallel))
        self.owner = owner
        self._on_change = on_change
        self.timeout = float(timeout)
        self._jobs: list[asyncio.Task[Any]] = []

    # -- what is happening ---------------------------------------------------

    @property
    def busy(self) -> int:
        """How many asks the lane is carrying right now."""
        return sum(1 for job in self._jobs if not job.done())

    def running(self) -> list[str]:
        return [task.title for task in self.store.list("running")]

    def start(self, goals: Sequence[str]) -> list[Any]:
        """Begin the direct asks now and hand back their rows, without waiting.

        The rows are made here, before anything is scheduled, so the caller can answer
        the person with a task to show: a `start()` that returned before its own rows
        existed would have nothing to describe.
        """
        wanted = [goal for goal in goals if is_direct(goal)]
        if not wanted:
            return []
        gate = asyncio.Semaphore(self.max_parallel)
        rows: list[Any] = []
        for goal in wanted:
            task = self.store.add(goal, owner=self.owner)
            self.store.running(task.id)
            rows.append(self.store.get(task.id) or task)
            self._jobs.append(asyncio.ensure_future(self._one(goal, rows[-1], gate)))
        self._jobs = [job for job in self._jobs if not job.done()]
        self._changed()
        return rows

    async def run(self, goals: Sequence[str]) -> list[Ran]:
        """Run the direct asks and return what each one did, in the order asked."""
        rows = self.start(goals)
        if not rows:
            return []
        jobs = self._jobs[-len(rows) :]
        results = await asyncio.gather(*jobs)
        return list(results)

    async def wait(self, timeout: float | None = None) -> None:
        """Wait for the asks in flight. A shutdown uses this before closing the store."""
        jobs = [job for job in self._jobs if not job.done()]
        if not jobs:
            return
        await asyncio.wait(jobs, timeout=timeout)

    def cancel(self) -> None:
        for job in list(self._jobs):
            if not job.done():
                job.cancel()
        self._jobs = [job for job in self._jobs if not job.done()]

    async def cancel_and_wait(self, timeout: float = CLOSE_WAIT_S) -> None:
        """Cancel the asks in flight and wait, bounded, until they have let go.

        A cancel that returns without waiting is not a shutdown. Each ask writes to the
        store - it stops its own row and notes why - so a job cancelled here and not
        awaited can reach that write after the store is closed, and the row it was
        telling the truth about is gone. Waiting without a bound has the opposite
        fault: one ask that ignores its cancel holds the whole session open, which is
        the state where the client sees a socket that never closes and nothing says
        why. So the wait is bounded and an overrunning ask is abandoned.
        """
        jobs = [job for job in self._jobs if not job.done()]
        for job in jobs:
            job.cancel()
        if jobs:
            _, overrunning = await asyncio.wait(jobs, timeout=timeout)
            for _ in overrunning:
                print(
                    f"[drishti] an ask did not stop within {timeout:.1f}s of the session closing, so it is left behind",
                    file=sys.stderr,
                    flush=True,
                )
        self._jobs = [job for job in self._jobs if not job.done()]

    # -- one ask -------------------------------------------------------------

    async def _one(self, goal: str, task: Any, gate: asyncio.Semaphore) -> Ran:
        async with gate:
            try:
                result = await asyncio.wait_for(self._run_one(goal, task), self.timeout)
            except asyncio.CancelledError:
                # The session is closing or the person stopped it: the row says so
                # rather than disappearing, and the exception is not swallowed.
                self.store.stop(task.id)
                self.store.note_for(task.id, "stopped before it finished")
                self._changed()
                raise
            except TimeoutError:
                result = {
                    "ok": False,
                    "summary": f"took longer than {self.timeout:.0f} seconds, so it was stopped",
                }
            except Exception as exc:  # one failed ask must not take the others with it
                result = {"ok": False, "summary": f"{type(exc).__name__}: {exc}"}
            if result is None:
                # Not a direct ask after all. Back in the queue, in the order it was
                # said, so the screen task that is already running is not disturbed.
                self.store.requeue(task.id)
                self.store.note_for(task.id, "needs the screen, so it is queued with the screen work")
                self._changed()
                return Ran(goal=goal, task=task, ok=False, summary="needs the screen", declined=True)
            ok, summary = said(result)
            self.store.note_for(task.id, ("ok: " if ok else "failed: ") + (summary or ("done" if ok else "failed")))
            if ok:
                self.store.done(task.id)
            else:
                self.store.stop(task.id)
            self._changed()
            return Ran(goal=goal, task=self.store.get(task.id) or task, ok=ok, summary=summary)

    def _changed(self) -> None:
        if self._on_change is None:
            return
        try:
            self._on_change()
        except Exception:
            # A display that will not take the news is not a reason to fail the work.
            pass
