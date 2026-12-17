"""Which clock orders a frame against the frame a task started from.

A frame's capture time comes from the client; its arrival time comes from the brain.
They are different scales, and the check used to compare whichever it could get:
`_frames` dropped the client's capture time, so the frame a task started from carried
only the arrival clock while the evidence frame carried the client's, and a monotonic
arrival time is always smaller than a wall-clock one. Every frame therefore looked
newer than the task, including a picture captured before it - the one case the
ordering exists to reject.
"""

from __future__ import annotations

from drishti.engine.adapter import _our_frame
from tests.test_change_baseline import Raw, Ring, brain_with

# Wall-clock seconds, the scale a client's capture time is on.
CLIENT_EARLY = 1_797_526_500.0
CLIENT_LATE = 1_797_526_600.0


def frame(seq: int, *, client_ts: float | None, changed: list[int] | None = None) -> Raw:
    raw = Raw(seq=seq, changed=changed)
    raw.meta = {"windows": 1, **({"client_ts": client_ts} if client_ts is not None else {})}
    if changed is not None:
        raw.meta["changed_rect"] = changed
    return raw


def test_the_frame_a_task_starts_from_keeps_the_clients_capture_time() -> None:
    """The frame the lane starts from is the frame the check orders evidence against."""
    ring = Ring([frame(1, client_ts=CLIENT_LATE)])
    brain = brain_with(ring)
    start = brain._next_frame()
    assert start is not None
    assert start.meta.get("client_ts") == CLIENT_LATE, (
        "the frame a task starts from lost the client's capture time, so the check can "
        f"only order evidence against the arrival clock (meta={start.meta!r})"
    )


def test_a_frame_captured_before_the_task_is_not_evidence() -> None:
    """Delivered after the task, captured before it: not the task's reaction."""
    stale = frame(1, client_ts=CLIENT_EARLY)
    start_raw = frame(2, client_ts=CLIENT_LATE)
    # `latest(1)` hands the lane the task's own frame; `newest()` hands the check the
    # one that arrived later but was captured earlier.
    ring = Ring([stale, start_raw])
    brain = brain_with(ring)
    start = brain._next_frame()
    assert start is not None and start.seq == 2
    check = brain._changed_since(start)()
    assert check.verdict is None, (
        f"a frame captured {CLIENT_LATE - CLIENT_EARLY:.0f}s before the task was taken as its "
        f"evidence (state={check.state!r}, detail={check.detail!r})"
    )
    assert check.state == "no-newer-frame", check.state


def test_a_frame_captured_after_the_task_is_still_evidence() -> None:
    """The other half: the ordering still accepts a frame the client took later."""
    start_raw = frame(1, client_ts=CLIENT_EARLY)
    later = frame(2, client_ts=CLIENT_LATE, changed=[0, 0, 900, 700])
    ring = Ring([later, start_raw])
    brain = brain_with(ring)
    start = brain._next_frame()
    assert start is not None and start.seq == 1
    check = brain._changed_since(start)()
    assert check.verdict is True, (check.state, check.detail)
    assert check.state == "changed", check.state


def test_a_frame_with_no_capture_time_is_ordered_by_its_sequence() -> None:
    """No client time on either side: the sequence decides, and nothing pretends."""
    ring = Ring([frame(1, client_ts=None), frame(2, client_ts=None, changed=[0, 0, 900, 700])])
    brain = brain_with(ring)
    start = _our_frame(ring.latest(1)[0])
    assert start is not None
    check = brain._changed_since(start)()
    assert check.state == "no-newer-frame", check.state
