"""`drishti live --script` is the dry run: it plans, it never acts."""

from __future__ import annotations

import json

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


def test_check_reports_every_piece_the_loop_needs(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["live", "--check"]) == 0
    out = capsys.readouterr().out
    for name in ("keyboard hold", "microphone", "speech recognition", "listening pill", "element tree", "screen capture"):
        assert name in out


def test_listen_says_what_is_missing_instead_of_crashing(capsys: pytest.CaptureFixture[str]) -> None:
    from drishti.readiness import missing

    if not missing():
        pytest.skip("this machine has every piece, so there is nothing missing to report")
    assert main(["live", "--listen"]) == 1
    out = capsys.readouterr().out
    assert "cannot run here yet" in out
    assert "a dry run needs none of these" in out


def test_readiness_agrees_with_itself() -> None:
    from drishti.readiness import missing, pieces, ready

    assert len(pieces()) == 7
    assert ready() is (len(missing()) == 0)


def test_do_refuses_a_question_instead_of_acting(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["do", "why all this OBS?"]) == 0
    out = capsys.readouterr().out
    assert "question" in out.lower()
    assert "would screen" not in out


def test_do_still_runs_an_instruction(capsys: pytest.CaptureFixture[str]) -> None:
    # This command has no screen runner, so the run reports that and names what does
    # run a screen task; what matters here is that the instruction was not refused as
    # a question.
    main(["do", "open chrome"])
    out = capsys.readouterr().out
    assert "open chrome" in out
    assert "question" not in out.lower()


def test_the_dry_run_prints_the_gate_decision_and_can_write_the_log(tmp_path, capsys: pytest.CaptureFixture[str]) -> None:
    log = tmp_path / "intent.jsonl"
    assert main(["live", "--script", "why all this OBS?", "--log", str(log)]) == 0
    out = capsys.readouterr().out
    assert "[gate] question" in out
    entry = json.loads(log.read_text(encoding="utf-8").strip())
    assert entry["kind"] == "question" and entry["acted"] is False
