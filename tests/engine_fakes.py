"""The fakes a loop test drives: a scripted provider, a recording sink, a ring.

These were written beside the parity file, which compared our loop against the vendored
one. The vendored loop was retired on 24 December and the comparisons went with it; the
fakes stayed, because thirty-odd tests build a real engine on them and the behaviour they
pin is the shipped path. They live here rather than in a test file so that a file that
only wants a sink does not import a module of assertions to get one.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from typing import Any

from PIL import Image

from drishti.act.events import HeldState
from drishti.act.executor import ExecResult
from drishti.brain.loop import BrainConfig
from drishti.capture.ring import FrameRing
from drishti.engine.decide import Decision, parse
from drishti.engine.gate import Frame as OurFrame
from drishti.engine.loop import EngineLoop, Outcome
from drishti.engine.types import Frame
from drishti.killswitch import KillSwitch

__all__ = [
    "BrainConfig",
    "JPEG",
    "OurFrames",
    "Provider",
    "Ring",
    "Sink",
    "frame",
    "mutating",
    "run_ours",
]


def jpeg() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (320, 200), (30, 30, 30)).save(buffer, format="JPEG")
    return buffer.getvalue()


JPEG = jpeg()


def frame(seq: int = 1) -> Frame:
    return Frame(
        jpeg=JPEG,
        width=320,
        height=200,
        t=0.0,
        seq=seq,
        changed=True,
        meta={"windows": 1, "changed_rect": [0, 0, 320, 200]},
    )


class Ring:
    """The four methods the vendored loop asks a frame source for.

    `unchanged_run` and `held_still_at` are the real ring's, borrowed rather than
    restated: the run of frames the client says are the same picture is the fact the
    engines now act on, and a stub that answered it differently would test nothing.
    """

    unchanged_run = FrameRing.unchanged_run
    held_still_at = FrameRing.held_still_at

    def __init__(self) -> None:
        self.frames = [frame(index) for index in range(1, 8)]
        self.unchanged_since: float | None = None
        self.unchanged_until: float | None = None

    async def wait_first(self, timeout: float = 5.0) -> Frame:
        return self.frames[0]

    async def wait_change_after(self, t: float, timeout: float, client_t: float | None = None) -> Frame:
        return self.frames[0]

    def latest(self, n: int = 1) -> list[Frame]:
        return self.frames[:n]

    def newest(self) -> Frame:
        return self.frames[0]


class Sink:
    """A command sink that records what it was asked to run.

    `on_run` is called after each action with the action and the sink, which is how
    these tests stop a loop from the inside the way a user or a refusal does;
    `fails` names one action that comes back with an error.
    """

    def __init__(self, on_run: Any = None, fails: str = "") -> None:
        self.held = HeldState()
        self.killswitch = KillSwitch()
        self.seen: list[str] = []
        self.on_run = on_run
        self.fails = fails

    async def execute(self, cmd: Any, frame: Any = None) -> ExecResult:
        if cmd.summary() == self.fails:
            return ExecResult(command=cmd, error="no_target_app")
        self.seen.append(cmd.summary())
        if self.on_run is not None:
            self.on_run(cmd.summary(), self)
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


@dataclass
class OurFrames:
    frames: list[OurFrame] = field(
        default_factory=lambda: [OurFrame(width=320, height=200, meta={"windows": 1, "changed_rect": [0, 0, 320, 200]})]
    )

    def newest(self) -> OurFrame:
        return self.frames[0]


def run_ours(
    turns: list[list[str]], task: str = "do the thing", *, on_run: Any = None, fails: str = ""
) -> tuple[str, list[str]]:
    script = [list(turn) for turn in turns]
    executed: list[str] = []

    def decide(frame: OurFrame, task_text: str, said: Any, turn: Any = None) -> list[Any]:
        lines = script.pop(0) if script else ['done "finished"']
        return [parsed for parsed in (parse(line) for line in lines) if parsed is not None]

    def execute(decision: Decision) -> Outcome:
        if decision.summary() == fails:
            return Outcome(False, verified=False, detail="no_target_app")
        executed.append(decision.summary())
        if on_run is not None:
            on_run(decision.summary(), engine)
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


