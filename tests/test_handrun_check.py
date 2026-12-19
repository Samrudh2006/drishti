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
    """A piece this machine cannot answer comes back assumed, and says why.

    Two of these are only a Windows machine's to answer - the element tree it would
    read through UI Automation, and the pill it would open - and on Linux they must
    be assumed rather than quietly counted as ready. Screen capture is the one piece
    of the three this box can sometimes answer: with a display, the X11 route is
    proved, and the check says which route proved it. So the rule the test holds is
    per piece: assumed means it named why it could not be answered, and proved means
    it named the route that answered - a piece is never ready on no evidence.
    """
    module = load()
    if sys.platform == "win32":  # pragma: no cover - this suite runs on Linux
        return
    checks, _verdict = module.run({"OPENROUTER_API_KEY": "k", "OPENAI_API_KEY": "k"})
    by_name = {check.name: check for check in checks}
    windows_only = [by_name[name] for name in ("element tree", "listening pill")]
    assert windows_only, checks
    assert all(check.state == module.ASSUMED for check in windows_only), windows_only
    for check in windows_only:
        assert check.detail, f"{check.name} is assumed and does not say why"

    capture = by_name["screen capture"]
    assert capture.state in (module.ASSUMED, module.PROVED), capture
    assert capture.detail, "screen capture is reported with no evidence either way"
    if capture.state == module.PROVED:
        assert any(route in capture.detail for route in ("X11", "mss", "Wayland", "Windows")), capture.detail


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


def test_ci_mode_reports_and_never_fails(monkeypatch: Any) -> None:
    """`--ci` prints the list and exits 0; the default still fails on anything missing.

    No runner is ready for a hand-run: it has no keys, no microphone, no recogniser and
    no client binary on PATH, because the job that builds one is a different job. A
    check that exits 1 there is red on every run forever, and a permanently red job
    teaches everyone to read past red.
    """
    module = load()
    missing_key = [module.Check("model key", module.MISSING, "OPENROUTER_API_KEY is not set")]
    missing_piece = [module.Check("client binary", module.MISSING, "drishti-client is not on PATH")]
    assert module.exit_code(missing_key, ci=True) == 0
    assert module.exit_code(missing_key, ci=False) == 1
    assert module.exit_code(missing_piece, ci=True) == 0
    assert module.exit_code(missing_piece, ci=False) == 1
    assert module.exit_code([], ci=False) == 0

    # And the same rule as the machine really stands.
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    checks, _ = module.run()
    assert any(check.state == module.MISSING for check in checks), "this machine is ready, so the rest proves nothing"
    assert module.main(["--ci"]) == 0
    assert module.main([]) == 1


def test_every_check_prints_a_line_with_its_state() -> None:
    module = load()
    checks, _ = module.run({"OPENROUTER_API_KEY": "k", "OPENAI_API_KEY": "k"})
    lines = [check.line() for check in checks]
    assert all(line[:4] in {"ok  ", "?   ", "MISS"} for line in lines), lines
