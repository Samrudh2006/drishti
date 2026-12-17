"""The first line runs while the model is still writing the rest of the reply.

This is the speed claim every screen agent makes, and the one this project's own
default path already keeps: the vendored brain parses command lines out of the
stream while the model is still writing them (`for chunk in stream` in
`brain/loop.py`), and the upstream project this one began as says it in one line -
"the first click runs while the plan is still coming".

Our engine did not. `OurBrain._decide` called `_stream()`, which read the reply to
the end before returning anything, and `EngineLoop.run` then did
`list(self.decide(...))`, which forced the whole reply even if `_decide` had been
lazy. So on the path the Windows runner takes, a three-line plan waited for the
whole reply before the first click went out. Two of our own paths disagreed about
when a line may run, and ours was the slower one.

These tests fail on that code and pass when a line is carried out as soon as it is
complete.
"""

from __future__ import annotations

import asyncio
import io
import threading
import time
from dataclasses import dataclass, field
from typing import Any

import pytest
from PIL import Image

from drishti.engine.decide import Decision, parse
from drishti.engine.gate import Frame as OurFrame
from drishti.engine.loop import EngineLoop, Outcome

vendored_brain = pytest.importorskip("drishti.brain.loop")
from drishti.clock import SessionClock  # noqa: E402
from drishti.engine.adapter import OurBrain  # noqa: E402
from drishti.engine.safety import SafetyGate  # noqa: E402
from drishti.engine.tasks import TaskStore  # noqa: E402
from drishti.killswitch import KillSwitch  # noqa: E402

BrainConfig = vendored_brain.BrainConfig


def jpeg() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (320, 200), (30, 30, 30)).save(buffer, format="JPEG")
    return buffer.getvalue()


JPEG = jpeg()


@dataclass
class Frames:
    """One frame, forever: these tests are about when a line runs, not the screen."""

    frames: list[OurFrame] = field(
        default_factory=lambda: [
            OurFrame(width=320, height=200, meta={"windows": 1, "changed_rect": [0, 0, 320, 200]})
        ]
    )

    def newest(self) -> OurFrame:
        return self.frames[0]

    def latest(self, n: int = 1) -> list[Any]:
        return [self.frames[0]][:n]

    async def wait_first(self, timeout: float = 5.0) -> Any:
        return self.frames[0]


class Ring(Frames):
    """The same frames, with the four methods the brain asks a frame source for."""

    def latest(self, n: int = 1) -> list[Any]:
        return self.frames[:n]


class Sink:
    """The client: records each command, and says when the first one arrived."""

    def __init__(self) -> None:
        self.seen: list[str] = []
        self.first_at: float | None = None
        self.first_arrived = threading.Event()
        self.held = None
        self.killswitch = KillSwitch()

    async def execute(self, cmd: Any, frame: Any = None) -> Any:
        from drishti.act.executor import ExecResult

        if self.first_at is None:
            self.first_at = time.monotonic()
            self.first_arrived.set()
        self.seen.append(cmd.summary())
        return ExecResult(command=cmd)

    def release_all(self) -> list[Any]:
        return []


class SlowReply:
    """A provider that writes line one, then keeps writing only when it is allowed.

    `hold` is the honest question this file asks: the second line is written only
    after the sink has carried the first one out (or after `patience` seconds, so a
    broken engine fails the test instead of hanging it).
    """

    name = "fake:slow"
    supports_images = True
    supports_audio_in = False

    def __init__(self, lines: list[str], *, patience: float = 3.0, gap_s: float = 0.0) -> None:
        self.lines = list(lines)
        self.patience = patience
        self.gap_s = gap_s
        self.sink: Sink | None = None
        self.first_line_ran_before_the_second_was_written: bool | None = None
        self.calls = 0

    def stream(self, messages: Any, *, images: Any = (), tools: Any = (), max_tokens: int = 800) -> Any:
        lines = list(self.lines)

        async def gen() -> Any:
            self.calls += 1
            first = lines.pop(0) if lines else 'done "nothing left"'
            for i in range(0, len(first), 7):
                yield first[i : i + 7]
            yield "\n"
            if not lines:
                return
            if self.sink is not None:
                # The question this test exists for: did the first line run while
                # the reply was still being written?
                got = await asyncio.to_thread(self.sink.first_arrived.wait, self.patience)
                self.first_line_ran_before_the_second_was_written = bool(got)
            if self.gap_s:
                await asyncio.sleep(self.gap_s)
            rest = "\n".join(lines) + "\n"
            for i in range(0, len(rest), 7):
                yield rest[i : i + 7]

        return gen()


def make_brain(provider: Any, sink: Sink) -> OurBrain:
    return OurBrain(
        provider=provider,
        decider=None,
        ring=Ring(),
        executor=sink,
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        config=BrainConfig(
            dry_run=False,
            verify_done=False,
            max_turns=4,
            early_done_threshold=None,
            done_needs_change=False,
        ),
        printer=lambda message: None,
    )


# -- the loop: a decider that hands lines over one at a time -----------------


def test_the_loop_acts_on_a_line_before_the_decider_produces_the_next_one() -> None:
    """Lazy or not, this is the whole question: who waits for whom.

    A decider that yields one line, then records that it was asked for the next,
    then yields another. If the loop drains the decider first, the second line is
    produced before the first is carried out, and the order below is wrong.
    """
    order: list[str] = []

    def decide(frame: Any, task: str, said: Any, turn: Any = None) -> Any:
        order.append("line 1 written")
        yield parse("click 10 20")
        order.append("line 2 written")
        yield parse('done "clicked"')

    def execute(decision: Decision) -> Outcome:
        order.append(f"ran {decision.verb}")
        return Outcome(True, True)

    engine = EngineLoop(capture=Frames(), decide=decide, execute=execute, max_steps=2)
    run = engine.run("click the thing")

    assert order[:3] == ["line 1 written", "ran click", "line 2 written"], (
        "the loop waited for the whole reply before running the first line: " + repr(order)
    )
    assert run.finished, run.render()


# -- the brain: a real provider stream, held open until the first line runs ---


def test_the_brain_sends_the_first_line_while_the_model_is_still_writing() -> None:
    provider = SlowReply(['click 10 20', 'type "hello"', 'done "clicked and typed"'])
    sink = Sink()
    provider.sink = sink
    brain = make_brain(provider, sink)

    result = asyncio.run(brain.run("click and type"))

    assert provider.first_line_ran_before_the_second_was_written is True, (
        "the provider had to wait the full patience for the first line to run: the reply "
        f"was read to the end before anything was carried out (sink saw {sink.seen!r})"
    )
    assert sink.seen[0].startswith("click"), sink.seen
    assert result.status in ("done", "unverified"), result


def test_the_first_action_does_not_wait_for_the_rest_of_the_reply() -> None:
    """The number, in seconds: time from the task to the first line at the client.

    The provider writes line one at once and line two 600 ms later, which is the
    shape of a real plan being written. Reading the reply to the end puts the first
    action at the far side of that gap; acting as the line completes puts it at
    the near side.
    """
    provider = SlowReply(['click 10 20', 'done "clicked"'], gap_s=0.6)
    sink = Sink()
    brain = make_brain(provider, sink)

    started = time.monotonic()
    asyncio.run(brain.run("click the thing"))
    assert sink.first_at is not None, "nothing reached the client at all"
    to_first_action = sink.first_at - started
    print(f"\ntime to first action: {to_first_action * 1000:.0f} ms (reply gap 600 ms)")
    assert to_first_action < 0.4, (
        f"the first action waited {to_first_action * 1000:.0f} ms, which is the whole reply "
        "and not the first line of it"
    )
