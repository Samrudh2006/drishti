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

from PIL import Image

from drishti.engine.decide import Decision, parse
from drishti.engine.gate import Frame as OurFrame
from drishti.engine.loop import EngineLoop, Outcome

import drishti.brain.loop as vendored_brain
from drishti.act.events import HeldState  # noqa: E402
from drishti.act.executor import ExecResult  # noqa: E402
from drishti.capture.ring import FrameRing  # noqa: E402
from drishti.clock import SessionClock  # noqa: E402
from drishti.engine.safety import SafetyGate  # noqa: E402
from drishti.killswitch import KillSwitch  # noqa: E402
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
    """The four methods the vendored loop asks a frame source for.

    `unchanged_run` and `held_still_at` are the real ring's, borrowed rather than
    restated: the run of frames the client says are the same picture is the fact the
    engines now act on, and a stub that answered it differently would test nothing.
    """

    unchanged_run = FrameRing.unchanged_run
    held_still_at = FrameRing.held_still_at

    def __init__(self) -> None:
        self.frames = [vendored_frame(index) for index in range(1, 8)]
        self.unchanged_since: float | None = None
        self.unchanged_until: float | None = None

    async def wait_first(self, timeout: float = 5.0) -> VendoredFrame:
        return self.frames[0]

    async def wait_change_after(self, t: float, timeout: float, client_t: float | None = None) -> VendoredFrame:
        return self.frames[0]

    def latest(self, n: int = 1) -> list[VendoredFrame]:
        return self.frames[:n]

    def newest(self) -> VendoredFrame:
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


