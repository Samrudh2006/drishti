"""What a task's change is measured from, and that it is measured from one frame.

The verdict on a task is "did the screen change after this task's own frame". Two
reads of the ring made that two different frames: the sequence the evidence had to
be newer than came from a second read taken inside the change check, while the
picture it was compared against came from the frame the task started from. A frame
that arrived after the task's frame was then judged by a boundary that had already
moved past it, so its change was thrown away and a task whose screen did change
ended "unverified: the change could not be read".

One read per task, and both uses come from it: the frame the task is decided on is
the frame its change is measured from and the sequence its evidence has to be newer
than.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from drishti.brain.loop import BrainConfig
from drishti.clock import SessionClock
from drishti.engine.adapter import OurBrain, _our_frame
from drishti.engine.safety import SafetyGate
from drishti.engine.tasks import TaskStore
from drishti.killswitch import KillSwitch


class Raw:
    """A frame as the ring holds it: a sequence number and the client's picture."""

    def __init__(self, seq: int, changed: list[int] | None, t: float | None = None) -> None:
        self.seq = seq
        self.width = 1000
        self.height = 800
        self.jpeg = bytes([seq % 251]) * 64
        # When the client captured the frame, which is not the same thing as when it
        # arrived: the ring orders by arrival, and a frame captured before the task
        # can be delivered after it.
        self.t = float(seq) if t is None else t
        # The planner lane reads the display to describe the screen, so a frame it is
        # given carries the display it came from rather than a bare number.
        self.display = SimpleNamespace(
            display_id=1, width_pt=1000.0, height_pt=800.0, scale=1.0, origin=[0, 0]
        )
        self.meta = {"windows": 3, "changed_rect": changed}


class Ring:
    """A ring that hands back its frames in order and counts the reads.

    The count is the point: a change check that reads the ring itself is a second
    read, and that second read is what moved the boundary.
    """

    def __init__(self, frames: list[Raw]) -> None:
        self.frames = frames
        self.index = 0
        self.calls = 0

    def newest(self) -> Raw | None:
        self.calls += 1
        if not self.frames:
            return None
        frame = self.frames[min(self.index, len(self.frames) - 1)]
        self.index += 1
        return frame

    def latest(self, count: int) -> list[Raw]:
        return self.frames[-count:]


class Sink:
    def run(self, command: Any) -> Any:
        raise AssertionError("no line should be sent in this test")


def brain_with(ring: Ring) -> OurBrain:
    return OurBrain(
        provider=None,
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
            done_needs_change=True,
            # The wait for a reaction, shortened: this file is about which frames are
            # compared, not about how long the engine waits for one.
            app_response_timeout_s=0.3,
        ),
        printer=lambda message: None,
    )


def test_a_frame_that_arrived_after_the_tasks_frame_is_evidence() -> None:
    """The screen moved after the task started, and that has to count as a change."""
    ring = Ring([Raw(seq=1, changed=[]), Raw(seq=2, changed=[0, 0, 900, 700])])
    brain = brain_with(ring)
    # The one read: the frame the task starts from, taken where the lane takes it.
    start = _our_frame(ring.newest())
    assert start is not None
    check = brain._changed_since(start)
    assert ring.calls == 1, (
        f"the change check read the ring {ring.calls - 1} more time(s) after the task's own frame; "
        "that second read moves the boundary past frames that arrived after the task started"
    )
    assert check().verdict is True, "a frame that arrived after the task's frame was not counted as evidence"


def test_a_newer_frame_that_shows_no_change_is_not_a_change() -> None:
    """A frame arrived and the screen is the same picture: the task changed nothing."""
    ring = Ring([Raw(seq=1, changed=[]), Raw(seq=2, changed=[])])
    brain = brain_with(ring)
    start = _our_frame(ring.newest())
    assert start is not None
    check = brain._changed_since(start)
    assert check().verdict is False, "a newer frame with no change in it was not reported as no change"


def test_no_newer_frame_at_all_is_unreadable_not_a_pass() -> None:
    """Nothing arrived after the task's frame: the engine cannot tell, and says so."""
    ring = Ring([Raw(seq=1, changed=[])])
    brain = brain_with(ring)
    start = _our_frame(ring.newest())
    assert start is not None
    check = brain._changed_since(start)
    assert check().verdict is None, "a screen with no newer frame was reported as a change"


def test_a_stale_frame_delivered_late_is_not_evidence() -> None:
    """A frame captured before the task, arriving after it, is not the task's change.

    The ring hands frames over in arrival order, so this one has the higher sequence
    number and was accepted as evidence on that alone. What it shows happened before
    the task started.
    """
    ring = Ring([Raw(seq=1, changed=[], t=10.0), Raw(seq=2, changed=[0, 0, 900, 700], t=9.0)])
    brain = brain_with(ring)
    start = _our_frame(ring.newest())
    assert start is not None
    check = brain._changed_since(start)
    assert check().verdict is None, "a frame captured before the task's own frame was counted as its evidence"


def test_a_frame_captured_after_the_tasks_frame_is_evidence() -> None:
    """The same delivery order, and this time the capture really is later."""
    ring = Ring([Raw(seq=1, changed=[], t=10.0), Raw(seq=2, changed=[0, 0, 900, 700], t=11.0)])
    brain = brain_with(ring)
    start = _our_frame(ring.newest())
    assert start is not None
    check = brain._changed_since(start)
    assert check().verdict is True, "a frame captured after the task's own frame was not counted as evidence"


def test_a_stale_frame_delivered_late_is_not_evidence_on_a_live_session() -> None:
    """The live ring's t is the session's arrival stamp, not the client's capture time.

    The session pushes every frame with its own clock -
    Frame(payload, w, h, self.clock.now(), meta={"client_ts": ts, ...}) - so on a live
    session a frame captured before the task and delivered after it carries the later
    t and was accepted as the task's evidence on that alone. The client's own capture
    time travels in the frame's meta and is the one that orders two frames.
    """
    early = Raw(seq=1, changed=[], t=10.0)
    early.meta["client_ts"] = 10.0
    stale = Raw(seq=2, changed=[0, 0, 900, 700], t=12.0)
    stale.meta["client_ts"] = 9.0  # captured before the task's frame, delivered after it
    ring = Ring([early, stale])
    brain = brain_with(ring)
    start = _our_frame(ring.newest())
    assert start is not None
    check = brain._changed_since(start)
    assert check().verdict is None, "a frame captured before the task's own frame was counted as its evidence"


def test_a_frame_captured_after_the_tasks_frame_is_evidence_on_a_live_session() -> None:
    """The other direction: the client's capture time really is later, so it counts."""
    early = Raw(seq=1, changed=[], t=10.0)
    early.meta["client_ts"] = 10.0
    later = Raw(seq=2, changed=[0, 0, 900, 700], t=12.0)
    later.meta["client_ts"] = 11.0
    ring = Ring([early, later])
    brain = brain_with(ring)
    start = _our_frame(ring.newest())
    assert start is not None
    check = brain._changed_since(start)
    assert check().verdict is True, "a frame the client captured after the task's frame was not counted"
