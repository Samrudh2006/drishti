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
    """With keys set, nothing about the configuration is missing.

    What else can be missing depends on the machine, and that is not a defect: a
    Windows runner has no client binary until install.bat has run, and reporting
    it as missing is the check doing its job. So this asserts the configuration,
    and only off Windows asserts the "assumed" wording - on Windows those pieces
    are answered rather than assumed, or answered as missing.
    """
    module = load()
    checks, verdict = module.run({"OPENROUTER_API_KEY": "k", "OPENAI_API_KEY": "k"})
    missing_keys = [check.name for check in checks if check.state == module.MISSING and "key" in check.name]
    assert missing_keys == [], missing_keys
    if sys.platform != "win32":
        assert "assumed until a Windows machine runs this" in verdict, verdict


def test_ci_mode_does_not_fail_on_a_key_nobody_set_here(monkeypatch: Any) -> None:
    """`--ci` forgives a missing key and nothing else.

    Asserted on the rule with made-up checks rather than on whatever this machine
    happens to have, because on a Windows runner with no client binary installed
    a run is legitimately red for a reason that has nothing to do with keys - and
    that is not the thing this test is about.
    """
    module = load()
    missing_key = [module.Check("model key", module.MISSING, "OPENROUTER_API_KEY is not set")]
    missing_piece = [module.Check("client binary", module.MISSING, "freefall-windows is not on PATH")]
    assert module.exit_code(missing_key, ci=True) == 0
    assert module.exit_code(missing_key, ci=False) == 1
    assert module.exit_code(missing_piece, ci=True) == 1
    assert module.exit_code(missing_piece, ci=False) == 1
    assert module.exit_code([], ci=False) == 0

    # And the same rule as the machine really stands: in CI, a run is red only
    # for something that is not a key.
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    checks, _ = module.run()
    not_keys = [c for c in checks if c.state == module.MISSING and "key" not in c.name]
    assert module.main(["--ci"]) == (1 if not_keys else 0)
    assert module.main([]) == 1


def test_every_check_prints_a_line_with_its_state() -> None:
    module = load()
    checks, _ = module.run({"OPENROUTER_API_KEY": "k", "OPENAI_API_KEY": "k"})
    lines = [check.line() for check in checks]
    assert all(line[:4] in {"ok  ", "?   ", "MISS"} for line in lines), lines
