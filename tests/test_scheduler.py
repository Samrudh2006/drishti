"""Several instructions at once, against the engine's real task store."""

from __future__ import annotations

import pytest

from drishti.scheduler import Scheduler

from drishti.engine.tasks import TaskStore


@pytest.fixture()
def store() -> TaskStore:
    store = TaskStore(":memory:")
    yield store
    store.close()


def test_one_utterance_becomes_three_tasks_in_order(store: TaskStore) -> None:
    scheduler = Scheduler(store)
    tasks = scheduler.submit("open chrome, then search flights, then email me")
    assert [task.title for task in tasks] == ["open chrome", "search flights", "email me"]
    assert tasks[0].status == "active"
    assert [task.status for task in tasks[1:]] == ["queued", "queued"]
    assert scheduler.progress() == "1 of 3: open chrome"


def test_finishing_advances_to_the_next(store: TaskStore) -> None:
    scheduler = Scheduler(store)
    scheduler.submit("open chrome then search flights")
    first = scheduler.current()
    second = scheduler.finish(first, ok=True, summary="chrome is open")
    assert second.title == "search flights"
    assert second.status == "active"
    assert scheduler.progress() == "2 of 2: search flights"


def test_a_failure_does_not_drop_the_rest(store: TaskStore) -> None:
    scheduler = Scheduler(store)
    results = scheduler.run(
        "open chrome then search flights then email me",
        lambda goal: {"ok": goal != "search flights", "summary": "no browser" if goal == "search flights" else "did it"},
    )
    assert [item["task"] for item in results] == ["open chrome", "search flights", "email me"]
    assert [item["ok"] for item in results] == [True, False, True]
    assert scheduler.progress() == "all done"


def test_the_store_keeps_the_record(store: TaskStore) -> None:
    scheduler = Scheduler(store)
    scheduler.run("open chrome then email me", lambda goal: {"ok": True, "summary": f"did {goal}"})
    notes = store.notes()
    assert any("did open chrome" in note for note in notes)
    assert any("did email me" in note for note in notes)
    assert store.list("done") and len(store.list("done")) == 2


def test_submitting_while_busy_queues_behind(store: TaskStore) -> None:
    scheduler = Scheduler(store)
    scheduler.submit("open chrome")
    later = scheduler.submit("write a report about the launch")
    assert later[0].status == "queued"
    assert scheduler.current().title == "open chrome"
    assert scheduler.progress() == "1 of 2: open chrome"


def test_an_exception_in_one_task_is_recorded_not_raised(store: TaskStore) -> None:
    scheduler = Scheduler(store)

    def runner(goal: str) -> dict:
        raise RuntimeError("engine died")

    results = scheduler.run("open chrome then email me", runner)
    assert len(results) == 2
    assert all(item["ok"] is False for item in results)
    assert "engine died" in results[0]["summary"]


def test_empty_utterance_queues_nothing(store: TaskStore) -> None:
    scheduler = Scheduler(store)
    assert scheduler.submit("   ") == []
    assert scheduler.progress() == "all done"


def test_max_tasks_is_respected(store: TaskStore) -> None:
    scheduler = Scheduler(store, max_tasks=2)
    tasks = scheduler.submit("open a then open b then open c then open d")
    assert len(tasks) == 2
