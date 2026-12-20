"""The picture a coordinate line came from is checked against the screen it acts on.

A change-gated capture keeps one frame while the screen holds still, so the newest
frame's capture time is when the picture was first seen, not when the screen was
last looked at. Read that way, a still screen aged without limit: on the Windows
runner the click was refused at 2.2 s and again at 2.7 s, on a desktop that had not
moved since Notepad opened. The screen a person is not touching is the safest one
to click on, so the age has to come from the last look that confirmed the pixels,
and a coordinate line asks for one more look before it goes out.

What must not happen is the reverse: a capture that has stopped, or a client with
no capture to ask, has to stay refused rather than pass as a screen that held still.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from drishti.brain.loop import BrainConfig
from drishti.capture.ring import FrameRing
from drishti.engine.adapter import OurBrain, _our_frame
from drishti.engine.decide import Decision
from drishti.engine.safety import SafetyGate
from drishti.engine.tasks import TaskStore
from drishti.killswitch import KillSwitch


class Raw:
    """A frame as the ring holds it: kept at `t`, last confirmed at `verified_t`."""

    def __init__(self, seq: int, t: float, verified: float | None) -> None:
        self.seq = seq
        self.width = 1000
        self.height = 800
        self.jpeg = b""
        self.t = t
        self.display = SimpleNamespace(display_id=1, width_pt=1000.0, height_pt=800.0, scale=1.0, origin=[0, 0])
        self.meta: dict[str, Any] = {"windows": 1}
        if verified is not None:
            self.meta["verified_t"] = verified


class Ring:
    """A frame source with the run of frames the client's own gate confirmed.

    `held_still_at` is the real ring's, borrowed rather than restated: the unbroken run
    of frames the client says are the same picture is the fact the brain now acts on,
    and a stub that answered it differently would test nothing.
    """

    held_still_at = FrameRing.held_still_at

    def __init__(self, frames: list[Raw]) -> None:
        self.frames = frames
        self.unchanged_since: float | None = None
        self.unchanged_until: float | None = None

    def newest(self) -> Raw | None:
        return self.frames[-1] if self.frames else None

    def latest(self, count: int) -> list[Raw]:
        return self.frames[-count:]


class Executor:
    def __init__(self) -> None:
        self.commands: list[Any] = []

    def execute(self, command: Any, frame: Any = None) -> Any:
        self.commands.append(command)
        raise AssertionError("no line should reach the client in this test")


class Clock:
    """A session clock held still, so an age is the number this test means."""

    def __init__(self, now: float) -> None:
        self.t = now

    def now(self) -> float:
        return self.t


def brain_with(ring: Ring, *, now: float, look: Any = None) -> OurBrain:
    return OurBrain(
        provider=None,
        decider=None,
        ring=ring,
        executor=Executor(),
        gate=SafetyGate(),
        clock=Clock(now),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        config=BrainConfig(dry_run=False, verify_done=False, app_response_timeout_s=0.3),
        printer=lambda message: None,
        look=look,
    )


def shown(brain: OurBrain, raw: Raw) -> None:
    frame = _our_frame(raw)
    assert frame is not None
    brain._shown = frame


def click() -> Decision:
    return Decision(verb="click", x=640, y=360, raw="click 640 360")


def typed() -> Decision:
    return Decision(verb="type", text="check line", raw='type "check line"')


def test_a_screen_that_has_not_moved_is_not_refused() -> None:
    """Kept at 1.0 s, confirmed at 12.9 s, acted on at 13.0 s: the screen is current."""
    ring = Ring([Raw(1, t=1.0, verified=12.9)])
    brain = brain_with(ring, now=13.0)
    shown(brain, ring.frames[0])
    assert brain._stale_line() == "", "a still screen was refused as stale"


def test_a_capture_that_stopped_confirming_is_refused() -> None:
    """Nothing has looked at the screen since 9.0 s: the click has no evidence."""
    ring = Ring([Raw(1, t=1.0, verified=9.0)])
    brain = brain_with(ring, now=13.0)
    shown(brain, ring.frames[0])
    assert "4.0 s old" in brain._stale_line()


def test_a_coordinate_line_asks_for_a_look_first_and_a_typed_line_does_not() -> None:
    """Only a line whose coordinates were read off a picture needs the picture again."""
    ring = Ring([Raw(1, t=1.0, verified=9.0)])
    asked: list[str] = []
    brain = brain_with(ring, now=13.0, look=lambda: asked.append("look"))
    shown(brain, ring.frames[0])
    outcome = brain._execute_traced(typed())
    assert outcome.refused is True, "a stale picture was allowed to type"
    assert asked == [], "a typed line asked the screen for a fresh picture it does not need"
    outcome = brain._execute_traced(click())
    assert outcome.refused is True, "a stale picture was allowed to click"
    assert asked == ["look"], "a coordinate line went out without asking for a fresh look"


def test_the_look_is_what_makes_a_coordinate_line_current() -> None:
    """A look that finds the same picture is what makes the line current.

    The brain asks the ring for the run of frames the client has confirmed are still
    this picture, not the stamp the copy carries: the copy was made when the model was
    shown it, and the look happens after that. The frame here carries no stamp of its
    own, which is the case the ring exists for.
    """
    ring = Ring([Raw(1, t=1.0, verified=None)])
    brain = brain_with(ring, now=13.0)
    shown(brain, ring.frames[0])
    assert brain._stale_line() != ""

    def look() -> float:
        # What the capture does: the same picture, looked at again now.
        ring.unchanged_since = 1.0
        ring.unchanged_until = 12.99
        return 12.99

    brain.look = look
    brain._look_first()
    assert brain._stale_line() == "", "the frame was looked at again and still refused"


def test_a_client_with_no_capture_to_ask_keeps_the_age_it_had() -> None:
    """No look available is not a look that found the screen unchanged."""
    ring = Ring([Raw(1, t=1.0, verified=9.0)])
    brain = brain_with(ring, now=13.0, look=None)
    shown(brain, ring.frames[0])
    brain._look_first()
    assert "4.0 s old" in brain._stale_line()
