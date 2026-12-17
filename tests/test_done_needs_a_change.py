"""Done is a claim until the screen agrees with it.

The shipped loop refuses a done whose last action changed nothing on screen, then
asks a verifier and treats no verdict as unverified. Ours accepted a done as soon
as any step counted. This is the first half of that port: the frame-change refusal,
with the distinction the shipped version does not spell out but needs - "the screen
did not change" is a refusal, and "nothing could tell whether it changed" is
unverified, never a pass.
"""

from __future__ import annotations

from typing import Any

from drishti.engine.decide import parse
from drishti.engine.gate import Frame
from drishti.engine.loop import EngineLoop, Outcome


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


def engine_with(moved: bool | None, turns: list[list[Any]]) -> tuple[EngineLoop, list[str]]:
    script = list(turns)
    executed: list[str] = []

    def decide(frame: Frame, task: str, said: Any, turn: Any = None) -> list[Any]:
        return script.pop(0) if script else [decision('done "finished"')]

    def execute(item: Any) -> Outcome:
        executed.append(item.summary())
        return Outcome(True, verified=True)

    return (
        EngineLoop(
            capture=Frames([frame()] * 40),
            decide=decide,
            execute=execute,
            max_steps=10,
            changed=lambda: moved,
        ),
        executed,
    )


def test_a_done_with_no_change_on_screen_is_refused() -> None:
    engine, _ = engine_with(False, [[decision("click 10 20")], [decision('done "opened it"')]])
    run = engine.run("open it")
    assert not run.finished, "a done with an unchanged screen was accepted"
    assert run.stopped == "done with an unchanged screen"
    assert "nothing on screen changed" in run.detail
    assert any("screen has not changed" in line for line in run.said), "the refusal was not fed back to the model"


def test_a_done_that_cannot_be_checked_is_unverified_not_a_pass() -> None:
    engine, _ = engine_with(None, [[decision("click 10 20")], [decision('done "opened it"')]])
    run = engine.run("open it")
    assert not run.finished, "an unreadable screen was treated as a change"
    assert run.stopped == "done with an unreadable screen"


def test_a_done_after_a_change_is_accepted() -> None:
    engine, _ = engine_with(True, [[decision("click 10 20")], [decision('done "opened it"')]])
    run = engine.run("open it")
    assert run.finished
    assert run.done_summary == "opened it"


def test_without_a_change_check_the_old_behaviour_stands() -> None:
    """The check runs only when the caller can see the screen: no callable, no claim."""
    turns = [[decision("click 10 20")], [decision('done "opened it"')]]
    script = list(turns)
    engine = EngineLoop(
        capture=Frames([frame()] * 40),
        decide=lambda frame, task, said, turn=None: script.pop(0) if script else [decision('done "finished"')],
        execute=lambda item: Outcome(True, verified=True),
        max_steps=10,
    )
    run = engine.run("open it")
    assert run.finished
