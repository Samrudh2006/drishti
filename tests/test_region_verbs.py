"""A rectangle stays a rectangle: `copy` and `inspect` name a region, not a sentence.

Found by diffing the vendored wire parse (engine/commands.py parse_line) against
ours (engine/decide.py parse) over every verb the model can write. Ours turned
`copy 0 0 10 10` and `inspect 1 2 3 4` into text, so the client was handed a
region-less copy and a rectangle with no size: the two numbers the model wrote
survived as a string and the box was gone.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from drishti.clock import SessionClock  # noqa: E402
from drishti.engine.adapter import OurBrain, _command_for  # noqa: E402
from drishti.engine.decide import Refusal, parse  # noqa: E402
from drishti.engine.safety import SafetyGate  # noqa: E402
from drishti.engine.tasks import TaskStore  # noqa: E402
from drishti.killswitch import KillSwitch  # noqa: E402

from tests.test_engine_vendored_parity import BrainConfig, Provider, Ring, Sink  # noqa: E402


@pytest.mark.parametrize("verb", ["copy", "inspect"])
def test_a_region_keeps_its_four_numbers(verb: str) -> None:
    decision = parse(f"{verb} 10 20 300 400")
    assert not isinstance(decision, Refusal), decision
    assert (decision.x, decision.y, decision.x2, decision.y2) == (10, 20, 300, 400)
    assert decision.text == "", "a region is not text"


@pytest.mark.parametrize("verb", ["copy", "inspect"])
def test_the_command_carries_the_region_the_client_needs(verb: str) -> None:
    decision = parse(f"{verb} 10 20 300 400")
    command = _command_for(decision, verb)
    assert command.args == {"x": 10, "y": 20, "w": 300, "h": 400}, command.args


@pytest.mark.parametrize("line", ["copy 10 20", "inspect 10 20", "copy", "inspect 1 2 0 4"])
def test_a_region_that_is_not_a_rectangle_is_refused(line: str) -> None:
    decision = parse(line)
    assert isinstance(decision, Refusal), decision


def test_an_inspect_reaches_the_client_with_its_rectangle() -> None:
    """The whole path: the line the model wrote becomes a draw call with a box."""
    sink = Sink()
    brain = OurBrain(
        provider=Provider([["inspect 10 20 300 400", 'done "shown"']]),
        decider=None,
        ring=Ring(),
        executor=sink,
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        config=BrainConfig(dry_run=False, verify_done=False, max_turns=4, early_done_threshold=None),
        printer=lambda message: None,
    )
    asyncio.run(brain.run("show me that area"))
    assert sink.seen == ["inspect 10 20 300 400"], sink.seen
