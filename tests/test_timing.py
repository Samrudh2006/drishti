"""Where the milliseconds go: the phase timer used by the loops and the CLI."""

from __future__ import annotations

import time

from drishti.timing import Timings, phase, timing_enabled_default


def test_phases_are_counted_and_summarised() -> None:
    timings = Timings(enabled=True)
    for _ in range(3):
        timings.new_step()
        with phase(timings, "capture"):
            time.sleep(0.002)
        with phase(timings, "decide"):
            pass
    summary = timings.summary()
    assert summary["capture"]["count"] == 3.0
    assert summary["capture"]["mean_ms"] > 0
    assert summary["decide"]["count"] == 3.0
    assert timings.total_ms() > 0


def test_a_disabled_timer_records_nothing() -> None:
    timings = Timings(enabled=False)
    with phase(timings, "capture"):
        time.sleep(0.001)
    assert timings.summary() == {}
    assert timings.table() == "no timings recorded"


def test_the_table_prints_every_phase() -> None:
    timings = Timings(enabled=True)
    timings.new_step()
    with phase(timings, "capture"):
        pass
    table = timings.table()
    assert "capture" in table
    assert "total" in table


def test_a_phase_that_raises_still_records() -> None:
    timings = Timings(enabled=True)
    timings.new_step()
    try:
        with phase(timings, "execute"):
            raise RuntimeError("boom")
    except RuntimeError:
        pass
    assert timings.summary()["execute"]["count"] == 1.0


def test_steps_accumulate_per_step() -> None:
    timings = Timings(enabled=True)
    timings.new_step()
    with phase(timings, "capture"):
        pass
    with phase(timings, "decide"):
        pass
    assert set(timings.steps[0]) == {"capture", "decide"}


def test_env_flag_reads_the_variable(monkeypatch) -> None:
    monkeypatch.setenv("DRISHTI_TIMING", "1")
    assert timing_enabled_default() is True
    monkeypatch.setenv("DRISHTI_TIMING", "0")
    assert timing_enabled_default() is False


def test_the_old_variable_name_still_turns_timing_on(monkeypatch) -> None:
    """Another project's name used to hold this flag; a shell that sets it still works."""
    monkeypatch.delenv("DRISHTI_TIMING", raising=False)
    monkeypatch.setenv("LOCALDIVE_TIMING", "1")
    assert timing_enabled_default() is True
    monkeypatch.setenv("DRISHTI_TIMING", "0")
    # The new name wins when both are set.
    assert timing_enabled_default() is False
