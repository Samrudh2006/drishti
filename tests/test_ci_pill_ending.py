"""The frame's pill shows how a task ended, with the reason."""

from __future__ import annotations

import importlib.util
import threading
from pathlib import Path
from types import SimpleNamespace

from drishti.pill.feed import PillFeed

ROOT = Path(__file__).resolve().parents[1]


def test_an_error_the_session_reports_ends_the_pill_with_its_reason() -> None:
    spec = importlib.util.spec_from_file_location("windows_page_shots_end", ROOT / "scripts" / "ci" / "windows_page_shots.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    pill = object.__new__(module.LivePill)
    pill.feed, pill.window, pill.notes = PillFeed(), None, []
    pill.feed.plan_shown(['type "x"', 'done "typed"'])
    pill.feed.command('type "x"')
    result = SimpleNamespace(
        commands=[], steps=[], plans=[], errors=[{"code": "error", "message": "not sent: nothing reached the client"}]
    )
    stop = threading.Event()
    threading.Timer(0.3, stop.set).start()
    pill.watch(SimpleNamespace(result=result), stop)
    assert pill.feed.model.reason == "not sent: nothing reached the client"
    assert pill.feed.running_step() == ""
    assert all(step.state != "running" for step in pill.feed.model.steps)
