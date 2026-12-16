"""What the task store does today, pinned call by call.

The store is the engine's list of tasks: one active, a queue behind it, notes on
each, and a history of what happened. These tests record what a caller can feel
from it today, so that the replacement can be dropped in behind the same tests
and every difference shows up as a failure instead of as a quiet change.

Two groups:

* the contract, which the replacement has to keep: statuses, order, the shape of
  a task, notes and their ids, the summary line the model is shown, persistence,
  and what a closed store does.
* the vendored store's own storage, which goes with it when it is deleted: the
  SQLite file, its schema, and the exact error strings sqlite raises. Those are
  marked `requires_sqlite` and skip once the vendored store is gone.

`MODULE` is the one line the swap changes. No other line in this file names a
module.
"""

from __future__ import annotations

import importlib
import os
import sqlite3
import tempfile

import pytest

MODULE = "drishti.engine.tasks"

# The vendored store, while it is still in the tree. Its storage is pinned against
# this name rather than against `MODULE`, so those tests keep checking the vendored
# store until it is deleted and only then skip.
VENDORED = "vendored.tasks"

TaskStore = importlib.import_module(MODULE).TaskStore


def _vendored_store_class() -> object:
    try:
        return importlib.import_module(VENDORED).TaskStore
    except (ImportError, AttributeError):
        return None


VendoredTaskStore = _vendored_store_class()

requires_sqlite = pytest.mark.skipif(
    VendoredTaskStore is None or not hasattr(VendoredTaskStore(":memory:"), "db"),  # type: ignore[operator]
    reason="the vendored store keeps SQLite; it is gone once it is deleted",
)

# A closed store refuses with the database's own error today; the replacement
# refuses with its own, and both are pinned here.
REFUSES_AFTER_CLOSE = (sqlite3.ProgrammingError, RuntimeError)


def store(path: str = ":memory:", session: str = "") -> object:
    return TaskStore(path=path, session=session)


def vendored_store(path: str = ":memory:", session: str = "") -> object:
    return VendoredTaskStore(path=path, session=session)  # type: ignore[operator]


def shape(task: object) -> tuple[int, str, str]:
    return (task.id, task.title, task.status)  # type: ignore[attr-defined]


def history_rows(database: object) -> list[tuple[str, str, int | None, str]]:
    rows = database.db.execute("SELECT kind, text, task_id, session FROM history ORDER BY id").fetchall()  # type: ignore[attr-defined]
    return [(row[0], row[1], row[2], row[3]) for row in rows]


# -- the active slot and the queue ------------------------------------------


def test_the_first_task_takes_the_active_slot() -> None:
    tasks = store()
    first = tasks.add("book a flight")
    assert shape(first) == (1, "book a flight", "active")
    assert shape(tasks.active()) == (1, "book a flight", "active")


def test_a_second_task_queues_behind_it() -> None:
    tasks = store()
    tasks.add("first")
    second = tasks.add("second")
    assert shape(second) == (2, "second", "queued")
    assert shape(tasks.active()) == (1, "first", "active")


def test_add_with_activate_takes_the_slot() -> None:
    tasks = store()
    tasks.add("first")
    second = tasks.add("second", activate=True)
    assert shape(second) == (2, "second", "active")
    assert [shape(task) for task in tasks.list()] == [(1, "first", "queued"), (2, "second", "active")]
    assert shape(tasks.active()) == (2, "second", "active")


def test_activating_a_task_queues_the_other() -> None:
    tasks = store()
    tasks.add("first")
    tasks.add("second")
    assert shape(tasks.activate(2)) == (2, "second", "active")
    assert [shape(task) for task in tasks.list()] == [(1, "first", "queued"), (2, "second", "active")]
    assert tasks.list("queued")[0].title == "first"


def test_done_empties_the_slot_and_the_next_add_fills_it() -> None:
    tasks = store()
    first = tasks.add("first")
    assert shape(tasks.done(first.id)) == (1, "first", "done")
    assert tasks.active() is None
    second = tasks.add("second")
    assert shape(second) == (2, "second", "active")
    assert tasks.active().title == "second"


