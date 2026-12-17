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


# -- through the brain, with a ring that really hands out new frames ----------


class Advancing:
    """A ring whose newest frame really is new each time it is asked.

    The parity test double hands back the same frame for the whole run, which is why
    it could never exercise a check about change. This one advances its sequence and
    says, in the frame's own meta, whether anything moved.
    """

    def __init__(self, moves: bool) -> None:
        self.moves = moves
        self.seq = 0

    def newest(self):  # noqa: ANN201
        from drishti.engine.types import Frame as VendoredFrame

        self.seq += 1
        return VendoredFrame(
            jpeg=b"",
            width=320,
            height=200,
            t=float(self.seq),
            seq=self.seq,
            changed=self.moves,
            meta={"windows": 1, "changed_rect": [0, 0, 320, 200] if self.moves else []},
        )

    def latest(self, n: int = 1):  # noqa: ANN201
        return [self.newest()]

    async def wait_first(self, timeout: float = 5.0):  # noqa: ANN201
        return self.newest()


def _brain(moves: bool, lines: list[list[str]]):  # noqa: ANN202
    from drishti.clock import SessionClock
    from drishti.engine.adapter import OurBrain
    from drishti.engine.safety import SafetyGate
    from drishti.engine.tasks import TaskStore
    from drishti.killswitch import KillSwitch

    from tests.test_engine_vendored_parity import BrainConfig, Provider, Sink

    brain = OurBrain(
        provider=Provider(lines),
        decider=None,
        ring=Advancing(moves),
        executor=Sink(),
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        config=BrainConfig(dry_run=False, verify_done=False, max_turns=4, early_done_threshold=None),
        printer=lambda message: None,
    )
    brain.config.done_needs_change = True
    return brain


def test_a_done_on_a_still_screen_never_reports_done() -> None:
    import asyncio

    brain = _brain(False, [["click 10 20"], ['done "opened it"']])
    result = asyncio.run(brain.run("open it"))
    assert result.status != "done", f"a still screen finished a task: {result}"


def test_a_done_after_a_change_reports_done() -> None:
    import asyncio

    brain = _brain(True, [["click 10 20"], ['done "opened it"']])
    result = asyncio.run(brain.run("open it"))
    assert result.status == "done", result


class Reacting(Advancing):
    """A ring that is still for a moment and then reacts, like a real app.

    The wait must end on the first changed frame, not sleep out the timeout, and a
    frame that arrived before the action must never count as its reaction.
    """

    def __init__(self, still_polls: int) -> None:
        super().__init__(False)
        self.still_polls = still_polls
        self.polls = 0

    def newest(self):  # noqa: ANN201
        self.polls += 1
        self.moves = self.polls > self.still_polls
        return super().newest()


def test_the_wait_ends_on_the_first_changed_frame() -> None:
    import asyncio
    import time as clock

    from drishti.clock import SessionClock
    from drishti.engine.adapter import OurBrain
    from drishti.engine.safety import SafetyGate
    from drishti.engine.tasks import TaskStore
    from drishti.killswitch import KillSwitch
    from tests.test_engine_vendored_parity import BrainConfig, Provider, Sink

    ring = Reacting(still_polls=4)
    brain = OurBrain(
        provider=Provider([["click 10 20"], ['done "opened it"']]),
        decider=None,
        ring=ring,
        executor=Sink(),
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        config=BrainConfig(dry_run=False, verify_done=False, max_turns=4, early_done_threshold=None),
        printer=lambda message: None,
    )
    brain.config.done_needs_change = True
    brain.config.app_response_timeout_s = 5.0
    started = clock.monotonic()
    result = asyncio.run(brain.run("open it"))
    took = clock.monotonic() - started
    assert result.status == "done", result
    assert took < 2.0, f"the wait slept out the timeout instead of ending on the change: {took:.1f}s"
