"""`drishti live --script` is the dry run: it plans, it never acts."""

from __future__ import annotations

import pytest

from drishti.cli import main


def test_a_dry_run_plans_the_tasks_and_says_it_did_not_execute(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["live", "--script", "open chrome and search for the weather"]) == 0
    out = capsys.readouterr().out
    assert "[pill] confirm: Got it. open chrome and search for the weather" in out
    assert "[pill] plan:" in out
    assert "would screen: open chrome" in out
    assert "nothing was executed" in out


def test_the_dry_run_shows_the_transcript_before_the_plan(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["live", "--script", "open chrome and search for the weather"]) == 0
    out = capsys.readouterr().out
    assert out.index("[pill] confirm:") < out.index("[pill] plan:")


def test_without_a_script_it_asks_rather_than_guessing(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["live"]) == 2
    assert "--script" in capsys.readouterr().out
