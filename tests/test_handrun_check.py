"""The pre-hand-run check: what it says, and what it refuses to claim.

On this box the Windows half cannot be answered, so it must come back ASSUMED -
never as passing. A check that quietly counts an unanswerable piece as ready is
how a hand-run fails in front of the person doing it.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def load() -> Any:
    spec = importlib.util.spec_from_file_location("handrun_check", ROOT / "scripts" / "handrun_check.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    # dataclasses resolve their module through sys.modules while the class is
    # built, so it has to be registered before the module runs.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_the_windows_pieces_are_never_reported_as_proved_on_this_box() -> None:
    module = load()
    if sys.platform == "win32":  # pragma: no cover - this suite runs on Linux
        return
    checks, _verdict = module.run({"OPENROUTER_API_KEY": "k", "OPENAI_API_KEY": "k"})
    windows_pieces = [
        check for check in checks if check.name in {"screen capture", "element tree (UIA)", "listening pill"}
    ]
    assert windows_pieces, checks
    assert all(check.state == module.ASSUMED for check in windows_pieces), windows_pieces


def test_missing_keys_are_missing_and_the_verdict_names_them() -> None:
    module = load()
    checks, verdict = module.run({})
    missing = {check.name for check in checks if check.state == module.MISSING}
    assert {"model key", "speech key"} <= missing, missing
    assert "model key" in verdict and "speech key" in verdict, verdict


def test_with_keys_set_the_verdict_says_what_is_only_assumed() -> None:
    module = load()
    checks, verdict = module.run({"OPENROUTER_API_KEY": "k", "OPENAI_API_KEY": "k"})
    missing = [check.name for check in checks if check.state == module.MISSING]
    assert missing == [], missing
    if sys.platform != "win32":
        assert "assumed until a Windows machine runs this" in verdict, verdict


def test_ci_mode_does_not_fail_on_a_key_nobody_set_here(monkeypatch: Any) -> None:
    module = load()
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert module.main(["--ci"]) == 0
    assert module.main([]) == 1


def test_every_check_prints_a_line_with_its_state() -> None:
    module = load()
    checks, _ = module.run({"OPENROUTER_API_KEY": "k", "OPENAI_API_KEY": "k"})
    lines = [check.line() for check in checks]
    assert all(line[:4] in {"ok  ", "?   ", "MISS"} for line in lines), lines
