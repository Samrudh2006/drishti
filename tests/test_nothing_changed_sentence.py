"""What the model is told when the screen did not react to its last input.

The cheapest verification there is: say what was measured, in words, and let the model
pick another route. These tests hold the three things that sentence has to do - name
what did not change, forbid the same input again, and refuse to call it success - and
the bound on it, because a model that needs telling twice is a model that will keep
pressing the same dead button.

The last test is the one that matters to a person: a first route that does nothing and
a second that works now finishes, where before the run ended with the model never
having been told anything.
"""

from __future__ import annotations

from typing import Any

from drishti.engine.decide import parse
from drishti.engine.gate import Frame
from drishti.engine.loop import EngineLoop, Outcome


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


def run(script: list[list[Any]], frames: list[Frame], *, max_steps: int = 8) -> tuple[Any, list[str], list[list[Any]]]:
    """A run with a scripted decider that also records what it was told."""
    turns = list(script)
    executed: list[str] = []
    seen: list[list[Any]] = []

    def decide(frame: Frame, task: str, said: Any, turn: Any = None) -> list[Any]:
        seen.append(list(said))
        return turns.pop(0) if turns else [parse('done "finished"')]

    def execute(item: Any) -> Outcome:
        executed.append(item.summary())
        return Outcome(True, verified=True)

    engine = EngineLoop(
        capture=Frames(frames),
        decide=decide,
        execute=execute,
        max_steps=max_steps,
    )
    return engine.run("send the form"), executed, seen


def test_a_screen_that_did_not_react_tells_the_model_in_words() -> None:
    result, executed, seen = run([[parse("click 10 20")]], [changed(), quiet()])
    assert result.told_nothing_changed == 1
    sentence = next(line for line in result.said if "Nothing visibly changed" in line)
    assert "click 10 20" in sentence
    assert "Do not send the same input again" in sentence
    assert "do not treat it as done" in sentence
    assert "Try a different route" in sentence


def test_the_sentence_withholds_what_was_typed() -> None:
    """The sentence is kept in the trace and shown in the pill: a password typed into
    a field that did not react must not come back in it."""
    result, _, _ = run([[parse('type "hunter2"')]], [changed(), quiet()])
    sentence = next(line for line in result.said if "Nothing visibly changed" in line)
    assert "hunter2" not in sentence
    assert "[text withheld]" in sentence


def test_a_screen_that_did_change_says_nothing() -> None:
    result, _, _ = run([[parse("click 10 20")]], [changed(), changed()])
    assert result.told_nothing_changed == 0
    assert not any("Nothing visibly changed" in line for line in result.said)


def test_the_same_input_is_not_sent_twice_after_a_still_screen() -> None:
    """The turn after "nothing changed" may not repeat the line that did nothing."""
    result, executed, _ = run(
        [[parse("click 10 20")], [parse("click 10 20")]],
        [changed(), quiet(), quiet(), quiet()],
    )
    assert executed == ["click 10 20"], executed
    assert result.stopped in ("stuck", "no change in the turn budget"), result.stopped


def test_a_done_written_after_a_still_screen_is_refused() -> None:
    result, _, _ = run(
        [[parse("click 10 20")], [parse('done "sent it"')]],
        [changed(), quiet(), quiet()],
    )
    assert not result.finished
    assert result.unverified_dones >= 1


def test_the_model_is_told_once_and_then_the_run_ends() -> None:
    """A screen that never changes cannot be told about twice: the second telling is
    a model pressing the same dead button, and the run ends saying what happened."""
    result, executed, _ = run(
        [[parse("click 10 20")], [parse("click 300 300")], [parse("click 400 400")]],
        [changed()] + [quiet()] * 6,
    )
    assert result.told_nothing_changed == 1
    assert result.stopped == "no change in the turn budget"
    assert "did not change" in result.detail
    # The second route the model chose did run - a different line is exactly what the
    # sentence asks for - and the third was never asked, because the screen never moved.
    assert executed == ["click 10 20", "click 300 300"], executed


def test_a_second_route_that_works_finishes_the_task() -> None:
    """Before the sentence existed this run ended with the model never asked again."""
    result, executed, _ = run(
        [[parse("click 10 20")], [parse("click 500 400")], [parse('done "sent the form"')]],
        [changed(), quiet(), changed(), changed()],
    )
    assert result.finished, result.stopped
    assert executed == ["click 10 20", "click 500 400"]
    assert result.told_nothing_changed == 1
