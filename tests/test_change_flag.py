"""One setting, one meaning: `done_needs_change` turns the check off in both lanes.

The flag is a person's switch for the frame-change check. The planner lane honours it
(`changed=self._changed_since(frame) if live else None`); the instant lane ran the
check whatever the setting said. So the same switch meant two things in one run, and a
person who turned the check off still had instant tasks refused for a screen that did
not move.

Both lanes are tested with the setting on and with it off, because a fix that only
teaches one lane to skip is the same defect with the polarity reversed.
"""

from __future__ import annotations

import asyncio
from typing import Any

from drishti.brain.loop import BrainConfig
from drishti.clock import SessionClock
from drishti.engine.adapter import Outcome, OurBrain, done_window_s
from drishti.engine.safety import SafetyGate
from drishti.engine.tasks import TaskStore
from drishti.killswitch import KillSwitch

from tests.test_change_baseline import Raw, Ring
from tests.test_engine_vendored_parity import Provider, Sink
from tests.test_instant_lane_trace import Session as InstantSession
from tests.test_instant_lane_trace import run as run_instant


# --------------------------------------------------------------- the planner lane
def planner(flag: bool, ring: Ring) -> OurBrain:
    return OurBrain(
        provider=Provider([["click 10 20"], ['done "opened it"']]),
        decider=None,
        ring=ring,
        executor=Sink(),
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        config=BrainConfig(
            dry_run=False,
            verify_done=False,
            done_needs_change=flag,
            app_response_timeout_s=0.2,
        ),
        printer=lambda message: None,
    )


def test_the_planner_refuses_a_done_when_the_setting_is_on() -> None:
    """One frame and nothing after it: with the check on, the done is not a pass."""
    # No changed region in the frame: the loop is willing to ask the model again, so
    # the run reaches its done and the change check is what refuses it. A frame that
    # reports "nothing changed" is skipped by the loop's own gate before any done.
    brain = planner(True, Ring([Raw(seq=1, changed=None)]))
    result = asyncio.run(brain.run("open it"))
    assert result.status == "unverified", result
    # The sentence names the window it waited, and the window is the configured one
    # raised to the done gate's floor (proved in tests/test_done_on_control_witness.py).
    # The literal "0.2s" here was the fixture's config, and `6c26849f` raised the floor
    # to two capture intervals, which left this red on every job.
    window = f"{done_window_s(brain.config.app_response_timeout_s):.1f}s"
    assert window in (result.error or ""), result


def test_the_planner_takes_the_done_when_the_setting_is_off() -> None:
    """With the check off, the same run ends done: that is what the switch means."""
    brain = planner(False, Ring([Raw(seq=1, changed=None)]))
    result = asyncio.run(brain.run("open it"))
    assert result.status == "done", f"the setting is off and the done was still refused: {result}"


# ---------------------------------------------------------------- the instant lane
class Frozen(InstantSession):
    """The instant lane with a client whose screen does not move after the line."""

    def _execute(self, decision: Any) -> Any:  # type: ignore[override]
        self.sent.append(str(decision.raw))
        return Outcome(True, detail="sent open")


def instant(flag: bool) -> Frozen:
    brain = Frozen()
    brain.config.done_needs_change = flag
    return brain


def test_the_instant_lane_refuses_a_done_when_the_setting_is_on() -> None:
    brain = instant(True)
    run_instant(brain, ['open "Notepad"'])
    assert brain.change_verdict is None, brain.change_verdict


def test_the_instant_lane_takes_the_done_when_the_setting_is_off() -> None:
    """The setting is off, so this lane may not refuse on a screen that did not move."""
    brain = instant(False)
    trace = run_instant(brain, ['open "Notepad"'])
    assert brain.change_verdict is True, (
        f"the setting is off and the instant lane still refused the done: {brain.change_verdict!r}\n{trace}"
    )
    assert "the change check is off" in trace, trace