def test_unknown_ids_give_nothing() -> None:
    tasks = store()
    tasks.add("only")
    assert tasks.get(99) is None
    assert tasks.activate(99) is None
    assert tasks.done(99) is None


def test_a_task_you_already_hold_keeps_the_status_it_was_created_with() -> None:
    # Pinned as it is: a task is a copy of the row, not a live view of it, so a
    # caller that wants the current status asks the store again.
    tasks = store()
    first = tasks.add("first")
    tasks.done(first.id)
    assert first.status == "active"
    assert tasks.get(first.id).status == "done"


# -- list, recent, summary --------------------------------------------------


def test_list_is_in_id_order_and_can_be_filtered() -> None:
    tasks = store()
    tasks.add("one")
    tasks.add("two")
    tasks.add("three")
    assert [task.title for task in tasks.list()] == ["one", "two", "three"]
    assert [task.title for task in tasks.list("queued")] == ["two", "three"]
    assert tasks.list("done") == []
    assert [task.title for task in tasks.recent(2)] == ["two", "three"]


def test_recent_takes_the_last_n_oldest_first() -> None:
    tasks = store()
    tasks.add("one")
    tasks.add("two")
    assert [shape(task) for task in tasks.recent(1)] == [(2, "two", "queued")]
    assert [task.title for task in tasks.recent(9)] == ["one", "two"]
    assert tasks.recent(0) == []


def test_the_summary_names_each_unfinished_task() -> None:
    assert store().summary() == "none"
    tasks = store()
    first = tasks.add("open chrome")
    tasks.add("search flights")
    tasks.done(first.id)
    assert tasks.summary() == "#2 [queued] search flights"
    tasks.activate(2)
    assert tasks.summary() == "#2 [active] search flights"


# -- notes ------------------------------------------------------------------


def test_a_note_lands_on_the_active_task() -> None:
    tasks = store()
    first = tasks.add("first")
    tasks.note("the window closed")
    assert tasks.notes(first.id) == ["the window closed"]
    assert tasks.notes(2) == []


def test_a_note_with_no_task_is_kept_unattached() -> None:
    tasks = store()
    tasks.add("only")
    tasks.note_for(None, "nobody's note")
    assert tasks.notes() == ["nobody's note"]
    assert tasks.notes(1) == []


def test_notes_come_back_oldest_first_and_the_limit_takes_the_newest() -> None:
    tasks = store()
    first = tasks.add("first")
    second = tasks.add("second")
    for text in ("a1", "a2", "a3"):
        tasks.note_for(first.id, text)
    tasks.note_for(second.id, "b1")
    assert tasks.notes(first.id) == ["a1", "a2", "a3"]
    assert tasks.notes(first.id, 1) == ["a3"]
    assert tasks.notes() == ["a1", "a2", "a3", "b1"]
    assert tasks.notes(None, 2) == ["a3", "b1"]


def test_note_targets_are_note_ids_in_order() -> None:
    tasks = store()
    first = tasks.add("first")
    second = tasks.add("second")
    tasks.note_for(first.id, "a1")
    tasks.note_for(first.id, "a2")
    tasks.note_for(None, "unattached")
    tasks.note_for(second.id, "b1")
    assert tasks.note_targets_since(0) == [(1, 1), (2, 1), (3, None), (4, 2)]
    assert tasks.note_targets_since(2) == [(3, None), (4, 2)]
    assert tasks.note_targets_since(4) == []


# -- history ----------------------------------------------------------------


def test_the_store_can_log_a_history_line() -> None:
    tasks = store()
    first = tasks.add("first")
    tasks.log("custom", "something happened", first.id)


# -- persistence ------------------------------------------------------------


def test_a_reopened_store_keeps_its_tasks_notes_and_note_ids() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "deep", "nested", "store.file")
        first = store(path)
        task = first.add("keep me")
        first.note_for(task.id, "before the restart")
        seen = first.note_targets_since(0)
        first.close()

        assert os.path.exists(path)
        if os.name != "nt":  # Windows has no POSIX mode bits to check
            assert os.stat(os.path.dirname(path)).st_mode & 0o777 == 0o700

        again = store(path)
        assert [shape(item) for item in again.list()] == [(1, "keep me", "active")]
        assert again.notes(task.id) == ["before the restart"]
        assert again.summary() == "#1 [active] keep me"
        again.note_for(task.id, "after the restart")
        assert again.note_targets_since(seen[-1][0]) == [(2, 1)]


