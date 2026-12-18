"""A planned line is written down as planned, in the journal's own word.

A dry run never posts input, so its lines carry `planned` on the result. The sink used to
drop them entirely - `tests/test_undo.py::test_a_dry_run_is_not_written_down` held that -
which left a scripted run with an empty journal: a run the person cannot read afterwards,
which is the one thing the file exists to prevent. It also meant the only place a scripted
run appeared was the pill, going through the motions of the real thing.

What these hold:

* a planned line is in the journal, with `planned: true`, `sent: false`, and the word
  "planned" in its detail, so nothing about it has to be guessed from a missing line;
* a line that really went out is unchanged: `sent: true`, and no `planned` key at all, so
  a journal written by an older build reads the way it always did;
* the chain still verifies with a planned line in it;
* undo passes over a planned line, because there is nothing on the machine to take back.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from drishti.engine import undo as undo_module
from drishti.engine.journal import Journal, records
from drishti.engine.undo import entries, preview


def _run(tmp_path: Path, monkeypatch: Any, *, mode: str) -> list[dict[str, Any]]:
    """One typed line through the vendored engine's sink, and the journal it wrote."""
    from drishti.engine.commands import Command
    from drishti.engine.sink import ClientSink
    from tests.test_sink_ours import FakeSession, frame

    monkeypatch.setenv("DRISHTI_ENGINE", "vendored")
    session = FakeSession(reply={"ok": True, "at": 5.0, "observed": {"text": "hello"}}, mode=mode)
    session.cfg = SimpleNamespace(runs_dir=str(tmp_path))
    sink = ClientSink(session)
    asyncio.run(sink.execute(Command(verb="type", args={"text": "hello"}, raw='type "hello"'), frame()))
    return list(records(tmp_path / "journal.jsonl"))


def test_a_planned_line_is_written_down_as_planned(tmp_path: Path, monkeypatch: Any) -> None:
    rows = _run(tmp_path, monkeypatch, mode="dry-run")

    assert len(rows) == 1, "a dry run left no record of what it would have done"
    assert rows[0]["planned"] is True
    assert rows[0]["sent"] is False
    assert rows[0]["detail"].startswith("planned "), rows[0]["detail"]
    assert "not sent" in rows[0]["detail"]


def test_a_line_that_really_went_out_is_unchanged(tmp_path: Path, monkeypatch: Any) -> None:
    rows = _run(tmp_path, monkeypatch, mode="drive")

    assert len(rows) == 1
    assert "planned" not in rows[0]
    assert rows[0]["sent"] is True
    assert rows[0]["detail"] == "sent type"


def test_the_chain_verifies_with_a_planned_line_in_it(tmp_path: Path, monkeypatch: Any) -> None:
    _run(tmp_path, monkeypatch, mode="dry-run")
    assert Journal(tmp_path / "journal.jsonl").verify() is None


def test_undo_passes_over_a_planned_line(tmp_path: Path, monkeypatch: Any) -> None:
    _run(tmp_path, monkeypatch, mode="dry-run")

    found = entries(records(tmp_path / "journal.jsonl"))
    assert [entry.planned for entry in found] == [True]
    # Nothing on the machine changed, so undo has nothing to take back and must not
    # press anything for it.
    assert [entry for entry in found if undo_module._undoable(entry)] == []
    assert preview(SimpleNamespace(path=tmp_path / "journal.jsonl"), 1) == []
