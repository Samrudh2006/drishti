"""The collection probe names what it caught, before those finalisers run.

The probe exists because the Windows abort is inside a collection and the four fixes
before it removed the trigger rather than the fault. A probe that is wrong about *when*
it writes is worse than none: it has to name the objects while they are still alive, so
the line lands before the finaliser that faults. These tests hold that order, and the
off switch, which is what keeps it out of a normal run.
"""

from __future__ import annotations

import gc
import json
from pathlib import Path

import pytest

from tests import ci_gc_probe


class Watched:
    """A cycle the collector has to break, with a finaliser, which is the shape at issue."""

    def __del__(self) -> None:  # noqa: D105 - the body is not the subject
        pass


@pytest.fixture()
def probe(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv(ci_gc_probe.ENABLED_VARIABLE, "1")
    before = gc.get_debug()
    journal = tmp_path / "collections.jsonl"
    assert ci_gc_probe.install(str(journal)) is True
    try:
        yield journal
    finally:
        ci_gc_probe.uninstall()
        assert gc.get_debug() == before, "the probe left the collector's flags changed"


def test_a_collection_is_named_before_its_finalisers_run(probe: Path) -> None:
    """The types are written while the objects are still in `gc.garbage`."""
    cycle = Watched()
    cycle.self = cycle  # type: ignore[attr-defined]
    del cycle
    gc.collect()
    records = [json.loads(line) for line in probe.read_text(encoding="utf-8").splitlines()]
    named = {name for record in records for name, _count in record.get("types", [])}
    assert any(name.endswith(".Watched") for name in named), f"the cycle was not named: {named}"


def test_what_was_caught_is_no_longer_kept_after_the_line(probe: Path) -> None:
    """Nothing is held after the record: the probe names the objects, it does not keep them."""
    cycle = Watched()
    cycle.self = cycle  # type: ignore[attr-defined]
    del cycle
    gc.collect()
    assert gc.garbage == [], "the probe left the collection's objects held"


def test_the_probe_is_off_unless_it_is_asked_for(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Unset means no debug flags, no callback, and no file: a normal run costs nothing."""
    monkeypatch.delenv(ci_gc_probe.ENABLED_VARIABLE, raising=False)
    before = gc.get_debug()
    assert ci_gc_probe.install(str(tmp_path / "unused.jsonl")) is False
    assert gc.get_debug() == before
    assert ci_gc_probe._on_collection not in gc.callbacks


def test_the_probe_is_wanted_only_when_asked_for(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Nothing set, no marker: a normal run loads the module and does nothing."""
    for name in (ci_gc_probe.ENABLED_VARIABLE, "GITHUB_ACTIONS", "RUNNER_OS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(ci_gc_probe, "ENABLE_MARKER", tmp_path / "absent.enabled")
    assert ci_gc_probe.wanted() is False


def test_the_variable_is_enough(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ci_gc_probe.ENABLED_VARIABLE, "1")
    monkeypatch.setattr(ci_gc_probe, "ENABLE_MARKER", tmp_path / "absent.enabled")
    assert ci_gc_probe.wanted() is True


def test_the_marker_turns_it_on_for_a_windows_runner_and_nowhere_else(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The route that needs no workflow edit, and the guard that keeps it off Linux."""
    marker = tmp_path / "ci_gc_probe.enabled"
    marker.write_text("", encoding="utf-8")
    monkeypatch.delenv(ci_gc_probe.ENABLED_VARIABLE, raising=False)
    monkeypatch.setattr(ci_gc_probe, "ENABLE_MARKER", marker)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("RUNNER_OS", "Windows")
    assert ci_gc_probe.wanted() is True
    monkeypatch.setenv("RUNNER_OS", "Linux")
    assert ci_gc_probe.wanted() is False, "a marker in the tree must not probe the Linux lanes"


def test_the_marker_can_name_the_one_job_it_is_for(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A diagnostic belongs on the tracking job, not on the run that has to stay a gate."""
    marker = tmp_path / "ci_gc_probe.enabled"
    marker.write_text("windows-312\n", encoding="utf-8")
    monkeypatch.delenv(ci_gc_probe.ENABLED_VARIABLE, raising=False)
    monkeypatch.setattr(ci_gc_probe, "ENABLE_MARKER", marker)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("RUNNER_OS", "Windows")
    monkeypatch.setenv("GITHUB_JOB", "windows-312")
    assert ci_gc_probe.wanted() is True
    monkeypatch.setenv("GITHUB_JOB", "windows")
    assert ci_gc_probe.wanted() is False, "the gate must not be turned into a diagnostic run"


def test_the_journal_can_tell_a_hard_exit_from_a_shutdown(probe: Path) -> None:
    """Three endings, three different bugs, and only the journal is left to say which.

    `session_end` is pytest reaching its end, `atexit` without it is an interpreter that
    still shut down, and neither means the process left through `os._exit` or was
    terminated. On 6ed728e2 the run ended with no summary and exit 1, and which of the
    three it was is exactly what could not be told from the log.
    """
    ci_gc_probe._at_exit()
    records = [json.loads(line) for line in probe.read_text(encoding="utf-8").splitlines()]
    assert any(record.get("atexit") is True for record in records), records


def _a_cycle_named(name: str) -> object:
    """An unreachable cycle of a class whose name this test can look for."""
    kind = type(name, (), {})
    obj = kind()
    obj.self = obj  # type: ignore[attr-defined]
    return obj


def test_a_rare_type_survives_a_long_type_list(probe: Path) -> None:
    """The list is the whole list, and `types_total` says so.

    This is the failure that held the probe out of the tree: inside a 287-test run the
    assertion printed exactly sixty types and the cycle's own was not among them, because
    the record was `most_common(60)` with nothing saying it had been cut. A short list that
    looks complete is the same lie as an element table that drops controls. Put the slice
    back and this fails.
    """
    holder: dict[str, object] = {}
    holder["cycle"] = holder
    holder["rare"] = _a_cycle_named("Rare")
    for number in range(80):
        holder[f"filler{number}"] = type(f"Filler{number}", (), {})()
    holder["rare"].back = holder  # type: ignore[attr-defined]
    del holder
    gc.collect()
    records = [json.loads(line) for line in probe.read_text(encoding="utf-8").splitlines()]
    named = [record for record in records if record.get("types")]
    caught = {name for record in named for name, _count in record["types"]}
    assert any(name.endswith(".Rare") for name in caught), f"the rare type was cut: {sorted(caught)[:12]}"
    biggest = max(named, key=lambda record: record["types_total"])
    assert biggest["types_total"] == len(biggest["types"]), "the list was shortened and did not say so"
    assert biggest["types_total"] > 60, f"this collection did not reach the old cap: {biggest['types_total']}"


def test_a_type_is_named_even_after_many_collections(probe: Path) -> None:
    """A collection count is not a reason to stop naming: the late type is still named."""
    for number in range(30):
        earlier = _a_cycle_named(f"Earlier{number}")
        del earlier
        gc.collect()
    late = _a_cycle_named("Late")
    del late
    gc.collect()
    records = [json.loads(line) for line in probe.read_text(encoding="utf-8").splitlines()]
    caught = {name for record in records if record.get("types") for name, _count in record["types"]}
    assert any(name.endswith(".Late") for name in caught), f"the late type was not named: {sorted(caught)[:12]}"


def test_the_journal_says_when_it_stopped_writing(probe: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Over its budget the probe stops writing and says so; silence would read as "nothing left"."""
    monkeypatch.setattr(ci_gc_probe, "JOURNAL_BUDGET_BYTES", 1)
    for name in ("First", "Second"):
        cycle = _a_cycle_named(name)
        del cycle
        gc.collect()
    ci_gc_probe.pytest_sessionfinish(None, 0)
    records = [json.loads(line) for line in probe.read_text(encoding="utf-8").splitlines()]
    assert any(record.get("journal_full") is True for record in records), records
    end = [record for record in records if record.get("session_end")]
    assert end and end[-1]["journal_full"] is True, end
