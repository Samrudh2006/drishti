"""The push guard refuses only over a completed red head, and says why.

The rule was once "never push while ci on main is running". It cost more than it saved: a
pending run is superseded by the push, so waiting for it bought nothing, and four docs pushes
in one hour held every landing window behind runs whose verdicts nobody could act on.

The rule now: a pending, queued or in-progress run does not block; a run that has completed
red on the current head does, unless this push says how it fixes that red. A rule that is only
written down is not a rule, so both directions are asserted here - the push that a running run
must not stop, and the refusal that a red head must still get.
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


def _ci(monkeypatch: pytest.MonkeyPatch, status: str, conclusion: str) -> None:
    """Stand in for ci and for the two questions that read this repository's own state.

    `stale_base` and `strangers_being_pushed` shell out to git, so without these a test
    about the guard would fail whenever the working tree is not a branch on top of
    origin/main - which is every time the gate is run on a branch being landed.
    """
    monkeypatch.setattr(land_main, "ci_on_main", lambda repo, token: (status, "abc1234", 7, conclusion))
    monkeypatch.setattr(land_main, "stale_base", lambda: "")
    monkeypatch.setattr(land_main, "strangers_being_pushed", lambda: [])


@pytest.mark.parametrize("status", ["in_progress", "queued", "pending", "requested", "waiting"])
def test_a_run_still_working_does_not_hold_the_push(
    monkeypatch: pytest.MonkeyPatch, token_file: Path, status: str, capsys: pytest.CaptureFixture[str]
) -> None:
    _ci(monkeypatch, status, "")
    called: list[list[str]] = []
    monkeypatch.setattr(land_main.subprocess, "call", lambda argv: called.append(argv) or 0)
    assert land_main.main(["--token-file", str(token_file)]) == 0
    assert called and called[0][-1] == "HEAD:main"
    out = capsys.readouterr()
    assert "supersedes" in out.out
    assert "refusing" not in out.err


def test_a_completed_red_head_refuses_without_a_reason(
    monkeypatch: pytest.MonkeyPatch, token_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _ci(monkeypatch, "completed", "failure")
    monkeypatch.setattr(land_main.subprocess, "call", lambda *a, **k: pytest.fail("it pushed over a red head"))
    assert land_main.main(["--token-file", str(token_file)]) == 2
    err = capsys.readouterr().err
    assert "refusing" in err
    assert "abc1234" in err


def test_a_red_head_pushes_when_the_push_says_how_it_fixes_it(
    monkeypatch: pytest.MonkeyPatch, token_file: Path
) -> None:
    _ci(monkeypatch, "completed", "failure")
    called: list[list[str]] = []
    monkeypatch.setattr(land_main.subprocess, "call", lambda argv: called.append(argv) or 0)
    assert land_main.main(["--token-file", str(token_file), "--fixing-red", "the rust job's lint"]) == 0
    assert called and called[0][-1] == "HEAD:main"


def test_a_green_head_pushes(monkeypatch: pytest.MonkeyPatch, token_file: Path) -> None:
    _ci(monkeypatch, "completed", "success")
    called: list[list[str]] = []
    monkeypatch.setattr(land_main.subprocess, "call", lambda argv: called.append(argv) or 0)
    assert land_main.main(["--token-file", str(token_file)]) == 0
    assert called and called[0][-1] == "HEAD:main"


def test_a_dry_run_says_what_it_would_do_and_pushes_nothing(
    monkeypatch: pytest.MonkeyPatch, token_file: Path
) -> None:
    _ci(monkeypatch, "completed", "success")
    monkeypatch.setattr(land_main.subprocess, "call", lambda *a, **k: pytest.fail("a dry run pushed"))
    assert land_main.main(["--token-file", str(token_file), "--dry-run"]) == 0
