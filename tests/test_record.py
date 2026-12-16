"""Record a task once, replay it deterministically."""

from __future__ import annotations

from pathlib import Path

import pytest

from drishti.record import (
    RecordError,
    Recording,
    Selector,
    Step,
    replay,
    steps_from_events,
)


def click(uia: str = "role=button name=Save") -> Step:
    return Step(kind="click", selector=Selector(uia=uia))


def test_a_recording_round_trips_through_json(tmp_path: Path) -> None:
    recording = Recording(name="save-a-file", when=("save file",))
    recording.add(click())
    recording.add(Step(kind="type", selector=Selector(uia="role=edit name=Filename"), value="report.docx"))
    path = recording.save(tmp_path)
    assert path.name == "replay.json"
    loaded = Recording.load(tmp_path)
    assert loaded is not None
    assert [step.kind for step in loaded.steps] == ["click", "type"]
    assert loaded.steps[1].value == "report.docx"


def test_a_click_without_a_selector_is_refused() -> None:
    with pytest.raises(RecordError):
        Step(kind="click").validate()
    with pytest.raises(RecordError):
        Step(kind="teleport", selector=Selector(uia="x")).validate()


def test_points_are_flagged_as_unstable() -> None:
    recording = Recording(name="x")
    recording.add(Step(kind="click", selector=Selector(point=(10, 20))))
    assert recording.uses_points is True
    recording2 = Recording(name="y")
    recording2.add(click())
    assert recording2.uses_points is False


def test_replay_runs_every_step_in_order() -> None:
    recording = Recording(name="save")
    recording.add(click())
    recording.add(Step(kind="type", selector=Selector(uia="role=edit name=Filename"), value="a.docx"))
    seen: list[str] = []
    result = replay(recording, resolve=lambda sel, value: True, execute=lambda step, value: seen.append(f"{step.kind}:{value}"))
    assert result.ok is True
    assert seen == ["click:", "type:a.docx"]


def test_replay_asks_once_for_a_missing_value() -> None:
    recording = Recording(name="save")
    recording.add(Step(kind="type", selector=Selector(uia="role=edit name=Filename")))
    asked: list[str] = []
    result = replay(
        recording,
        resolve=lambda sel, value: True,
        execute=lambda step, value: None,
        ask=lambda question: asked.append(question) or "typed-by-model.docx",
    )
    assert result.ok is True
    assert result.asked == ["typed-by-model.docx"]
    assert "Filename" in asked[0]


def test_replay_asks_when_the_target_is_not_there() -> None:
    recording = Recording(name="save")
    recording.add(click("role=button name=Save"))
    attempts: list[str] = []

    def resolve(selector: Selector, value: str) -> bool:
        attempts.append(value)
        return len(attempts) > 1

    result = replay(recording, resolve=resolve, execute=lambda step, value: None, ask=lambda question: "role=button name=Save as")
    assert result.ok is True
    assert len(attempts) == 2


def test_replay_fails_cleanly_without_a_model() -> None:
    recording = Recording(name="save")
    recording.add(click())
    result = replay(recording, resolve=lambda sel, value: False, execute=lambda step, value: None)
    assert result.ok is False
    assert result.failed_at == 0
    assert "could not find" in result.reason


def test_an_executor_error_stops_at_the_right_step() -> None:
    recording = Recording(name="save")
    recording.add(click())
    recording.add(click("role=button name=Close"))

    def execute(step: Step, value: str) -> None:
        if "Close" in step.selector.uia:
            raise RuntimeError("window gone")

    result = replay(recording, resolve=lambda sel, value: True, execute=execute)
    assert result.ok is False
    assert result.failed_at == 1
    assert "window gone" in result.reason


def test_raw_events_become_steps_and_junk_is_dropped() -> None:
    steps = steps_from_events(
        [
            {"kind": "click", "selector": {"uia": "role=button name=Save"}},
            {"kind": "teleport", "selector": {"uia": "x"}},
            {"kind": "click", "selector": {}},
            {"kind": "type", "selector": {"dom": "#name"}, "value": "Sam"},
        ]
    )
    assert [step.kind for step in steps] == ["click", "type"]
