"""The run log: what a session writes, and what reading it back promises.

The first group states what the log already did, written against the module that is
in the tree now, so the replacement either keeps all of it or shows exactly what
changed. The second group states what ours does differently, one test per claim.

Nothing here touches the network or the user's home: every run directory is a
temporary one.
"""

from __future__ import annotations

import importlib
import json
import os
import stat
from pathlib import Path
from typing import Any

import pytest

from drishti.clock import SessionClock
import sys

TELEMETRY = os.environ.get("DRISHTI_TELEMETRY_MODULE", "drishti.telemetry")


def tele() -> Any:
    return importlib.import_module(TELEMETRY)


def log(tmp_path: Path, **kwargs: Any) -> Any:
    return tele().Telemetry(tmp_path, SessionClock(), **kwargs)


def lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


# ------------------------------------------------------- what the log already did


def test_an_event_round_trips_with_its_time_type_and_fields(tmp_path: Path) -> None:
    t = log(tmp_path, session_id="one")
    t.event("turn", turn=3, frame_seq=11)
    t.close()

    (record,) = tele().read_run(t.path)
    assert record["type"] == "turn"
    assert record["turn"] == 3
    assert record["frame_seq"] == 11
    assert isinstance(record["t"], (int, float)) and record["t"] >= 0.0


def test_every_event_is_one_line_in_order(tmp_path: Path) -> None:
    t = log(tmp_path, session_id="order")
    for n in range(5):
        t.event("step", n=n)
    t.close()

    assert [r["n"] for r in tele().iter_run(t.path)] == [0, 1, 2, 3, 4]
    assert len(lines(t.path)) == 5


def test_the_file_is_named_after_the_session(tmp_path: Path) -> None:
    t = log(tmp_path, session_id="20260101-000000-abcdef")
    t.close()
    assert t.path == tmp_path / "20260101-000000-abcdef.jsonl"


def test_a_session_id_is_made_when_none_is_given_and_two_differ(tmp_path: Path) -> None:
    a, b = log(tmp_path), log(tmp_path)
    try:
        assert a.session_id and b.session_id
        assert a.session_id != b.session_id
        assert a.path == tmp_path / f"{a.session_id}.jsonl"
    finally:
        a.close()
        b.close()


def test_a_run_directory_is_private_and_an_existing_one_is_left_alone(tmp_path: Path) -> None:
    if sys.platform == "win32":
        pytest.skip(
            "this asserts POSIX file modes: Windows has no 0o700/0o600 on a directory to check, "
            "so the privacy of a run directory cannot be tested on this platform"
        )
    fresh = tmp_path / "made"
    t = log(fresh)
    try:
        assert stat.S_IMODE(fresh.stat().st_mode) == 0o700, "typed text lands here"
        assert stat.S_IMODE(t.path.stat().st_mode) == 0o600
    finally:
        t.close()

    shared = tmp_path / "shared"
    shared.mkdir(mode=0o755)
    os.chmod(shared, 0o755)
    t2 = log(shared)
    try:
        assert stat.S_IMODE(shared.stat().st_mode) == 0o755, "the owner's mode is not overridden"
    finally:
        t2.close()


def test_a_disabled_log_writes_nothing_and_has_no_path(tmp_path: Path) -> None:
    t = log(tmp_path, enabled=False)
    t.event("turn", turn=1)
    t.close()
    assert t.path is None
    assert list(tmp_path.iterdir()) == []


def test_a_byte_order_mark_from_powershell_is_tolerated(tmp_path: Path) -> None:
    """Windows PowerShell prepends a BOM to the whole file; the records are still JSON."""
    path = tmp_path / "bom.jsonl"
    path.write_bytes(b"\xef\xbb\xbf" + b'{"t": 0.0, "type": "a"}\n{"t": 1.0, "type": "b"}\n')
    assert [r["type"] for r in tele().iter_run(path)] == ["a", "b"]


def test_blank_lines_are_skipped(tmp_path: Path) -> None:
    path = tmp_path / "blank.jsonl"
    path.write_bytes(b'{"t": 0.0, "type": "a"}\n\n   \n{"t": 1.0, "type": "b"}\n')
    assert [r["type"] for r in tele().iter_run(path)] == ["a", "b"]


def test_an_interrupted_final_write_is_named_not_hidden(tmp_path: Path) -> None:
    """A crash mid-write leaves half a line. The reader says so and keeps what is whole."""
    path = tmp_path / "cut.jsonl"
    path.write_bytes(b'{"t": 0.0, "type": "a"}\n{"t": 1.0, "ty')

    seen = []
    with pytest.raises(tele().RunRecordError) as caught:
        for record in tele().iter_run(path):
            seen.append(record)
    assert caught.value.unterminated is True
    assert [r["type"] for r in seen] == ["a"]


