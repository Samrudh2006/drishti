"""The wiring: a briefing reaches the model, and a stopped run is handed back.

`tests/test_handoff.py` proves the rules. This file proves that the product uses them:
the loop shows the model what a handed-back task knows before its first turn, the
adapter keeps a checkpoint for a run that stopped with something sent, and a
continuation request resumes that task instead of starting a new one.

The desktop is replaced with a fixed reading, so nothing here needs a screen; the real
reading is `tests/test_live_watch_and_handoff_windows.py`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from drishti.engine import adapter as adapter_module
from drishti.engine.adapter import OurBrain, Result
from drishti.engine.decide import parse
from drishti.engine.gate import Frame
from drishti.engine.handoff import Screen, Store
from drishti.engine.loop import EngineLoop, Outcome, Run, Step


class Frames:
    def __init__(self) -> None:
        self.frame = Frame(width=1000, height=800, meta={"windows": 3, "changed_rect": [0, 0, 900, 700]})

    def newest(self) -> Frame:
        return self.frame


class Cfg:
    """The settings a brain reads: where its runs live, and nothing else it needs."""

    def __init__(self, folder: Path) -> None:
        self.runs_dir = str(folder)


def a_brain(folder: Path) -> OurBrain:
    return OurBrain(
        provider=None,
        decider=None,
        ring=None,
        executor=None,
        gate=None,
        clock=None,
        config=Cfg(folder),
    )


def a_run(*lines: str, stopped: str = "interrupted (user input)") -> Run:
    run = Run(task="rename the report and save it", stopped=stopped)
    for index, line in enumerate(lines, start=1):
        run.steps.append(Step(index, line, True, True, "", sent=True, raw=line))
    return run


# ------------------------------------------------------------------- the briefing
def test_the_model_reads_the_briefing_before_its_first_turn() -> None:
    seen: list[list[str]] = []

    def decide(frame: Frame, task: str, said: list[str], turn: Any = None) -> list:
        seen.append(list(said))
        return [parse('done "finished"')]

    engine = EngineLoop(
        capture=Frames(),
        decide=decide,
        execute=lambda item: Outcome(True, verified=True),
        briefing="This task was stopped part-way and the person has handed it back.",
    )
    engine.run("rename the report")
    assert seen
    assert seen[0] == ["This task was stopped part-way and the person has handed it back."]


def test_an_ordinary_run_carries_no_briefing() -> None:
    seen: list[list[str]] = []

    def decide(frame: Frame, task: str, said: list[str], turn: Any = None) -> list:
        seen.append(list(said))
        return [parse('done "finished"')]

    EngineLoop(capture=Frames(), decide=decide, execute=lambda item: Outcome(True, verified=True)).run("open the deck")
    assert seen and seen[0] == []


# -------------------------------------------------------------------- the adapter
def test_a_run_that_stopped_with_something_sent_is_kept_for_a_handoff(tmp_path: Path) -> None:
    brain = a_brain(tmp_path)
    brain._remember_handoff("rename the report", a_run("open report.docx", 'type "final"'))
    kept = Store(tmp_path / "handoff.json").load()
    assert kept is not None
    assert kept.task == "rename the report"
    assert kept.reason == "interrupted (user input)"
    assert [step.line for step in kept.steps] == ["open report.docx", 'type "final"']
    assert all(step.verified for step in kept.steps)


def test_a_run_that_sent_nothing_is_not_kept(tmp_path: Path) -> None:
    brain = a_brain(tmp_path)
    brain._remember_handoff("rename the report", a_run())
    assert Store(tmp_path / "handoff.json").load() is None


def test_a_continuation_resumes_the_stopped_task(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        adapter_module._SessionDesk,
        "screen",
        lambda self: Screen(
            at=500.0, front="report.docx - Word", windows=("report.docx - Word",), field="final", files=()
        ),
    )
    brain = a_brain(tmp_path)
    brain._remember_handoff("rename the report", a_run("open report.docx", 'type "final"'))
    answer = brain._handed_back("continue")
    assert isinstance(answer, tuple)
    task, note = answer
    assert task == "rename the report"
    assert "do not repeat" in note
    assert "open report.docx" in note
    assert any("picking up" in said for said in brain.printed)


def test_a_continuation_on_a_screen_that_moved_says_so_and_does_not_replay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Two readings: the one taken when the run stopped, and the one taken now. The
    # person came forward in Chrome and typed into the field while they had it.
    readings = [
        Screen(at=100.0, front="report.docx - Word", windows=("report.docx - Word",), field="final"),
        Screen(at=500.0, front="Chrome", windows=("Chrome", "report.docx - Word"), field="final and mine"),
    ]
    monkeypatch.setattr(
        adapter_module._SessionDesk,
        "screen",
        lambda self: readings.pop(0) if len(readings) > 1 else readings[0],
    )
    brain = a_brain(tmp_path)
    brain._remember_handoff("rename the report", a_run("open report.docx", 'type "final"'))
    task, note = brain._handed_back("nuvvu continue chey")
    assert task == "rename the report"
    assert "not being replayed" in note
    assert "Chrome" in note
    assert any("deciding again" in said for said in brain.printed)


def test_a_new_task_is_not_swallowed_by_a_pending_handoff(tmp_path: Path) -> None:
    brain = a_brain(tmp_path)
    brain._remember_handoff("rename the report", a_run("open report.docx"))
    assert brain._handed_back("continue the deck") is None
    assert Store(tmp_path / "handoff.json").exists()


def test_no_checkpoint_means_no_resume(tmp_path: Path) -> None:
    brain = a_brain(tmp_path)
    assert brain._handed_back("continue") is None


def test_a_broken_journal_refuses_the_resume_rather_than_repeating_work(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        adapter_module._SessionDesk,
        "screen",
        lambda self: Screen(at=500.0, front="report.docx - Word", windows=("report.docx - Word",)),
    )
    brain = a_brain(tmp_path)
    brain._remember_handoff("rename the report", a_run("open report.docx"))
    (tmp_path / "journal.jsonl").write_text('{"line": "tampered"}\n', encoding="utf-8")
    answer = brain._handed_back("continue")
    assert isinstance(answer, Result)
    assert answer.error and "will not resume on a guess" in answer.error


def test_a_finished_run_forgets_the_handoff(tmp_path: Path) -> None:
    brain = a_brain(tmp_path)
    brain._remember_handoff("rename the report", a_run("open report.docx"))
    assert Store(tmp_path / "handoff.json").exists()
    brain._forget_handoff()
    assert not Store(tmp_path / "handoff.json").exists()
