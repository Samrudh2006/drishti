"""The same scripted session through the vendored loop and ours, compared.

This is the parity check the rewrite rule asks for: not "our parser agrees with
theirs" but "a whole turn does the same thing". A fake provider streams a fixed
script, a fake frame ring hands out frames, and a recording sink says what was
actually executed. The same script then runs through our loop, and the two ordered
lists of executed actions must match.

The fakes are honest: they are the smallest implementations of the vendored
protocols that a turn needs, and nothing in them decides anything the brain would
have decided.
"""

from __future__ import annotations

import asyncio
import io
from dataclasses import dataclass, field
from typing import Any

import pytest
from PIL import Image

from drishti.engine.decide import Decision, parse
from drishti.engine.gate import Frame as OurFrame
from drishti.engine.loop import EngineLoop, Outcome

vendored_brain = pytest.importorskip("vendored.brain.loop")
from vendored.act.events import HeldState  # noqa: E402
from vendored.act.executor import ExecResult  # noqa: E402
from vendored.clock import SessionClock  # noqa: E402
from drishti.engine.safety import SafetyGate  # noqa: E402
from vendored.safety.killswitch import KillSwitch  # noqa: E402
from drishti.engine.tasks import TaskStore  # noqa: E402
from drishti.engine.types import Frame as VendoredFrame  # noqa: E402

Brain = vendored_brain.Brain
BrainConfig = vendored_brain.BrainConfig


def jpeg() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (320, 200), (30, 30, 30)).save(buffer, format="JPEG")
    return buffer.getvalue()


JPEG = jpeg()


def vendored_frame(seq: int = 1) -> VendoredFrame:
    return VendoredFrame(
        jpeg=JPEG,
        width=320,
        height=200,
        t=0.0,
        seq=seq,
        changed=True,
        meta={"windows": 1, "changed_rect": [0, 0, 320, 200]},
    )


class Ring:
    """The four methods the vendored loop asks a frame source for."""

    def __init__(self) -> None:
        self.frames = [vendored_frame(index) for index in range(1, 8)]

    async def wait_first(self, timeout: float = 5.0) -> VendoredFrame:
        return self.frames[0]

    async def wait_change_after(self, t: float, timeout: float, client_t: float | None = None) -> VendoredFrame:
        return self.frames[0]

    def latest(self, n: int = 1) -> list[VendoredFrame]:
        return self.frames[:n]

    def newest(self) -> VendoredFrame:
        return self.frames[0]


class Sink:
    """A command sink that records what it was asked to run."""

    def __init__(self) -> None:
        self.held = HeldState()
        self.killswitch = KillSwitch()
        self.seen: list[str] = []

    async def execute(self, cmd: Any, frame: Any = None) -> ExecResult:
        self.seen.append(cmd.summary())
        return ExecResult(command=cmd)

    def release_all(self) -> list[Any]:
        return []


class Provider:
    """A provider that streams a fixed script, one turn per call."""

    name = "fake:scripted"
    supports_images = True
    supports_audio_in = False

    def __init__(self, turns: list[list[str]]) -> None:
        self.turns = [list(turn) for turn in turns]
        self.calls = 0

    def stream(self, messages: Any, *, images: Any = (), tools: Any = (), max_tokens: int = 800) -> Any:
        async def gen() -> Any:
            self.calls += 1
            lines = self.turns.pop(0) if self.turns else ['done "finished"']
            for line in lines:
                yield line + "\n"

        return gen()


def run_vendored(turns: list[list[str]], task: str = "do the thing") -> tuple[str, list[str]]:
    sink = Sink()
    brain = Brain(
        provider=Provider(turns),
        decider=None,
        ring=Ring(),
        executor=sink,
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        config=BrainConfig(dry_run=False, verify_done=False, max_turns=max(2, len(turns)), early_done_threshold=None),
        printer=lambda message: None,
    )
    result = asyncio.run(brain.run(task))
    return result.status, sink.seen


@dataclass
class OurFrames:
    frames: list[OurFrame] = field(
        default_factory=lambda: [OurFrame(width=320, height=200, meta={"windows": 1, "changed_rect": [0, 0, 320, 200]})]
    )

    def newest(self) -> OurFrame:
        return self.frames[0]


def run_ours(turns: list[list[str]], task: str = "do the thing") -> tuple[str, list[str]]:
    script = [list(turn) for turn in turns]
    executed: list[str] = []

    def decide(frame: OurFrame, task_text: str, said: Any, turn: Any = None) -> list[Any]:
        lines = script.pop(0) if script else ['done "finished"']
        return [parsed for parsed in (parse(line) for line in lines) if parsed is not None]

    def execute(decision: Decision) -> Outcome:
        executed.append(decision.summary())
        return Outcome(True, verified=True)

    engine = EngineLoop(capture=OurFrames(), decide=decide, execute=execute, max_steps=max(2, len(turns)))
    run = engine.run(task)
    return ("done" if run.finished else run.stopped), executed


def mutating(actions: list[str]) -> list[str]:
    """The actions that change the screen, in order, without the closing lines.

    The vendored loop sends `done` and `say` to the executor as commands; ours ends
    the turn on `done` and keeps `say` for the user. That difference is deliberate
    and is asserted separately, so it is removed here before comparing.
    """
    return [action for action in actions if not action.startswith(("done", "say", "note"))]


# -- the parity -------------------------------------------------------------


def test_a_turn_of_actions_runs_the_same_in_both_loops() -> None:
    turns = [["click 10 20", "press ctrl+s", 'type "hello"', 'done "saved it"']]
    theirs_status, theirs = run_vendored(turns)
    ours_status, ours = run_ours(turns)
    assert theirs_status == "done" and ours_status == "done"
    assert mutating(ours) == mutating(theirs) == ["click 10 20", "press ctrl+s", 'type "hello"']


def test_both_loops_handle_two_turns_the_same_way() -> None:
    turns = [["click 10 20"], ["press return", 'done "sent"']]
    theirs_status, theirs = run_vendored(turns)
    ours_status, ours = run_ours(turns)
    assert theirs_status == "done" and ours_status == "done"
    assert mutating(ours) == mutating(theirs) == ["click 10 20", "press return"]


def test_both_loops_stop_at_the_same_place_when_the_turn_never_ends() -> None:
    turns = [["click 10 20"], ["click 11 21"], ["click 12 22"]]
    theirs_status, theirs = run_vendored(turns)
    ours_status, ours = run_ours(turns)
    # The vendored loop runs out of turns; ours runs out of steps. Both stop after
    # executing the actions they were given, in the same order.
    assert theirs_status != "done" and ours_status != "done"
    assert mutating(ours) == mutating(theirs)


# -- the differences we keep, asserted so they cannot drift -----------------


def test_ours_ends_the_turn_on_done_and_theirs_sends_it_to_the_sink() -> None:
    turns = [["click 10 20", 'done "saved it"']]
    _, theirs = run_vendored(turns)
    _, ours = run_ours(turns)
    assert theirs[-1].startswith("done")
    assert not any(action.startswith("done") for action in ours)
    assert "done" not in [action.split()[0] for action in ours]


def test_ours_keeps_say_for_the_user_and_theirs_executes_it() -> None:
    turns = [['say "on it"', "click 10 20", 'done "ok"']]
    _, theirs = run_vendored(turns)
    _, ours = run_ours(turns)
    assert any(action.startswith("say") for action in theirs)
    assert not any(action.startswith("say") for action in ours)
    assert mutating(ours) == mutating(theirs)