def test_a_broken_record_in_the_middle_is_an_error_without_the_interrupted_flag(tmp_path: Path) -> None:
    path = tmp_path / "bad.jsonl"
    path.write_bytes(b'{"t": 0.0, "type": "a"}\nnot json\n{"t": 2.0, "type": "c"}\n')
    with pytest.raises(tele().RunRecordError) as caught:
        tele().read_run(path)
    assert caught.value.unterminated is False
    assert "line 2" in str(caught.value)


def test_a_record_without_a_string_type_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "notype.jsonl"
    path.write_bytes(b'{"t": 0.0}\n[1, 2]\n')
    with pytest.raises(tele().RunRecordError) as caught:
        tele().read_run(path)
    assert caught.value.unterminated is False


def test_a_character_cut_in_half_at_the_end_is_an_interrupted_write(tmp_path: Path) -> None:
    """A session that died mid-character leaves bytes no decoder can finish.

    Typed text is stored, and this project's users type Telugu, so a cut inside a
    multi-byte character is the ordinary way a crash looks in this file.
    """
    path = tmp_path / "halfchar.jsonl"
    path.write_bytes(b'{"t": 0.0, "type": "a"}\n{"t": 1.0, "type": "\xe0\xb0')

    seen = []
    with pytest.raises(tele().RunRecordError) as caught:
        for record in tele().iter_run(path):
            seen.append(record)
    assert caught.value.unterminated is True
    assert [r["type"] for r in seen] == ["a"]


# ------------------------------------------------- what our module does better


def test_a_nan_field_is_refused_instead_of_written_as_invalid_json(tmp_path: Path) -> None:
    """JSON has no NaN. The old log wrote one, and every other reader chokes on it."""
    t = log(tmp_path, session_id="nan")
    try:
        with pytest.raises(TypeError) as caught:
            t.event("timing", ms=float("nan"))
        assert "ms" in str(caught.value)
        with pytest.raises(TypeError):
            t.event("timing", ms=float("inf"))
        assert t.path.read_text(encoding="utf-8") == "", "nothing was written"
    finally:
        t.close()


def test_a_field_nobody_described_is_refused_with_its_name(tmp_path: Path) -> None:
    """It used to be stringified: a log line reading '<Thing object at 0x7f...>'.

    A person reading that learns nothing, and nobody notices it happening.
    """

    class Thing:
        pass

    t = log(tmp_path, session_id="thing")
    try:
        with pytest.raises(TypeError) as caught:
            t.event("turn", thing=Thing())
        assert "thing" in str(caught.value)
        assert t.path.read_text(encoding="utf-8") == ""

        t.event("turn", turn=1)  # a refused record does not poison the file
    finally:
        t.close()
    assert [r["turn"] for r in tele().read_run(t.path)] == [1]


def test_the_record_that_was_refused_does_not_half_land(tmp_path: Path) -> None:
    t = log(tmp_path, session_id="half")
    try:
        t.event("a", n=1)
        with pytest.raises(TypeError):
            t.event("b", bad=object())
        t.event("c", n=2)
    finally:
        t.close()
    assert [r["type"] for r in tele().read_run(t.path)] == ["a", "c"]


def test_a_time_that_is_not_a_number_is_refused_when_read(tmp_path: Path) -> None:
    """The reader checked `type` and never `t`, so this used to reach the replay."""
    path = tmp_path / "badt.jsonl"
    path.write_bytes(b'{"t": "zero", "type": "a"}\n')
    with pytest.raises(tele().RunRecordError) as caught:
        tele().read_run(path)
    assert "'t'" in str(caught.value)
    assert caught.value.unterminated is False


def test_the_log_times_against_anything_with_now(tmp_path: Path) -> None:
    """The log used to import the session clock; now any clock that says now() fits."""

    class Fixed:
        def now(self) -> float:
            return 0.5

    t = tele().Telemetry(tmp_path, Fixed(), session_id="clock")
    try:
        t.event("a")
    finally:
        t.close()
    (record,) = tele().read_run(t.path)
    assert record["t"] == 0.5


def test_a_clock_that_says_something_that_is_not_a_time_is_refused(tmp_path: Path) -> None:
    """The writer checks the schema too, so a bad clock is named where it happens."""

    class Wrong:
        def now(self) -> Any:
            return "half past"

    t = tele().Telemetry(tmp_path, Wrong(), session_id="badclock")
    try:
        with pytest.raises(TypeError) as caught:
            t.event("turn")
        assert "'t'" in str(caught.value)
        assert t.path.read_text(encoding="utf-8") == ""
    finally:
        t.close()


def test_a_line_that_is_json_but_not_an_object_is_refused(tmp_path: Path) -> None:
    """`[1, 2]` parses, and is not a record: the reader says which line."""
    path = tmp_path / "list.jsonl"
    path.write_bytes(b"[1, 2]\n")
    with pytest.raises(tele().RunRecordError) as caught:
        tele().read_run(path)
    assert "expected an event object" in str(caught.value)
    assert caught.value.unterminated is False
