"""Automations: a schedule that survives the session, and a clock that does not lie.

He asked for automations on Dec 18. What the tree had was a task queue and a routine
replayed by hand, so "every morning at nine" had nowhere to live. These tests pin the
three things that make a clock trustworthy: the words become a schedule, the schedule
survives a restart, and a missed slot fires once rather than once per missed minute.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from drishti.automations import (
    MAX_AUTOMATIONS,
    AutomationStore,
    Ticker,
    When,
    describe,
    parse,
)


def at(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute)


# ------------------------------------------------------------------- the words


@pytest.mark.parametrize(
    "said,when,ask",
    [
        ("every morning at 9 open my mail", When("daily", hour=9), "open my mail"),
        ("every day at 6:30 pm send me the summary", When("daily", hour=18, minute=30), "send me the summary"),
        ("daily at 22:15 say good night", When("daily", hour=22, minute=15), "say good night"),
        ("every evening open spotify", When("daily", hour=18), "open spotify"),
        ("every 30 minutes check the build", When("interval", minutes=30), "check the build"),
        ("every hour open the dashboard", When("interval", minutes=60), "open the dashboard"),
        ("every monday at 9 make the weekly sheet", When("weekly", hour=9, days=(0,), minute=0), "make the weekly sheet"),
        (
            "every monday and thursday at 8 run the report",
            When("weekly", hour=8, days=(0, 3)),
            "run the report",
        ),
    ],
)
def test_the_words_become_a_schedule(said: str, when: When, ask: str) -> None:
    assert parse(said) == (when, ask)


@pytest.mark.parametrize(
    "said",
    ["open notepad", "every day", "make me a docx about tea", "", "every monday"],
)
def test_a_sentence_that_is_not_an_automation_is_left_alone(said: str) -> None:
    assert parse(said) is None


def test_an_impossible_time_is_refused_rather_than_saved() -> None:
    with pytest.raises(ValueError):
        When("daily", hour=25)
    with pytest.raises(ValueError):
        When("weekly", hour=9, days=())
    with pytest.raises(ValueError):
        When("interval", minutes=1)


# ------------------------------------------------------------------ the clock


def test_a_daily_slot_is_today_or_tomorrow() -> None:
    when = When("daily", hour=9)
    assert when.next_after(at(2026, 12, 18, 8, 0)) == at(2026, 12, 18, 9, 0)
    assert when.next_after(at(2026, 12, 18, 9, 0)) == at(2026, 12, 19, 9, 0)  # strictly after
    assert when.next_after(at(2026, 12, 18, 23, 0)) == at(2026, 12, 19, 9, 0)


def test_a_weekly_slot_is_the_next_named_day() -> None:
    when = When("weekly", hour=9, days=(0, 3))  # Monday and Thursday
    assert when.next_after(at(2026, 12, 18, 23, 0)) == at(2026, 12, 21, 9, 0)  # Fri -> Mon
    assert when.next_after(at(2026, 12, 21, 10, 0)) == at(2026, 12, 24, 9, 0)  # Mon -> Thu


def test_an_interval_slot_is_from_the_moment_it_ran() -> None:
    assert When("interval", minutes=30).next_after(at(2026, 12, 18, 9, 0)) == at(2026, 12, 18, 9, 30)


def test_the_schedule_says_itself_in_words() -> None:
    assert When("daily", hour=9).describe() == "every day at 09:00"
    assert When("weekly", hour=8, days=(0,)).describe() == "every Monday at 08:00"
    assert When("interval", minutes=30).describe() == "every 30 minutes"
    assert When("interval", minutes=60).describe() == "every hour"


# ------------------------------------------------------------------- the file


def test_an_automation_survives_a_restart(tmp_path: Path) -> None:
    path = tmp_path / "automations.json"
    store = AutomationStore(path)
    saved = store.add("open my mail", When("daily", hour=9), now=at(2026, 12, 18, 22, 0))
    assert saved.next_run == "2026-12-19T09:00:00"

    again = AutomationStore(path)
    assert [item.request for item in again.all()] == ["open my mail"]
    assert again.all()[0].when == When("daily", hour=9)
    assert again.all()[0].next_run == "2026-12-19T09:00:00"


def test_saying_it_twice_is_one_automation(tmp_path: Path) -> None:
    store = AutomationStore(tmp_path / "automations.json")
    first = store.add("open my mail", When("daily", hour=9))
    second = store.add("open   my mail", When("daily", hour=9))
    assert first.id == second.id
    assert len(store.all()) == 1


def test_a_bad_file_is_kept_aside_rather_than_overwritten(tmp_path: Path) -> None:
    path = tmp_path / "automations.json"
    path.write_text("{not json", encoding="utf-8")
    store = AutomationStore(path)
    assert store.all() == []
    assert "could not be used" in store.load_error
    assert (tmp_path / "automations.json.corrupt").exists()


def test_there_is_a_bound_on_how_many(tmp_path: Path) -> None:
    store = AutomationStore(tmp_path / "automations.json")
    for index in range(MAX_AUTOMATIONS):
        store.add(f"task {index}", When("daily", hour=index % 24))
    with pytest.raises(ValueError):
        store.add("one too many", When("daily", hour=7))


def test_removing_by_the_words_he_said(tmp_path: Path) -> None:
    store = AutomationStore(tmp_path / "automations.json")
    store.add("open my mail", When("daily", hour=9))
    assert store.remove("open my mail")
    assert store.all() == []


def test_an_automation_that_is_off_never_comes_due(tmp_path: Path) -> None:
    store = AutomationStore(tmp_path / "automations.json")
    store.add("open my mail", When("daily", hour=9), now=at(2026, 12, 18, 8, 0))
    store.enable("open my mail", False)
    assert store.due(at(2026, 12, 18, 9, 30)) == []


def test_one_line_per_automation_for_the_person(tmp_path: Path) -> None:
    store = AutomationStore(tmp_path / "automations.json")
    assert describe(store) == "no automations"
    store.add("open my mail", When("daily", hour=9), now=at(2026, 12, 18, 22, 0))
    line = describe(store)
    assert "open my mail" in line and "every day at 09:00" in line and "next 2026-12-19T09:00:00" in line


# ------------------------------------------------------------------ the firing


def test_a_due_automation_fires_once_and_the_next_slot_moves(tmp_path: Path) -> None:
    store = AutomationStore(tmp_path / "automations.json")
    store.add("open my mail", When("daily", hour=9), now=at(2026, 12, 18, 8, 0))
    fired: list[str] = []

    async def fire(item):
        fired.append(item.request)
        return True, "queued"

    ticker = Ticker(store, fire, clock=lambda: at(2026, 12, 18, 9, 1))
    ran = asyncio.run(ticker.tick())
    assert [item.request for item in ran] == ["open my mail"]
    assert fired == ["open my mail"]
    assert store.all()[0].last_run == "2026-12-18T09:01:00"
    assert store.all()[0].next_run == "2026-12-19T09:00:00"
    # A second tick in the same minute is not a second run.
    assert asyncio.run(ticker.tick()) == []


def test_a_day_asleep_fires_once_not_once_per_missed_slot(tmp_path: Path) -> None:
    store = AutomationStore(tmp_path / "automations.json")
    store.add("say good morning", When("daily", hour=9), now=at(2026, 12, 15, 8, 0))
    fired: list[str] = []

    async def fire(item):
        fired.append(item.request)
        return True, "said it"

    ticker = Ticker(store, fire, clock=lambda: at(2026, 12, 18, 14, 0))
    asyncio.run(ticker.tick())
    assert fired == ["say good morning"]
    assert store.all()[0].next_run == "2026-12-19T09:00:00"


def test_a_failed_fire_is_recorded_and_does_not_stop_the_next(tmp_path: Path) -> None:
    store = AutomationStore(tmp_path / "automations.json")
    store.add("open my mail", When("daily", hour=9), now=at(2026, 12, 18, 8, 0))
    errors: list[str] = []

    async def fire(item):
        raise RuntimeError("the model is down")

    ticker = Ticker(store, fire, clock=lambda: at(2026, 12, 18, 9, 0), on_error=errors.append)
    asyncio.run(ticker.tick())
    item = store.all()[0]
    assert item.last_result.startswith("failed:")
    assert "model is down" in item.last_result
    assert item.next_run == "2026-12-19T09:00:00"
    assert errors and "model is down" in errors[0]


def test_a_fire_that_queues_says_so(tmp_path: Path) -> None:
    store = AutomationStore(tmp_path / "automations.json")
    store.add("open my mail", When("daily", hour=9), now=at(2026, 12, 18, 8, 0))

    async def fire(item):
        return True, "queued behind the running task"

    asyncio.run(Ticker(store, fire, clock=lambda: at(2026, 12, 18, 9, 0)).tick())
    assert "queued behind" in store.all()[0].last_result


def test_the_ticker_stops_when_told(tmp_path: Path) -> None:
    store = AutomationStore(tmp_path / "automations.json")
    ticker = Ticker(store, lambda item: (True, "ran"), interval=0.01)

    async def go() -> None:
        task = asyncio.ensure_future(ticker.run())
        await asyncio.sleep(0.03)
        ticker.stop()
        await asyncio.wait_for(task, 1)

    asyncio.run(go())


def test_an_automation_due_at_a_slot_the_clock_skipped_is_not_lost(tmp_path: Path) -> None:
    """A laptop that was off at nine fires at ten, once, rather than never."""
    store = AutomationStore(tmp_path / "automations.json")
    store.add("open my mail", When("daily", hour=9), now=at(2026, 12, 18, 8, 0))
    fired: list[str] = []

    async def fire(item):
        fired.append(item.request)
        return True, "ran late"

    ticker = Ticker(store, fire, clock=lambda: at(2026, 12, 18, 10, 0))
    asyncio.run(ticker.tick())
    assert fired == ["open my mail"]
    assert store.all()[0].next_run == "2026-12-19T09:00:00"
    assert store.all()[0].next_at() > datetime(2026, 12, 18, 10, 0) + timedelta(hours=1)
