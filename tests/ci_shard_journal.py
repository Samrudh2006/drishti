"""Write pytest outcomes as they happen, not only when the session survives."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest

_SEQUENCE = 0


def record(event: str, **facts: Any) -> None:
    global _SEQUENCE
    path = os.environ.get("DRISHTI_SHARD_JOURNAL")
    if not path:
        raise RuntimeError("the shard journal requires its supervisor")
    _SEQUENCE += 1
    with Path(path).open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({"sequence": _SEQUENCE, "pid": os.getpid(), "event": event, **facts}) + "\n")
        stream.flush()


def pytest_collection_finish(session: pytest.Session) -> None:
    record("collected", nodeids=[item.nodeid for item in session.items])


def pytest_collectreport(report: pytest.CollectReport) -> None:
    if not report.passed:
        record("collection_issue", nodeid=report.nodeid, outcome=report.outcome, detail=str(report.longrepr))


def pytest_runtest_logstart(nodeid: str, location: tuple[str, int | None, str]) -> None:
    record("start", nodeid=nodeid)


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    expected = getattr(report, "wasxfail", None)
    record("phase", nodeid=report.nodeid, phase=report.when, outcome=report.outcome,
           duration=report.duration, expected=expected, detail=None if report.passed else str(report.longrepr))
    if report.failed:
        # Bypass test capture; this line remains in the runner log even if a later
        # test crashes and the artifact step cannot upload the full traceback.
        print(f"SHARD TEST FAILED ({report.when}): {report.nodeid}", file=sys.__stderr__, flush=True)


def pytest_internalerror(excrepr: Any) -> None:
    record("internal_error", detail=str(excrepr))
