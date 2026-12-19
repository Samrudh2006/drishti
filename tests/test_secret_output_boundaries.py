"""Check bytes actually written to stdout, stderr, telemetry and the journal."""

from __future__ import annotations

from pathlib import Path

import pytest

from drishti.clock import SessionClock
from drishti.engine.adapter import _trace
from drishti.engine.tasks import TaskStore
from drishti.server.session import log
from drishti.telemetry import Telemetry

KEY = "mock-provider-key-not-a-real-credential"


def test_fake_key_never_reaches_brain_and_server_console(monkeypatch, capsys) -> None:
    monkeypatch.setenv("DRISHTI_TEST_API_KEY", KEY)
    _trace(f"provider said {KEY} but retry stays visible")
    log(f"gateway echoed {KEY} but event stays visible")
    out, err = capsys.readouterr()
    assert KEY not in out + err
    assert "[redacted] but retry stays visible" in out
    assert "[redacted] but event stays visible" in err


def test_fake_key_never_reaches_jsonl(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("DRISHTI_TEST_API_KEY", KEY)
    telemetry = Telemetry(tmp_path, SessionClock(), session_id="proof")
    opaque = "dummy-unregistered-value"
    telemetry.event("decision", detail=[{"body": f"echoed {KEY}", "password": opaque}])
    telemetry.close()
    assert telemetry.path is not None
    raw = telemetry.path.read_text(encoding="utf-8")
    assert KEY not in raw and opaque not in raw
    assert "echoed [redacted]" in raw



def test_fake_key_never_reaches_persisted_journal(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("DRISHTI_TEST_API_KEY", KEY)
    path = tmp_path / "tasks.json"
    journal = TaskStore(path)
    task = journal.add(f"Task carrying {KEY}", activate=True)
    journal.note(f"note carrying {KEY}", task.id)
    journal.log("audit", f"outcome carrying {KEY}", task.id)
    raw = path.read_text(encoding="utf-8")
    assert KEY not in raw
    assert TaskStore(path).history[-1] == ("audit", "outcome carrying [redacted]", task.id)
