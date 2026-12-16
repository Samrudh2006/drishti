"""Several instructions given at once, run in order, on the engine's own task store.

The engine (freefall) already has a task store with one active task and a queue
behind it. What it does not have is a way to take one utterance containing three
asks and turn it into three tasks that run in turn. That is this module: split,
enqueue, run the active one, advance, repeat - and leave a record in the store
of what happened to each.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, cast

from .tasks import MAX_TASKS, split_tasks


@dataclass
class Step:
    """One turn of the queue."""

    task: Any  # vendored.tasks.Task
    index: int
    total: int


class Scheduler:
    """Wraps a task store: submit(utterance) -> finish(task, ok) -> next."""

    def __init__(
        self,
        store: Any,
        *,
        split: Callable[[str], list[str]] = split_tasks,
        max_tasks: int = MAX_TASKS,
    ) -> None:
        self.store = store
        self._split = split
        self.max_tasks = max_tasks
        self._submitted = 0

    # ------------------------------------------------------------------ input
    def submit(self, utterance: str) -> list[Any]:
        """Turn one utterance into queued tasks. The first becomes active."""
        goals = self._split(utterance)
        if not goals:
            return []
        if len(goals) > self.max_tasks:
            goals = goals[: self.max_tasks]
        tasks = [self.store.add(goal) for goal in goals]
        self._submitted += len(tasks)
        return tasks

    # ------------------------------------------------------------------ state
    def current(self) -> Any:
        return self.store.active()

    def queued(self) -> list[Any]:
        return cast("list[Any]", self.store.list("queued"))

    def total(self) -> int:
        return len(self.store.list())

    def progress(self) -> str:
        active = self.store.active()
        queued = self.store.list("queued")
        if active is None and not queued:
            return "all done"
        if active is None:
            return f"{len(queued)} queued"
        done = len(self.store.list("done"))
        return f"{done + 1} of {done + 1 + len(queued)}: {active.title}"

    # ----------------------------------------------------------------- output
    def finish(self, task: Any, ok: bool, summary: str = "") -> Any:
        """Record the outcome, close the task, and hand back the next one."""
        note = summary or ("done" if ok else "failed")
        try:
            self.store.note_for(task.id, ("ok: " if ok else "failed: ") + note)
        except Exception:
            pass
        self.store.done(task.id)
        return self.advance()

    def advance(self) -> Any:
        queued = self.store.list("queued")
        if not queued:
            return None
        return self.store.activate(queued[0].id)

    # ------------------------------------------------------------------- run
    def run(
        self,
        utterance: str,
        run_one: Callable[[str], dict[str, Any]],
        *,
        on_start: Callable[[Step], None] | None = None,
        on_done: Callable[[Step, dict[str, Any]], None] | None = None,
    ) -> list[dict[str, Any]]:
        """Split, then run every task in order. A failure does not drop the rest."""
        self.submit(utterance)
        results: list[dict[str, Any]] = []
        while True:
            task = self.current()
            if task is None:
                break
            step = Step(task=task, index=len(results) + 1, total=len(results) + 1 + len(self.queued()))
            if on_start is not None:
                on_start(step)
            try:
                result = run_one(task.title) or {}
            except Exception as exc:
                result = {"ok": False, "summary": f"{type(exc).__name__}: {exc}", "steps": 0, "reason": str(exc)}
            results.append({**result, "task": task.title})
            if on_done is not None:
                on_done(step, result)
            self.finish(task, bool(result.get("ok")), str(result.get("summary", "")))
        return results

    def summary(self) -> str:
        return str(self.store.summary())