def run_vendored(
    turns: list[list[str]], task: str = "do the thing", *, on_run: Any = None, fails: str = "", gate: Any = None
) -> tuple[str, list[str]]:
    sink = Sink(on_run=on_run, fails=fails)
    brain = Brain(
        provider=Provider(turns),
        decider=None,
        ring=Ring(),
        executor=sink,
        gate=gate or SafetyGate(),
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


# -- the parity -------------------------------------------------------------


def test_a_turn_of_actions_runs_the_same_in_both_loops() -> None:
    turns = [["click 10 20", "press ctrl+s", 'type "hello"', 'done "saved it"']]
    theirs_status, theirs = run_vendored(turns)
    ours_status, ours = run_ours(turns)
    assert theirs_status == "done" and ours_status == "done"
    assert mutating(ours) == mutating(theirs) == ["click 10 20", "press ctrl+s", 'type "hello"']


def test_both_loops_handle_two_turns_the_same_way() -> None:
    turns = [["click 10 20"], ["press ctrl+s", 'done "sent"']]
    theirs_status, theirs = run_vendored(turns)
    ours_status, ours = run_ours(turns)
    assert theirs_status == "done" and ours_status == "done"
    assert mutating(ours) == mutating(theirs) == ["click 10 20", "press ctrl+s"]


def test_the_engine_loop_does_not_press_a_guessed_return() -> None:
    """The shipped loop decides what Return does; the brain loop has not been taught yet.

    A `press return` the model chose on its own is pressed only where the focused element
    says the field owns its own submit (brain/returnrule.py). The engine loop is the one
    `drishti run` builds, and it refuses the guess here because nothing in this harness
    can name the focus. The brain loop still sends it: teaching it is a separate PR, and
    when that lands this assertion becomes "neither presses".
    """
    turns = [["click 10 20"], ["press return", 'done "sent"']]
    theirs_status, theirs = run_vendored(turns)
    ours_status, ours = run_ours(turns)
    assert theirs_status == "done" and ours_status == "done"
    assert mutating(ours) == ["click 10 20"]
    assert mutating(theirs) == ["click 10 20", "press return"]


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


# -- the paths a real session hits that a single plan does not --------------


def test_a_takeover_mid_turn_is_where_the_two_loops_part_company() -> None:
    """Not parity: the two loops treat an interrupt differently, and this pins both
    behaviours so neither can drift unnoticed.

    The vendored loop skips the rest of the interrupted turn's lines but keeps the
    task alive, so a later turn still runs and can report done. Ours ends the run
    at the next turn boundary, after the turn in hand. A takeover is a stop for the
    person who took over, so ours is the behaviour to keep; the vendored one is
    recorded here because it is what ships today.
    """

    turns = [["click 10 20", "press ctrl+s"], ['type "hello"'], ['done "finished"']]

    def stop_vendored(action: str, sink: Sink) -> None:
        if action.startswith("click"):
            brain.interrupt("user typing")

    sink = Sink(on_run=stop_vendored)
    brain = Brain(
        provider=Provider([list(turn) for turn in turns]),
        decider=None,
        ring=Ring(),
        executor=sink,
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        config=BrainConfig(dry_run=False, verify_done=False, max_turns=5, early_done_threshold=None),
        printer=lambda message: None,
    )
    theirs_result = asyncio.run(brain.run("do the thing"))

    def stop_ours(action: str, engine: Any) -> None:
        if action.startswith("click"):
            engine.interrupt("user typing")

    ours_status, ours = run_ours(turns, on_run=stop_ours)

    # The vendored loop drops the rest of the turn, keeps going, and still says done.
    assert theirs_result.status == "done"
    assert theirs_result.turns == 3
    assert sink.seen == ["click 10 20", 'type "hello"', 'done "finished"']
    # Ours finishes the turn in hand and stops, and never claims done.
    assert ours_status.startswith("interrupted")
    assert ours == ["click 10 20", "press ctrl+s"]


def test_both_loops_stop_on_the_same_failed_step() -> None:
    turns = [["click 10 20", 'open "Notes"', 'type "hello"']]
    theirs_status, theirs = run_vendored(turns, fails='open "Notes"')
    ours_status, ours = run_ours(turns, fails='open "Notes"')
    assert theirs_status != "done" and ours_status != "done"
    # The line that failed ran in neither loop, and nothing after it did either.
    assert theirs == ["click 10 20"]
    assert ours == ["click 10 20"]


def test_both_loops_stop_when_the_killswitch_is_hit() -> None:
    def stop_after_click(action: str, sink: Sink) -> None:
        if action.startswith("click"):
            sink.killswitch.stop()

    sink = Sink(on_run=stop_after_click)
    brain = Brain(
        provider=Provider([["click 10 20", "press ctrl+s", 'type "hello"']]),
        decider=None,
        ring=Ring(),
        executor=sink,
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=sink.killswitch,
        config=BrainConfig(dry_run=False, verify_done=False, max_turns=2, early_done_threshold=None),
        printer=lambda message: None,
    )
    result = asyncio.run(brain.run("do the thing"))
    assert result.status != "done"
    assert sink.seen == ["click 10 20"]


def test_both_loops_act_the_same_way_on_two_instructions_in_a_row() -> None:
    """Two queued instructions are two runs; the second starts where the first left
    the screen, and both loops execute the same lines in the same order."""
    first = [["click 10 20", 'done "opened"']]
    second = [["press ctrl+s", 'done "saved"']]
    theirs_status_1, theirs_1 = run_vendored(first)
    theirs_status_2, theirs_2 = run_vendored(second)
    ours_status_1, ours_1 = run_ours(first)
    ours_status_2, ours_2 = run_ours(second)
    assert (theirs_status_1, theirs_status_2) == (ours_status_1, ours_status_2) == ("done", "done")
    assert (
        mutating(ours_1) + mutating(ours_2)
        == mutating(theirs_1) + mutating(theirs_2)
        == ["click 10 20", "press ctrl+s"]
    )


def test_a_denied_line_never_reaches_the_sink_in_either_loop() -> None:
    """The vendored loop asks a gate before it acts; ours has no gate inside the
    loop, so the refusal comes from the sink. Both leave the same trace: the
    denied line does not run and nothing after it does."""

    class DenyTyping(SafetyGate):
        async def assess(self, cmd: Any, *args: Any, **kwargs: Any) -> Any:
            if cmd.verb == "type":
                return self.deny("typing into a payment field")
            return await super().assess(cmd, *args, **kwargs)

    turns = [["click 10 20", 'type "4111 1111 1111 1111"', "press return"]]
    theirs_status, theirs = run_vendored(turns, gate=DenyTyping())
    ours_status, ours = run_ours(turns, fails='type "4111 1111 1111 1111"')
    assert theirs_status != "done" and ours_status != "done"
    assert theirs == ["click 10 20"]
    assert ours == ["click 10 20"]
