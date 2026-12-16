"""Our core loop: budget, stop conditions, verification, and a scripted session."""

from __future__ import annotations

from typing import Any

from drishti.engine.decide import parse
from drishti.engine.gate import Frame
from drishti.engine.loop import EngineLoop, Outcome, Run


class Frames:
    """A capture that hands out frames in order, then repeats the last one."""

    def __init__(self, frames: list[Frame]) -> None:
        self.frames = frames
        self.index = 0

    def newest(self) -> Frame | None:
        if not self.frames:
            return None
        frame = self.frames[min(self.index, len(self.frames) - 1)]
        self.index += 1
        return frame


def changed() -> Frame:
    return Frame(width=1000, height=800, meta={"windows": 3, "changed_rect": [0, 0, 900, 700]})


def quiet() -> Frame:
    return Frame(width=1000, height=800, meta={"windows": 3, "changed_rect": []})


def decision(line: str):  # type: ignore[no-untyped-def]
    parsed = parse(line)
    assert parsed is not None
    return parsed


def loop(script, *, frames=None, verify=True, max_steps=10, max_refusals=3):  # type: ignore[no-untyped-def]
    """A loop whose decider reads one scripted turn after another."""
    turns = list(script)
    executed: list[str] = []

    def decide(frame: Frame, task: str, said, turn: Any = None) -> list:  # type: ignore[no-untyped-def]
        return turns.pop(0) if turns else [decision('done "finished"')]

    def execute(item) -> Outcome:  # type: ignore[no-untyped-def]
        executed.append(item.summary())
        return Outcome(True, verified=verify)

    engine = EngineLoop(
        capture=Frames(frames if frames is not None else [changed()] * 20),
        decide=decide,
        execute=execute,
        max_steps=max_steps,
        max_refusals=max_refusals,
    )
    return engine, executed


# -- a whole turn -----------------------------------------------------------


def test_a_turn_runs_its_steps_and_stops_on_done() -> None:
    engine, executed = loop([[decision("click #12"), decision('done "sent the form"')]])
    run = engine.run("send the form")
    assert run.finished
    assert run.steps[0].summary == "click #12"
    assert run.steps[0].counts
    assert run.done_summary == "sent the form"
    assert executed == ["click #12"]


def test_a_step_that_was_not_verified_does_not_count() -> None:
    engine, _ = loop([[decision("click #12")]], verify=False)
    run = engine.run("send the form")
    assert not run.finished
    assert run.stopped == "step failed"
    assert run.verified_steps == 0
    assert "[unverified]" in run.render()


def test_the_loop_stops_on_a_failed_step_instead_of_going_on() -> None:
    calls: list[str] = []

    def execute(item) -> Outcome:  # type: ignore[no-untyped-def]
        calls.append(item.summary())
        return Outcome(False, detail="the button was not there")

    engine = EngineLoop(
        capture=Frames([changed()] * 5),
        decide=lambda frame, task, said, turn=None: [decision("click #12"), decision("click #13")],
        execute=execute,
    )
    run = engine.run("send")
    assert run.stopped == "step failed"
    assert calls == ["click #12"]
    assert "the button was not there" in run.render()


def test_the_budget_stops_a_run_that_never_finishes() -> None:
    engine, _ = loop([[decision("move 10 10")]] * 20, max_steps=3)
    run = engine.run("wander")
    assert run.stopped == "budget"
    assert len(run.steps) == 3


def test_too_many_refusals_stops_the_run() -> None:
    refusals = [parse("click #99", elements={12}) for _ in range(5)]
    engine, executed = loop([refusals], max_refusals=2)
    run = engine.run("click the ghost")
    assert run.stopped == "too many refusals"
    assert executed == []


def test_a_single_refusal_is_recorded_and_the_turn_goes_on() -> None:
    engine, executed = loop([[parse("click #99", elements={12}), decision("click #12"), decision('done "ok"')]])
    run = engine.run("do it")
    assert run.finished
    assert run.steps[0].ok is False and "not in the table" in run.steps[0].detail
    assert executed == ["click #12"]


def test_an_interrupt_stops_the_turn_and_says_why() -> None:
    engine, _ = loop([[decision("click #12")]] * 5)
    engine.interrupt("the user moved the mouse")
    run = engine.run("send")
    assert run.stopped == "interrupted (the user moved the mouse)"
    assert run.steps == []


def test_no_frame_is_reported_rather_than_guessed_at() -> None:
    engine, _ = loop([], frames=[])
    run = engine.run("send")
    assert run.stopped == "no frame"


def test_nothing_to_do_ends_the_turn_cleanly() -> None:
    engine, _ = loop([[]])
    run = engine.run("send")
    assert run.stopped == "nothing to do"


# -- the gate inside the loop ----------------------------------------------


def test_an_unchanged_frame_does_not_ask_for_a_decision() -> None:
    asked: list[Frame] = []

    def decide(frame: Frame, task: str, said, turn: Any = None) -> list:  # type: ignore[no-untyped-def]
        asked.append(frame)
        return [decision('done "nothing to change"')]

    frames = [quiet(), quiet(), quiet(), changed()]
    engine = EngineLoop(capture=Frames(frames), decide=decide, execute=lambda item: Outcome(True, True))
    run = engine.run("wait for it")
    assert len(asked) == 1, "only the frame that changed was decided on"
    # The turn was only `done`, so nothing was ever sent: that is a failure now,
    # not a finished run, and the point of this test is the frame count above.
    assert not run.finished
    assert run.stopped == "done with nothing sent"


def test_say_and_note_are_kept_and_not_executed() -> None:
    engine, executed = loop(
        [[decision('say "opening the form"'), decision('note "checked twice"'), decision('done "ok"')]]
    )
    run = engine.run("send")
    assert run.said == ["opening the form", "checked twice"]
    assert executed == []
    assert run.finished


def test_the_render_lists_every_step_with_its_state() -> None:
    engine, _ = loop([[decision("click #12"), decision("press ctrl+s"), decision('done "saved"')]])
    said = engine.run("save the file").render()
    assert said.startswith("save the file: done")
    assert "1. click #12 [ok]" in said
    assert "2. press ctrl+s [ok]" in said
    assert said.endswith("done: saved")


def test_a_run_with_no_steps_is_not_a_finished_run() -> None:
    assert not Run(task="x").finished
