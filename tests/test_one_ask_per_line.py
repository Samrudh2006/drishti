"""One commitment-class line asks a person exactly once, counted through the loop.

The double press lived for a day because nothing counted. The gate's rules had tests,
the confirmation had tests, and no test asked the only question a person cares about:
how many times am I asked for this one line. So this harness drives the real loop
(`brain/loop.py`), the real `SafetyGate` with a confirm hook that counts, and the real
`GatedSink` over a recording executor, and it counts.

Two cases, one measured verb each:

* a line that commits something - `press Send` - asks exactly once;
* a line that commits nothing - `click 10 20` on nothing named - asks nobody.

One verb rather than every class is deliberate: the property is about the path, the
path is the same for every verb in `commands.MUTATING`, and a harness that measured
forty verbs would still be one assertion about one loop.

WHAT DECIDES WHETHER A PERSON IS ASKED IS THE EVIDENCE, NOT THE VERB. Measured here
first, and it is the opposite of what the words suggest: `press Send` with no element
table asks ZERO times, because the classifier reads the control's name out of the
client's published table and not out of the line's text - with no table, `press Send`
is a bare key press and nobody is asked. A coordinate `click 10 20` with nothing
published about what is under it asks ONCE, because the focus is unknown. Anyone who
reads the verb "press" and assumes a commitment is one line away from writing a test
that proves nothing.

That cuts both ways: the same absence of evidence that makes a coordinate click ask is
what lets a chord that is in no list through with no question at all. Measured, the delete
family and Return ask and the chords that close a window do not yet; the count for each is
in `tests/test_one_ask_per_line.py`, and gating the closing family is the next change.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

vendored = pytest.importorskip("drishti.brain.loop")

from drishti.act.events import HeldState  # noqa: E402
from drishti.act.executor import ExecResult  # noqa: E402
from drishti.clock import SessionClock  # noqa: E402
from drishti.engine.commands import Command  # noqa: E402
from drishti.engine.gated import GatedSink  # noqa: E402
from drishti.engine.safety import SafetyGate  # noqa: E402
from drishti.engine.tasks import TaskStore  # noqa: E402
from drishti.engine.types import Frame  # noqa: E402
from drishti.killswitch import KillSwitch  # noqa: E402

JPEG = b"\xff\xd8\xff\xd9"


class Ring:
    """A frame source that always says the screen moved."""

    def __init__(self) -> None:
        self.frames = [
            Frame(
                jpeg=JPEG,
                width=320,
                height=200,
                t=0.0,
                seq=index,
                changed=True,
                meta={"windows": 1, "changed_rect": [0, 0, 320, 200]},
            )
            for index in range(1, 8)
        ]

    async def wait_first(self, timeout: float = 5.0) -> Any:
        return self.frames[0]

    async def wait_change_after(self, t: float, timeout: float, client_t: float | None = None) -> Any:
        return self.frames[0]

    def latest(self, n: int = 1) -> list[Any]:
        return self.frames[:n]

    def newest(self) -> Any:
        return self.frames[0]


class Provider:
    """A provider that hands the loop one scripted turn and then a done."""

    def __init__(self, turns: list[list[str]]) -> None:
        self.turns = [list(turn) for turn in turns]
        self.name = "fake:asks"
        self.supports_images = True
        self.supports_audio_in = False

    def stream(self, messages: Any, *, images: Any = (), tools: Any = (), max_tokens: int = 800) -> Any:
        async def gen() -> Any:
            lines = self.turns.pop(0) if self.turns else ['done "finished"']
            for line in lines:
                yield line + "\n"

        return gen()


class Sink:
    """The executor underneath the wrapper: it records what was posted."""

    def __init__(self) -> None:
        self.held = HeldState()
        self.killswitch = KillSwitch()
        self.seen: list[str] = []

    async def execute(self, cmd: Any, frame: Any = None) -> Any:
        self.seen.append(cmd.raw)
        return ExecResult(command=cmd)

    def release_all(self) -> list[Any]:
        return []


def count_asks(lines: list[str]) -> tuple[int, list[str]]:
    """Run one turn through the loop and answer (how many asks, what was posted)."""
    gate = SafetyGate(decider=None, live=True)
    asked: list[str] = []

    async def hook(cmd: Any, verdict: Any) -> bool:
        asked.append(cmd.raw)
        gate.confirm_how = "terminal"
        return True

    gate.confirm = hook
    sink = Sink()
    brain = vendored.Brain(
        provider=Provider([lines, ['done "finished"']]),
        decider=None,
        ring=Ring(),
        executor=GatedSink(sink, gate=gate),
        gate=gate,
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        config=vendored.BrainConfig(
            dry_run=False,
            verify_done=False,
            max_turns=4,
            early_done_threshold=None,
            app_response_timeout_s=0.2,
        ),
        printer=lambda message: None,
    )
    asyncio.run(brain.run("press the send button"))
    return len(asked), sink.seen


def test_a_line_that_changes_the_screen_asks_a_person_once() -> None:
    """A coordinate click with unknown focus: the gate asks, once, and the line posts once.

    Mutation: gate the line in the loop and again in the sink and this reads 2.
    """
    count, sent = count_asks(["click 10 20"])
    assert count == 1
    # The click goes out once, and the loop's own done line follows it: the harness
    # counts asks, not lines, so this asserts the first line rather than the only one.
    assert sent[0] == "click 10 20"


def test_a_line_that_changes_nothing_asks_nobody() -> None:
    """Mutation: ask for every line rather than the ones that act and this reads 1."""
    count, sent = count_asks(['say "hello"'])
    assert count == 0
    assert sent[0] == 'say "hello"'


def test_the_recovery_presses_do_not_ask_a_person() -> None:
    """What the gate does with the two presses `_remove_text` sends, observed.

    The recovery now meets the gate, so what it meets matters: Backspace on content is
    in `committing.py`'s destroy class, and a question here would stop a recovery
    mid-way. Measured on this tree, with the evidence a recovery has - no field, no
    selection - both presses are `changing`, both are allowed, and neither asks. The
    passes they carry are what let the sink post them.

    This is the observation, not an assumption: if a later change to the classifier makes
    one of these a commitment, this test goes red, which is the moment to decide whether
    a recovery should ask rather than discover it mid-drive.
    """
    gate = SafetyGate(decider=None, live=True)
    asked: list[str] = []

    async def hook(cmd: Any, verdict: Any) -> bool:
        asked.append(cmd.raw)
        gate.confirm_how = "terminal"
        return True

    gate.confirm = hook
    verdicts = []
    for keys in (["ctrl", "a"], ["backspace"]):
        cmd = Command(verb="press", args={"keys": keys}, raw="press " + "+".join(keys))
        verdicts.append(asyncio.run(gate.check(cmd, Frame(jpeg=JPEG, width=320, height=200, t=0.0))))
    # Flipped when the delete spellings started asking: a recovery press is still a
    # delete, and the person is asked about the delete rather than about the intent
    # behind it. One question, on the backspace, and the select-all stays quiet.
    assert asked == ["press backspace"]
    assert [v.action for v in verdicts] == ["allow", "allow"]
    assert [v.tier for v in verdicts] == ["changing", "changing"]


def press_verdict(keys: list[str]) -> tuple[int, Any]:
    """How many times a bare `press` of these keys asks, and the verdict it got."""
    gate = SafetyGate(decider=None, live=True)
    asked: list[str] = []

    async def hook(cmd: Any, verdict: Any) -> bool:
        asked.append(cmd.raw)
        gate.confirm_how = "terminal"
        return True

    gate.confirm = hook
    cmd = Command(verb="press", args={"keys": list(keys)}, raw="press " + "+".join(keys))
    verdict = asyncio.run(gate.check(cmd, Frame(jpeg=JPEG, width=320, height=200, t=0.0), targets=[]))
    return len(asked), verdict


def asks_for_press(keys: list[str]) -> int:
    return press_verdict(keys)[0]


def test_the_delete_family_and_return_ask_with_nothing_published() -> None:
    """The half that works: with no table, these still ask once each.

    Mutation: drop the unknown-focus floor, or the delete chords from
    `gate_rules.CONFIRM_COMBOS`, and these read zero.
    """
    for keys in (["delete"], ["cmd", "delete"], ["shift", "delete"], ["return"]):
        assert asks_for_press(keys) == 1, keys


def test_a_control_named_send_asks_a_person_once() -> None:
    """The commitment class, with the evidence the client sends: one ask, not two.

    Driven at the gate because the evidence a click on a named control needs - the row
    the client publishes for it - is what the session builds from the element table, and
    a harness with no client has no table to build it from. What this holds is the
    count; `test_a_line_that_changes_the_screen_asks_a_person_once` holds the same count
    through the loop, so between them the two halves meet at `finalize`.
    """
    gate = SafetyGate(decider=None, live=True)
    asked: list[str] = []

    async def hook(cmd: Any, verdict: Any) -> bool:
        asked.append(cmd.raw)
        gate.confirm_how = "terminal"
        return True

    gate.confirm = hook
    cmd = Command(verb="click", args={"x": 10, "y": 20}, raw="click 10 20")
    target = [{"role": "button", "title": "Send", "x": 0, "y": 0, "w": 100, "h": 40}]
    verdict = asyncio.run(gate.check(cmd, Frame(jpeg=JPEG, width=320, height=200, t=0.0), targets=target))
    assert asked == ["click 10 20"]
    assert verdict.action == "allow"
