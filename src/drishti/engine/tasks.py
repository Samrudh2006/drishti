"""Our own task store: one active task, a queue behind it, and notes on each.

The vendored store was a SQLite table with a log beside it. Ours keeps its contract
exactly - one task is active at a time, a new task queues behind it unless it is told to
take over, a finished task leaves the slot empty rather than silently activating the next
one, a task you are handed is a copy and not a live view, notes carry ids that keep
counting across a restart, and the summary the model is shown reads `#2 [active] title`
with the finished tasks left out - and writes JSON, because the store is small, the file
is inspectable, and a corrupt file can be recovered rather than being a database.

The contract is the part that matters, so tests/test_task_store_characterization.py pins
it call by call: the same calls have to give the same answers the vendored store gave.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import List

QUEUED = "queued"
ACTIVE = "active"
DONE = "done"
# A task whose own evidence does not support "done": the screen did not change, or the
# change could not be read. Not a failure - a truthful third state.
UNVERIFIED = "unverified"
# A task the person cancelled. Not done: nothing about it finished, and recording it as
# done puts a completion in the store and in the history that nothing supports. Not
# unfinished either: the summary the model reads leaves it out, so a cancelled task
# cannot come back as work still to do.
STOPPED = "stopped"

STATUSES = (ACTIVE, QUEUED, DONE, STOPPED)


@dataclass
class Task:
    id: int
    title: str
    status: str

    def line(self) -> str:
        """The one line the model is shown for this task."""
        return f"#{self.id} [{self.status}] {self.title}"


@dataclass
class Note:
    id: int
    task_id: int | None
    text: str


class TaskStore:
    """The store: tasks, the active slot, notes with their ids, and a history."""

    def __init__(self, path: str | Path = ":memory:", session: str = "") -> None:
        self.path = str(path)
        self.session = session
        self.tasks: List[Task] = []
        self.note_rows: List[Note] = []
        self.history: List[tuple[str, str, int | None]] = []
        self._next_id = 1
        self._next_note_id = 1
        self._closed = False
        # Why the file on disk could not be used, in words a caller can show. Empty
        # when the store loaded or when there was no file yet.
        self.load_error = ""
        if self.path != ":memory:":
            # Private like the brain's control socket, which shares this folder.
            Path(self.path).parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            self._load()

    # -- open, closed, saved ------------------------------------------------

    def _open(self) -> None:
        if self._closed:
            raise RuntimeError("the task store is closed")

    def close(self) -> None:
        """Save and stop taking calls. Closing twice is fine."""
        if self._closed:
            return
        self.save()
        self._closed = True

    def save(self) -> None:
        if self.path == ":memory:":
            return
        Path(self.path).parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        payload = {
            "session": self.session,
            "tasks": [
                {"id": task.id, "title": task.title, "status": task.status} for task in self.tasks
            ],
            "notes": [
                {"id": note.id, "task_id": note.task_id, "text": note.text} for note in self.note_rows
            ],
            "next_note_id": self._next_note_id,
            "history": [
                {"kind": kind, "text": text, "task_id": task_id} for kind, text, task_id in self.history
            ],
        }
        # Beside the file and swapped in, because writing over the file itself
        # truncates it first: an interrupted write (a crash, a full disk) left a
        # half-written file, and `_load` reads a half-written file as nothing, so the
        # next save wrote that empty store over the person's tasks, notes and history.
        # `os.replace` is atomic on Windows and on POSIX, so a reader sees either the
        # old file or the new one.
        target = Path(self.path)
        tmp = target.with_name(target.name + ".tmp")
        tmp.write_text(json.dumps(payload, indent=1), encoding="utf-8")
        os.replace(tmp, target)

    def _load(self) -> None:
        try:
            raw = Path(self.path).read_text(encoding="utf-8")
        except FileNotFoundError:
            return
        except OSError as exc:
            self.load_error = f"the task file could not be read ({exc.strerror or exc})"
            return
        try:
            data = json.loads(raw)
        except ValueError:
            self.load_error = self._keep_unreadable(raw)
            return
        if not isinstance(data, dict):
            self.load_error = self._keep_unreadable(raw)
            return
        try:
            self._restore(data)
        except (KeyError, TypeError, ValueError) as exc:
            # One malformed row is not a reason to refuse to start: the file is kept
            # aside and the store comes up empty, rather than the app dying at launch
            # with a traceback the person cannot act on.
            self.load_error = self._keep_unreadable(raw, f"{type(exc).__name__}: {exc}")

    def _keep_unreadable(self, raw: str, why: str = "not valid JSON") -> str:
        """Move a file that cannot be used aside, so the next save cannot destroy it.

        Reading a corrupt file as an empty store and then writing that empty store
        over it is what made one bad byte cost a person every task they had. The
        bytes stay beside the file, under a name that says what they are.
        """
        target = Path(self.path)
        kept = target.with_name(target.name + ".corrupt")
        n = 1
        while kept.exists():
            n += 1
            kept = target.with_name(f"{target.name}.corrupt.{n}")
        try:
            target.replace(kept)
        except OSError as exc:
            return f"the task file could not be used ({why}) and could not be moved aside ({exc.strerror or exc})"
        return f"the task file could not be used ({why}); it was kept as {kept.name} and this store starts empty"

    def _restore(self, data: dict[str, object]) -> None:
        tasks = data.get("tasks")
        if isinstance(tasks, list):
            self.tasks = [
                Task(int(item["id"]), str(item["title"]), str(item["status"]))
                for item in tasks
                if isinstance(item, dict) and "id" in item and "title" in item and "status" in item
            ]
            self._next_id = max((task.id for task in self.tasks), default=0) + 1
        self.note_rows = self._load_notes(data.get("notes"))
        self._next_note_id = max((note.id for note in self.note_rows), default=0) + 1
        stored_next = data.get("next_note_id")
        if isinstance(stored_next, int) and stored_next > self._next_note_id:
            self._next_note_id = stored_next
        history = data.get("history")
        if isinstance(history, list):
            self.history = [
                (str(item.get("kind", "")), str(item.get("text", "")), item.get("task_id"))
                for item in history
                if isinstance(item, dict)
            ]

    @staticmethod
    def _load_notes(raw: object) -> List[Note]:
        """Notes as rows. A file written before note ids existed kept them per task."""
        if isinstance(raw, list):
            rows: List[Note] = []
            for index, item in enumerate(raw):
                if not isinstance(item, dict) or "text" not in item:
                    continue
                note_id = item.get("id")
                task_id = item.get("task_id")
                rows.append(
                    Note(
                        int(note_id) if isinstance(note_id, int) else index + 1,
                        int(task_id) if isinstance(task_id, int) else None,
                        str(item["text"]),
                    )
                )
            return sorted(rows, key=lambda note: note.id)
        if isinstance(raw, dict):
            rows = []
            for key in sorted(raw, key=str):
                texts = raw[key]
                if not isinstance(texts, list):
                    continue
                for text in texts:
                    rows.append(Note(len(rows) + 1, int(key), str(text)))
            return rows
        return []

    # -- the tasks ---------------------------------------------------------

    def add(self, title: str, activate: bool = False) -> Task:
        """Add a task. It takes the slot when asked, or when the slot is free."""
        self._open()
        status = QUEUED
        if activate or self.active() is None:
            self._deactivate()
            status = ACTIVE
        task = Task(self._next_id, title, status)
        self._next_id += 1
        self.tasks.append(task)
        self._log("task_add", title, task.id)
        self.save()
        return self._copy(task)

    def _deactivate(self) -> None:
        for task in self.tasks:
            if task.status == ACTIVE:
                task.status = QUEUED

    def activate(self, task_id: int) -> Task | None:
        self._open()
        task = self._find(task_id)
        if task is None:
            return None
        self._deactivate()
        task.status = ACTIVE
        self._log("task_activate", "", task.id)
        self.save()
        return self._copy(task)

    def done(self, task_id: int) -> Task | None:
        self._open()
        task = self._find(task_id)
        if task is None:
            return None
        task.status = DONE
        self._log("task_done", "", task.id)
        self.save()
        return self._copy(task)

    def stop(self, task_id: int) -> Task | None:
        """End a task the person cancelled, as stopped rather than done.

        The session used to call `done` here, so a cancelled task landed in the store
        and the history as a completion, while the client was told "stopped" - two
        records of the same task disagreeing about whether anything finished.
        """
        self._open()
        task = self._find(task_id)
        if task is None:
            return None
        task.status = STOPPED
        self._log("task_stopped", "", task.id)
        self.save()
        return self._copy(task)

    def unverified(self, task_id: int) -> Task | None:
        """End a task whose evidence does not support "done", and say so as its status.

        A task is done when its own check saw the screen change. When the check saw no
        change, or could not run at all, the honest end is this one: the line was
        carried out and nothing proves the effect. Dressing it as done is how a product
        reports success for work it cannot vouch for.
        """
        self._open()
        task = self._find(task_id)
        if task is None:
            return None
        task.status = UNVERIFIED
        self._log("task_unverified", "", task.id)
        self.save()
        return self._copy(task)

    def get(self, task_id: int) -> Task | None:
        self._open()
        task = self._find(task_id)
        return self._copy(task) if task is not None else None

    def active(self) -> Task | None:
        self._open()
        for task in self.tasks:
            if task.status == ACTIVE:
                return self._copy(task)
        return None

    def all_tasks(self, status: str | None = None) -> List[Task]:
        self._open()
        return [self._copy(task) for task in self.tasks if status is None or task.status == status]

    # The vendored store calls this `list`; keep the name for the contract, and keep the
    # annotation-safe version above for our own code.
    def list(self, status: str | None = None) -> List[Task]:
        return self.all_tasks(status)

    def recent(self, limit: int) -> List[Task]:
        """The last `limit` tasks, oldest first. Zero is none, a negative count is all."""
        self._open()
        if limit == 0:
            return []
        chosen = self.tasks if limit < 0 else self.tasks[-limit:]
        return [self._copy(task) for task in chosen]

    def _find(self, task_id: int) -> Task | None:
        for task in self.tasks:
            if task.id == task_id:
                return task
        return None

    @staticmethod
    def _copy(task: Task) -> Task:
        """A task is a copy of the row, not a live view of it."""
        return Task(task.id, task.title, task.status)

    # -- the notes ---------------------------------------------------------

    def note(self, text: str, task_id: int | None = None) -> None:
        self._open()
        target = task_id
        if target is None:
            current = self.active()
            target = current.id if current is not None else None
        self.note_for(target, text)

    def note_for(self, task_id: int | None, text: str) -> None:
        """Save a note to a task, or with no task when there is not one to save it to."""
        self._open()
        self.note_rows.append(Note(self._next_note_id, task_id, text))
        self._next_note_id += 1
        self.save()

    def notes(self, task_id: int | None = None, limit: int = 10) -> List[str]:
        """Notes for one task, or for every task when no id is given, oldest first.

        The limit keeps the newest ones, which is what a caller catching up wants.
        """
        self._open()
        chosen = [note for note in self.note_rows if task_id is None or note.task_id == task_id]
        if limit == 0:
            return []
        if limit > 0:
            chosen = chosen[-limit:]
        return [note.text for note in chosen]

    def note_targets_since(self, note_id: int) -> List[tuple[int, int | None]]:
        """Note ids past `note_id`, with the task each was written to."""
        self._open()
        return [(note.id, note.task_id) for note in self.note_rows if note.id > note_id]

    # -- what happened -----------------------------------------------------

    def log(self, kind: str, text: str, task_id: int | None = None) -> None:
        """One line of history, with the session that saw it."""
        self._open()
        self._log(kind, text, task_id)
        self.save()

    def _log(self, kind: str, text: str, task_id: int | None) -> None:
        self.history.append((kind, text, task_id))

    # -- what the prompt shows --------------------------------------------

    def summary(self) -> str:
        """One line per unfinished task, which is what the model is shown."""
        self._open()
        rows = [task.line() for task in self.tasks if task.status not in (DONE, STOPPED)]
        return "\n".join(rows) if rows else "none"


def store_for(path: str | Path = ":memory:", *, session: str = "") -> TaskStore:
    """A store on a file, or in memory when the path is ':memory:'."""
    return TaskStore(path=path, session=session)
