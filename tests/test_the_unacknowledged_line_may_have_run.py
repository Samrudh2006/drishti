"""A line the app never answered is unknown: never failed, never "did not run".

Upstream 6a7010af, which is where the distinction comes from: the line went to the
app and no answer came back, so the click may have landed. Reporting it as failed
invites the planner to send the same line again, and a second send of a click on Pay
is a second purchase. Ours said "no acknowledgement", which the loop read as a
failure and put in front of the planner as "failed: ...".

Two things hold here: the sink tells a missing answer apart from an answer that says
no, and the loop stops the run instead of stacking another line on an unknown one.
"""

from __future__ import annotations

import asyncio
from typing import Any

from drishti.brain.loop import NO_ACKNOWLEDGEMENT, BrainConfig
from drishti.clock import SessionClock
from drishti.engine.adapter import OurBrain
from drishti.engine.safety import SafetyGate
from drishti.engine.tasks import TaskStore
from drishti.act.executor import ExecResult
from drishti.killswitch import KillSwitch

from tests.test_change_baseline import Raw, Ring
from tests.test_engine_vendored_parity import Provider


class Silent:
    """A sink whose lines are sent and never answered."""

    def __init__(self) -> None:
        self.seen: list[str] = []

    async def execute(self, cmd: Any, frame: Any = None) -> ExecResult:
        self.seen.append(cmd.summary())
        return ExecResult(command=cmd, error=NO_ACKNOWLEDGEMENT)

    def release_all(self) -> list[Any]:
        return []


def a_brain(sink: Any, killswitch: KillSwitch) -> OurBrain:
    return OurBrain(
        provider=Provider([["click 10 20"], ["click 30 40"], ['done "opened it"']]),
        decider=None,
        ring=Ring([Raw(seq=1, changed=None), Raw(seq=2, changed=None)]),
        executor=sink,
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=killswitch,
        config=BrainConfig(dry_run=False, verify_done=False, app_response_timeout_s=0.2),
        printer=lambda message: None,
    )


def test_a_line_that_was_never_acknowledged_stops_the_run() -> None:
    sink = Silent()
    stop = KillSwitch()
    brain = a_brain(sink, stop)
    result = asyncio.run(brain.run("open it"))

    assert sink.seen == ["click 10 20"], "a second line went out on top of an unknown one"
    assert result.status == "unverified", result.status
    assert "may have run" in (result.error or ""), result.error


def test_it_never_reads_as_a_failure_or_as_a_line_that_did_not_run() -> None:
    sink = Silent()
    brain = a_brain(sink, KillSwitch())
    result = asyncio.run(brain.run("open it"))

    said = str(result.error or "").lower()
    assert "may have run" in said, said
    assert "failed" not in said, said
    assert "did not run" not in said, said
