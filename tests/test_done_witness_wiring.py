"""THE WIRING TEST: a task whose effect the application confirmed ends `done`.

Every other test of the witness rule asks `_effect_satisfied` or `Outcome.witness` a
question. None of them would notice if `_run` never handed the witness to the done gate -
the decision would be right, the tests green, and the product exactly as it was. That is
the fault this file exists to catch, so it starts at the loop and asserts the TASK's
status, never the helper's answer.

Proved by deletion, both directions:
- delete the witness branch in `EngineLoop._run` and test_a_confirmed_action_ends_the_task_done
  fails, because the run falls back to the unchanged-screen refusal;
- delete the witness construction in `_after_press` and the same test fails, because no
  witness reaches the loop at all.
"""

from __future__ import annotations

from typing import Any

from drishti.engine.decide import parse
from drishti.engine.gate import Frame
from drishti.engine.loop import EngineLoop, Outcome

CONFIRMED = "the control changed afterwards"


class Frames:
    def __init__(self, frames: list[Frame]) -> None:
        self.frames = frames
        self.index = 0

    def newest(self) -> Frame | None:
        if not self.frames:
            return None
        frame = self.frames[min(self.index, len(self.frames) - 1)]
        self.index += 1
        return frame


def frame() -> Frame:
    return Frame(width=1000, height=800, meta={"windows": 3, "changed_rect": [0, 0, 900, 700]})


def decision(line: str) -> Any:
    parsed = parse(line)
    assert parsed is not None
    return parsed


def engine_where(moved: bool | None, turns: list[list[Any]], witness: str) -> EngineLoop:
    """A loop whose one action comes back verified from the control, and a still screen."""
    script = list(turns)

    def decide(frame: Frame, task: str, said: Any, turn: Any = None) -> list[Any]:
        return script.pop(0) if script else [decision('done "pressed it"')]

    def execute(item: Any) -> Outcome:
        if item.verb == "done":
            return Outcome(True, sent=False)
        return Outcome(True, verified=bool(witness), sent=True, witness=witness, detail="sent el_press #1")

    return EngineLoop(
        capture=Frames([frame()] * 40),
        decide=decide,
        execute=execute,
        max_steps=10,
        changed=lambda: moved,
    )


def test_a_confirmed_action_ends_the_task_done() -> None:
    """The screen did not move and the control said it did: the task is done."""
    engine = engine_where(False, [[decision("click 10 20")], [decision('done "pressed it"')]], CONFIRMED)
    run = engine.run("press the button")

    assert run.stopped == "done", f"a confirmed action did not end the task done: {run.stopped} / {run.detail}"
    assert run.done_summary == "pressed it", run.done_summary
    assert CONFIRMED in run.detail, run.detail


def test_the_same_run_without_a_witness_is_still_refused() -> None:
    """THE OTHER DIRECTION, in the same fixture: no witness, no done."""
    engine = engine_where(False, [[decision("click 10 20")], [decision('done "pressed it"')]], "")
    run = engine.run("press the button")

    assert run.stopped != "done", "a done with no evidence at all was accepted"
    assert run.stopped == "done with an unchanged screen", run.stopped


def test_a_witness_does_not_answer_for_a_line_that_failed() -> None:
    """A line that errored clears the witness: the last thing that proved nothing wins."""
    script = [[decision("click 10 20")], [decision("click 30 40")], [decision('done "pressed it"')]]

    def decide(frame: Frame, task: str, said: Any, turn: Any = None) -> list[Any]:
        return script.pop(0) if script else [decision('done "pressed it"')]

    calls: list[int] = []

    def execute(item: Any) -> Outcome:
        if item.verb == "done":
            return Outcome(True, sent=False)
        calls.append(1)
        if len(calls) == 1:
            return Outcome(True, verified=True, sent=True, witness=CONFIRMED, detail="sent el_press #1")
        return Outcome(False, sent=False, detail="the control is gone")

    engine = EngineLoop(
        capture=Frames([frame()] * 40), decide=decide, execute=execute, max_steps=10, changed=lambda: False
    )
    run = engine.run("press the button")

    assert run.stopped != "done", f"a failed line's predecessor answered for the done: {run.detail}"
