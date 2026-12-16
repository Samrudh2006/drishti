"""Our task store: one active task, a queue behind it, and the answers pinned in
`test_task_store_characterization.py`."""

from __future__ import annotations

import json
from pathlib import Path

from drishti.engine.tasks import ACTIVE, DONE, QUEUED, TaskStore


def store(path: str = ":memory:") -> TaskStore:
    return TaskStore(path=path)


# -- the contract -----------------------------------------------------------


def test_the_first_task_takes_the_active_slot() -> None:
    ours = store()
    task = ours.add("book a flight")
    assert task.status == ACTIVE
    assert ours.active() is not None and ours.active().title == "book a flight"


def test_a_second_task_queues_behind_it() -> None:
    ours = store()
    ours.add("first")
    second = ours.add("second")
    assert second.status == QUEUED
    assert ours.active().title == "first"


def test_a_task_can_take_the_slot_explicitly() -> None:
    ours = store()
    ours.add("first")
    second = ours.add("second", activate=True)
    assert second.status == ACTIVE
    assert ours.get(1).status == QUEUED


def test_finishing_the_active_task_leaves_the_slot_empty() -> None:
    """Nothing is promoted silently: the user decides what runs next."""
    ours = store()
    ours.add("first")
    ours.add("second")
    ours.done(1)
    assert ours.active() is None
    assert ours.get(1).status == DONE


def test_activating_a_queued_task_promotes_it_and_queues_the_other() -> None:
    ours = store()
    ours.add("first")
    ours.add("second")
    ours.activate(2)
    assert ours.active().title == "second"
    assert ours.get(1).status == QUEUED


def test_an_unknown_task_is_none_not_an_exception() -> None:
    ours = store()
    assert ours.activate(99) is None
    assert ours.done(99) is None
    assert ours.get(99) is None


def test_notes_belong_to_their_task() -> None:
    ours = store()
    ours.add("first")
    ours.add("second")
    ours.note_for(1, "asked for friday")
    ours.note_for(2, "waiting on priya")
    assert ours.notes(1) == ["asked for friday"]
    assert ours.notes(2) == ["waiting on priya"]
    assert "asked for friday" in ours.notes(None)


def test_a_note_without_a_task_goes_to_the_active_one() -> None:
    ours = store()
    ours.add("first")
    ours.note("halfway through")
    assert ours.notes(1) == ["halfway through"]


def test_the_summary_names_each_unfinished_task() -> None:
    ours = store()
    ours.add("first")
    ours.add("second")
    assert ours.summary() == "#1 [active] first\n#2 [queued] second"
    ours.done(1)
    assert ours.summary() == "#2 [queued] second"


def test_an_empty_store_says_so() -> None:
    assert store().summary() == "none"


# -- the file ---------------------------------------------------------------


def test_the_store_survives_a_restart(tmp_path: Path) -> None:
    path = tmp_path / "tasks.json"
    first = store(str(path))
    first.add("book a flight")
    first.note_for(1, "for friday")
    first.close()

    again = store(str(path))
    assert again.active() is not None and again.active().title == "book a flight"
    assert again.notes(1) == ["for friday"]


def test_a_corrupt_file_is_an_empty_store_not_a_crash(tmp_path: Path) -> None:
    path = tmp_path / "tasks.json"
    path.write_text("{not json", encoding="utf-8")
    assert store(str(path)).list() == []


def test_the_file_is_readable_json(tmp_path: Path) -> None:
    path = tmp_path / "tasks.json"
    ours = store(str(path))
    ours.add("one")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["tasks"][0]["title"] == "one"


def test_every_task_is_kept() -> None:
    """The vendored store kept every task and so do we: no eviction.

    Ours used to evict down to MAX_TASKS to keep the file bounded. That is the safer
    behaviour, and dropping it is a deliberate product decision for later, not a
    silent one: tonight the store has to answer exactly as the vendored one did.
    """
    ours = store()
    ours.add("active one")
    for index in range(205):
        ours.add(f"queued {index}")
    assert len(ours.list()) == 206
    assert ours.active() is not None and ours.active().title == "active one"


def test_the_session_builds_our_store_whatever_the_engine_is() -> None:  # type: ignore[no-untyped-def]
    from drishti.engine.select import task_store_class

    assert task_store_class() is TaskStore
    assert task_store_class("ours") is TaskStore
    assert task_store_class("nonsense") is TaskStore
