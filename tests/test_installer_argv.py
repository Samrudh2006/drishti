"""The first-run UI can display a command without ever executing shell text."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast

import pytest

from drishti import firstrun
from drishti.readiness import Piece


def test_first_run_refuses_string_before_process_launch(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[object] = []

    def process(argv: object, **options: object) -> SimpleNamespace:
        calls.append(argv)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(firstrun.subprocess, "run", process)
    accepted, _ = firstrun.default_installer(cast(Any, "plain display instructions"))
    assert not calls
    assert not accepted


def test_first_run_launches_fixed_pip_argv_without_a_shell(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[object, object]] = []
    executable = "/example/Program Files/python"
    monkeypatch.setattr(firstrun.sys, "executable", executable)

    def process(argv: object, **options: object) -> SimpleNamespace:
        calls.append((argv, options.get("shell")))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(firstrun.subprocess, "run", process)
    monkeypatch.setattr(firstrun, "pieces", lambda: [Piece("microphone", False, "missing sounddevice")])
    result = firstrun.run(fix=True)
    assert calls == [((executable, "-m", "pip", "install", "-e", ".[voice]"), False)]
    assert result["installed"][0][1] is True
