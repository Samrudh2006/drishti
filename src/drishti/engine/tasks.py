"""Our own task store: one active task, a queue behind it, and notes on each.

The vendored store is a SQLite table with a log beside it. Ours keeps the same contract -
one task is active at a time, a new task queues behind it unless it is told to take over,
a finished task leaves the slot empty rather than silently activating the next one - and
writes JSON, because the store is small, the file is inspectable, and a corrupt file can be
recovered rather than being a database.

The contract is what matters, so it is checked against the vendored store: the same
sequence of calls has to give the same answers.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import List

QUEUED = "queued"
ACTIVE = "active"
DONE = "done"

MAX_TASKS = 200


@dataclass
class Task:
    id: int
    title: str
    status: str

    def line(self) -> str:
        return f"[{self.status}] {self.title}"


@dataclass
class TaskStore:
    """The store: tasks, the active slot, and notes per task."""

    path: str = ":memory:"
    session: str = ""
    tasks: list[Task] = None  # type: ignore[assignment]
    notes_by_task: dict[int, list[str]] = None  # type: ignore[assignment]
    log: list[tuple[str, str, int | None]] = None  # type: ignore[assignment]
    _next_id: int = 1

    def __post_init__(self) -> None:
        if self.tasks is None:
            self.tasks = []
        if self.notes_by_task is None:
            self.notes_by_task = {}
        if self.log is None:
            self.log = []
        if self.path != ":memory:":
            self._load()

    # -- persistence -------------------------------------------------------

    def _load(self) -> None:
        try:
            data = json.loads(Path(self.path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        tasks = data.get("tasks") if isinstance(data, dict) else None
        if isinstance(tasks, list):
            self.tasks = [
                Task(int(item["id"]), str(item["title"]), str(item["status"]))
                for item in tasks
                if isinstance(item, dict) and "id" in item and "title" in item
            ]
            self._next_id = max((task.id for task in self.tasks), default=0) + 1
        notes = data.get("notes") if isinstance(data, dict) else None
        if isinstance(notes, dict):
            self.notes_by_task = {int(key): [str(line) for line in value] for key, value in notes.items()}

    def save(self) -> None:
        if self.path == ":memory:":
            return
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "session": self.session,
            "tasks": [asdict(task) for task in self.tasks],
            "notes": {str(key): value for key, value in self.notes_by_task.items()},
        }
        Path(self.path).write_text(json.dumps(payload, indent=1), encoding="utf-8")

    def close(self) -> None:
        self.save()

    # -- the tasks ---------------------------------------------------------

    def add(self, title: str, activate: bool = False) -> Task:
        """Add a task. It takes the slot when asked, or when the slot is free."""
        status = QUEUED
        if activate or self.active() is None:
            self._deactivate()
            status = ACTIVE
        task = Task(self._next_id, str(title), status)
        self._next_id += 1
        self.tasks.append(task)
        self._evict()
        self.log.append(("task_add", str(title), task.id))
        self.save()
        return task

    def _deactivate(self) -> None:
        for task in self.tasks:
            if task.status == ACTIVE:
                task.status = QUEUED

    def activate(self, task_id: int) -> Task | None:
        task = self.get(task_id)
        if task is None:
            return None
        self._deactivate()
        task.status = ACTIVE
        self.log.append(("task_activate", "", task.id))
        self.save()
        return task

    def done(self, task_id: int) -> Task | None:
        task = self.get(task_id)
        if task is None:
            return None
        task.status = DONE
        self.log.append(("task_done", "", task.id))
        self.save()
        return task

    def get(self, task_id: int) -> Task | None:
        for task in self.tasks:
            if task.id == task_id:
                return task
        return None

    def active(self) -> Task | None:
        for task in self.tasks:
            if task.status == ACTIVE:
                return task
        return None

    def all_tasks(self, status: str | None = None) -> List[Task]:
        if status is None:
            return list(self.tasks)
        return [task for task in self.tasks if task.status == status]

    # The vendored store calls this `list`; keep the name for the contract, and keep the
    # annotation-safe version above for our own code.
    def list(self, status: str | None = None) -> List[Task]:
        return self.all_tasks(status)

    def recent(self, limit: int) -> List[Task]:
        return self.tasks[-max(1, limit) :]

    # -- the notes ---------------------------------------------------------

    def note(self, text: str, task_id: int | None = None) -> None:
        current = self.active()
        target = task_id if task_id is not None else (current.id if current is not None else None)
        self.note_for(target, text)

    def note_for(self, task_id: int | None, text: str) -> None:
        if task_id is None:
            return
        self.notes_by_task.setdefault(int(task_id), []).append(str(text))
        self.log.append(("note", str(text), int(task_id)))
        self.save()

    def notes(self, task_id: int | None = None, limit: int = 10) -> List[str]:
        """Notes for one task, or for every task when no id is given."""
        if task_id is None:
            out: List[str] = []
            for key in sorted(self.notes_by_task):
                out.extend(self.notes_by_task[key])
            return out[-max(1, limit) :]
        return self.notes_by_task.get(int(task_id), [])[-max(1, limit) :]

    def note_targets_since(self, note_id: int) -> List[tuple[int, int | None]]:
        notes: List[tuple[int, int | None]] = [
            (index, target) for index, (kind, _text, target) in enumerate(self.log) if kind == "note"
        ]
        return [(index, target) for index, target in notes if index > note_id]

    # -- what the prompt shows --------------------------------------------

    def summary(self) -> str:
        """One line per task, the active one first, which is what the model is shown."""
        if not self.tasks:
            return "no tasks"
        ordered = sorted(self.tasks, key=lambda task: (task.status != ACTIVE, task.id))
        return "\n".join(task.line() for task in ordered[-6:])

    def _evict(self) -> None:
        if len(self.tasks) <= MAX_TASKS:
            return
        keep = [task for task in self.tasks if task.status == ACTIVE]
        rest = [task for task in self.tasks if task.status != ACTIVE]
        self.tasks = rest[len(rest) - (MAX_TASKS - len(keep)) :] + keep


def store_for(path: str | Path = ":memory:", *, session: str = "") -> TaskStore:
    """A store on a file, or in memory when the path is ':memory:'."""
    return TaskStore(path=str(path), session=session)
