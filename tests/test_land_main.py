"""The push guard refuses while ci on main is running, and says why.

It exists because discipline did not hold twice in one night: two pushes landed on top of a
running gate, and each one added a duplicate run to the number this project is trying to
bring down. A rule that is only written down is not a rule.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import land_main  # noqa: E402


@pytest.fixture()
def token_file(tmp_path: Path) -> Path:
    path = tmp_path / "token"
    path.write_text("t\n", encoding="utf-8")
    return path


@pytest.mark.parametrize("status", ["in_progress", "queued", "pending", "requested", "waiting"])
def test_it_refuses_while_ci_on_main_is_running(
    monkeypatch: pytest.MonkeyPatch, token_file: Path, status: str, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(land_main, "ci_on_main", lambda repo, token: (status, "abc1234", 7))
    monkeypatch.setattr(land_main.subprocess, "call", lambda *a, **k: pytest.fail("it pushed while ci was running"))
    assert land_main.main(["--token-file", str(token_file)]) == 2
    assert "refusing" in capsys.readouterr().err


def test_it_pushes_once_ci_has_finished(monkeypatch: pytest.MonkeyPatch, token_file: Path) -> None:
    monkeypatch.setattr(land_main, "ci_on_main", lambda repo, token: ("completed", "abc1234", 7))
    called: list[list[str]] = []
    monkeypatch.setattr(land_main.subprocess, "call", lambda argv: called.append(argv) or 0)
    assert land_main.main(["--token-file", str(token_file)]) == 0
    assert called and called[0][-1] == "HEAD:main"


def test_a_dry_run_says_what_it_would_do_and_pushes_nothing(monkeypatch: pytest.MonkeyPatch, token_file: Path) -> None:
    monkeypatch.setattr(land_main, "ci_on_main", lambda repo, token: ("completed", "abc1234", 7))
    monkeypatch.setattr(land_main.subprocess, "call", lambda *a, **k: pytest.fail("a dry run pushed"))
    assert land_main.main(["--token-file", str(token_file), "--dry-run"]) == 0
