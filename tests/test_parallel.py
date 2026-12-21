"""Several asks at once: the file ones run together, the screen ones keep the queue.

What he picked on Dec 16 ("indulo 1 select chesa nenu") was direct-tool tasks in
parallel and screen tasks queued. These tests pin both halves: the asks that run
together really do overlap, and an ask that needs the screen never enters the lane
- not when it is classified, and not when the direct lanes decline it at run time.
"""

from __future__ import annotations

import asyncio
import time

import pytest

from drishti.engine.tasks import TaskStore
from drishti.parallel import MAX_PARALLEL, ParallelLane, is_direct, partition


@pytest.fixture()
def store() -> TaskStore:
    store = TaskStore(":memory:")
    yield store
    store.close()


def slow(seconds: float, ok: bool = True):
    async def run_one(goal: str, task) -> dict:
        await asyncio.sleep(seconds)
        return {"ok": ok, "summary": f"did {goal}"}

    return run_one


# ---------------------------------------------------------------- what may run


@pytest.mark.parametrize(
    "ask",
    [
        "make me a spreadsheet about the temple donations",
        "create a presentation about the monsoons",
        "write a document about the audit",
        "change app.py so that total handles an empty list",
    ],
)
def test_a_file_ask_may_run_beside_another(ask: str) -> None:
    assert is_direct(ask)


@pytest.mark.parametrize(
    "ask",
    [
        "click the save button",
        "type hello into the search box",
        "open notepad",
        "scroll down",
        "play some telugu songs",
        "close chrome",
        "click the save button in google sheets",
    ],
)
def test_an_ask_that_acts_on_the_screen_never_enters_the_lane(ask: str) -> None:
    assert not is_direct(ask)


def test_the_partition_keeps_the_order_of_the_screen_work() -> None:
    direct, serial = partition(["make me a docx about tea", "open chrome", "make me a sheet about rent", "scroll down"])
    assert direct == ["make me a docx about tea", "make me a sheet about rent"]
    assert serial == ["open chrome", "scroll down"]


# ------------------------------------------------------------------ concurrency


def test_three_file_asks_run_at_the_same_time(store: TaskStore) -> None:
    one_wait = 0.2
    lane = ParallelLane(store, run_one=slow(one_wait))
    goals = ["make me a docx about tea", "make me a sheet about rent", "make me a pptx about the plan"]

    async def go() -> list:
        return await lane.run(goals)

    started = time.monotonic()
    results = asyncio.run(go())
    elapsed = time.monotonic() - started
    assert [r.ok for r in results] == [True, True, True]
    # One after another would be three waits. Three at once is one wait plus whatever the
    # runner adds, and two waits is the line: a runner slow enough to cross it is slow
    # enough that the result means nothing anyway.
    assert elapsed < 2 * one_wait
    assert [t.status for t in store.list()] == ["done", "done", "done"]


def test_the_lane_runs_no_more_than_its_bound_at_once(store: TaskStore) -> None:
    lane = ParallelLane(store, run_one=slow(0.1), max_parallel=1)
    goals = ["make me a docx about tea", "make me a sheet about rent"]

    async def go() -> list:
        return await lane.run(goals)

    started = time.monotonic()
    asyncio.run(go())
    assert time.monotonic() - started >= 0.2


def test_one_failed_ask_does_not_take_the_others_with_it(store: TaskStore) -> None:
    async def run_one(goal: str, task) -> dict:
        await asyncio.sleep(0.01)
        if "sheet" in goal:
            raise RuntimeError("the model went away")
        return {"ok": True, "summary": "did it"}

    lane = ParallelLane(store, run_one=run_one)
    goals = ["make me a docx about tea", "make me a sheet about rent"]

    async def go() -> list:
        return await lane.run(goals)

    results = asyncio.run(go())
    assert [r.ok for r in results] == [True, False]
    statuses = {t.title: t.status for t in store.list()}
    assert statuses["make me a docx about tea"] == "done"
    assert statuses["make me a sheet about rent"] == "stopped"
    assert any("model went away" in note for note in store.notes())


def test_an_ask_that_answers_as_the_engines_result_finishes_its_row(store: TaskStore) -> None:
    """A direct ask answers with the engine's Result, not with a dict.

    Reading `.get` off it raised AttributeError inside the lane's own task, which
    nothing retrieved: the row of a run that had finished stayed `running` for ever.
    Seen on the macos lane of run 50407607478 on 9bd5d7f.
    """
    from drishti.engine.adapter import Result

    async def run_one(goal: str, task) -> Result:
        await asyncio.sleep(0.01)
        if "sheet" in goal:
            return Result(status="error", summary="", error="the model went away")
        return Result(status="done", summary="wrote the document")

    lane = ParallelLane(store, run_one=run_one)
    goals = ["make me a docx about tea", "make me a sheet about rent"]

    async def go() -> list:
        return await lane.run(goals)

    results = asyncio.run(go())
    assert [r.ok for r in results] == [True, False]
    statuses = {t.title: t.status for t in store.list()}
    assert statuses["make me a docx about tea"] == "done"
    assert statuses["make me a sheet about rent"] == "stopped"
    assert any("the model went away" in note for note in store.notes())


def test_an_ask_the_direct_lanes_decline_goes_back_to_the_queue(store: TaskStore) -> None:
    async def run_one(goal: str, task):
        return None

    lane = ParallelLane(store, run_one=run_one)
    results = asyncio.run(lane.run(["make me a docx about tea"]))
    assert results[0].declined
    assert store.list("queued") and store.list("queued")[0].title == "make me a docx about tea"
    assert store.list("running") == []
    assert any("needs the screen" in note for note in store.notes())


def test_a_screen_ask_is_never_started_by_the_lane(store: TaskStore) -> None:
    ran: list[str] = []

    async def run_one(goal: str, task) -> dict:
        ran.append(goal)
        return {"ok": True, "summary": "did it"}

    lane = ParallelLane(store, run_one=run_one)
    asyncio.run(lane.run(["click the save button", "open notepad"]))
    assert ran == []
    assert store.list() == []


def test_a_row_is_running_while_its_ask_runs(store: TaskStore) -> None:
    seen: list[str] = []

    async def run_one(goal: str, task) -> dict:
        seen.extend(t.status for t in store.list("running"))
        return {"ok": True, "summary": "did it"}

    lane = ParallelLane(store, run_one=run_one)
    asyncio.run(lane.run(["make me a docx about tea"]))
    assert seen == ["running"]


def test_an_ask_that_outlives_its_bound_is_stopped_and_says_so(store: TaskStore) -> None:
    lane = ParallelLane(store, run_one=slow(0.5), timeout=0.05)
    results = asyncio.run(lane.run(["make me a docx about tea"]))
    assert results[0].ok is False
    assert "longer than" in results[0].summary
    assert store.list("stopped")


def test_the_bound_is_three_by_default() -> None:
    assert MAX_PARALLEL == 3