def test_a_parent_that_is_a_file_fails_loudly() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        blocker = os.path.join(tmp, "file")
        open(blocker, "w").close()
        with pytest.raises(OSError):
            store(os.path.join(blocker, "store.file"))


# -- a closed store ---------------------------------------------------------


def test_a_closed_store_refuses_further_calls() -> None:
    tasks = store()
    tasks.add("first")
    tasks.close()
    for call in (
        lambda: tasks.add("second"),
        lambda: tasks.active(),
        lambda: tasks.list(),
        lambda: tasks.note("a note"),
        lambda: tasks.summary(),
        lambda: tasks.get(1),
        lambda: tasks.recent(1),
        lambda: tasks.notes(),
    ):
        with pytest.raises(REFUSES_AFTER_CLOSE):
            call()


def test_closing_twice_is_fine() -> None:
    tasks = store()
    tasks.close()
    tasks.close()


# -- the vendored store's own storage, which goes with it -------------------


@requires_sqlite
def test_the_file_is_a_sqlite_database() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "store.file")
        tasks = vendored_store(path)
        tasks.add("first")
        tasks.close()
        with open(path, "rb") as handle:
            assert handle.read(16) == b"SQLite format 3\x00"
        connection = sqlite3.connect(path)
        try:
            assert connection.execute("SELECT title FROM tasks").fetchall() == [("first",)]
        finally:
            connection.close()


@requires_sqlite
def test_the_schema_is_three_tables_and_one_index() -> None:
    tasks = vendored_store()
    rows = tasks.db.execute("SELECT type, name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name")
    assert [tuple(row) for row in rows] == [
        ("index", "notes_by_task"),
        ("table", "history"),
        ("table", "notes"),
        ("table", "tasks"),
    ]
    columns = {
        "tasks": ["id", "title", "status", "created", "updated"],
        "notes": ["id", "task_id", "text", "created"],
        "history": ["id", "task_id", "session", "kind", "text", "created"],
    }
    for table, expected in columns.items():
        names = [row[1] for row in tasks.db.execute(f"PRAGMA table_info({table})")]
        assert names == expected


@requires_sqlite
def test_the_history_rows_record_each_change() -> None:
    tasks = vendored_store()
    tasks.add("first")
    tasks.add("second")
    tasks.activate(2)
    tasks.done(1)
    tasks.log("custom", "text", 2)
    assert history_rows(tasks) == [
        ("task_add", "first", 1, ""),
        ("task_add", "second", 2, ""),
        ("task_activate", "", 2, ""),
        ("task_done", "", 1, ""),
        ("custom", "text", 2, ""),
    ]


@requires_sqlite
def test_the_session_rides_on_every_history_row() -> None:
    tasks = vendored_store(session="sess-1")
    tasks.add("with a session")
    assert history_rows(tasks) == [("task_add", "with a session", 1, "sess-1")]


@requires_sqlite
def test_the_refusals_are_the_database_saying_no() -> None:
    tasks = vendored_store()
    with pytest.raises(sqlite3.IntegrityError) as refused:
        tasks.db.execute("INSERT INTO tasks (title, status, created, updated) VALUES ('x', 'bogus', 0, 0)")
    assert str(refused.value) == "CHECK constraint failed: status IN ('active','queued','done')"

    with pytest.raises(sqlite3.IntegrityError) as refused:
        tasks.db.execute("INSERT INTO tasks (title, status, created, updated) VALUES (NULL, 'queued', 0, 0)")
    assert str(refused.value) == "NOT NULL constraint failed: tasks.title"

    tasks.close()
    with pytest.raises(sqlite3.ProgrammingError) as refused:
        tasks.add("after close")
    assert str(refused.value) == "Cannot operate on a closed database."


@requires_sqlite
def test_two_handles_on_one_path_see_each_other() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "store.file")
        first = vendored_store(path)
        first.add("from the first handle")
        second = vendored_store(path)
        assert [task.title for task in second.list()] == ["from the first handle"]
