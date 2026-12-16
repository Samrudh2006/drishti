"""The engine CLI: a scripted scenario in, the loop's own trace out."""

from __future__ import annotations

import json
from pathlib import Path

from drishti.cli import main


def write(tmp_path: Path, payload: dict) -> str:
    path = tmp_path / "scenario.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return str(path)


def test_a_scenario_that_finishes_prints_the_trace(tmp_path: Path, capsys) -> None:  # type: ignore[no-untyped-def]
    scenario = write(tmp_path, {
        "task": "send the form",
        "frames": [{"changed_rect": [0, 0, 900, 700], "windows": 3}],
        "turns": [["click #12", 'done "sent"']],
    })
    assert main(["engine", "--scenario", scenario]) == 0
    said = capsys.readouterr().out
    assert "send the form: done" in said
    assert "1. click #12 [ok]" in said
    assert "executed: 1" in said


def test_a_scenario_that_fails_exits_non_zero(tmp_path: Path, capsys) -> None:  # type: ignore[no-untyped-def]
    scenario = write(tmp_path, {"task": "x", "frames": [{"changed_rect": [0, 0, 900, 700]}],
                                "turns": [["click #12"]], "max_steps": 1})
    assert main(["engine", "--scenario", scenario]) == 1
    assert "budget" in capsys.readouterr().out


def test_a_missing_scenario_is_reported(capsys) -> None:  # type: ignore[no-untyped-def]
    assert main(["engine"]) == 2
    assert "give --scenario" in capsys.readouterr().out


def test_a_broken_scenario_is_reported(tmp_path: Path, capsys) -> None:  # type: ignore[no-untyped-def]
    path = tmp_path / "bad.json"
    path.write_text("{not json", encoding="utf-8")
    assert main(["engine", "--scenario", str(path)]) == 2
    assert "could not read the scenario" in capsys.readouterr().out


def test_an_unchanged_frame_is_skipped_by_the_gate_in_a_scenario(tmp_path: Path, capsys) -> None:  # type: ignore[no-untyped-def]
    scenario = write(tmp_path, {
        "task": "wait",
        "frames": [{"changed_rect": []}, {"changed_rect": []}, {"changed_rect": [0, 0, 900, 700]}],
        # One real line, because a task that says done without sending anything
        # is a failure now; the point here is that unchanged frames are skipped.
        "turns": [['say "checking"', 'done "nothing to change"']],
    })
    assert main(["engine", "--scenario", scenario]) == 0
    assert "nothing to change" in capsys.readouterr().out
