"""How old a frame is, and whether it may be the evidence for an action.

A frame carries two times, not one, and they are not the same fact:

* when the pixels were taken - the capture's own timestamp;
* when the brain received them.

A frame can arrive now and have been taken before the click that is being
checked. Windows hands out a frame from a buffer that was filled earlier, so an
arrival time makes that picture look newer than the action when it is older than
it. Only the capture time may order a frame against an action, and this module is
the one place that says so.

Two questions are asked of a frame, and they are separate:

* `age_ms` - how old it is now, for a line that is about to be posted. A frame
  that is older than the client's own staleness bound cannot be the map for a
  click: the target may have moved since the picture was taken.
* `can_verify` - whether it may stand as the evidence that an action worked. A
  frame captured before the action cannot show the action's effect, however
  recently it arrived, and a frame with no capture time is not evidence at all.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

# The client's own bound on a stale line: `engine.wire.Wire.stale_after_ms`. A
# frame older than this cannot say where a target is now.
STALE_AFTER_MS = 2000


def captured_s(frame: Any) -> float | None:
    """When the pixels were taken, on the session clock, or None when unknown.

    `Frame.t` is the capture time the client stamps. A frame with no capture time
    answers None rather than 0: 0 is a real session time (the session's start) and
    reading it as "unknown" would make the first second of every run unverifiable.
    """
    value = getattr(frame, "t", None)
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    # The session clock starts at zero, and a frame stamped zero is the frame
    # captured before the session had a clock: it names no moment, so it is
    # "unknown" rather than "the very beginning".
    return number if number > 0.0 else None


def verified_s(frame: Any) -> float | None:
    """When the screen was last checked against these pixels, or None.

    A change-gated capture keeps one frame while the screen holds still and stamps
    every look that matched it as `verified_t`. The capture time then says when the
    picture was first seen, not what the screen holds now, so a still screen would
    age without limit and every coordinate line read from it would be refused. The
    verification is the later of the two and is the honest age of what the pixels
    show.
    """
    meta = getattr(frame, "meta", None)
    if not isinstance(meta, dict):
        return None
    value = meta.get("verified_t")
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0.0 else None


def source_age_s(frame: Any) -> float | None:
    """How long the frame source had gone without a frame when this frame was looked at.

    Only a source that receives frames rather than reading the screen can have this,
    and it is recorded only when a look matched the last picture while the source had
    not delivered for longer than the freshness window. None means the source read the
    screen when asked, so its pixels are the screen at that moment by construction.
    """
    meta = getattr(frame, "meta", None)
    if not isinstance(meta, dict):
        return None
    value = meta.get("source_age_s")
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number >= 0.0 else None


def age_ms(frame: Any, now_s: float, *, verified: float | None = None) -> float | None:
    """How long ago the pixels were taken, in milliseconds, or None when unknown.

    Never negative: a frame that claims to be from the future is a clock the two
    sides disagree about, and a negative age would pass every staleness check
    there is. The disagreement shows up as an age of zero, which is the most
    generous thing it can honestly be.

    `verified` is the time of the last look that confirmed these pixels are still
    the screen. When it is later than the capture time it is the age that matters:
    the picture was re-checked, so it describes the screen now.
    """
    taken = captured_s(frame)
    if taken is None:
        return None
    if verified is not None:
        taken = max(taken, float(verified))
    return max(0.0, (float(now_s) - taken) * 1000.0)


@dataclass(frozen=True)
class Staleness:
    """A frame's age and what it means, in the words a person is shown."""

    age_ms: float | None
    stale: bool
    detail: str = ""


def staleness(
    frame: Any, now_s: float, *, limit_ms: int = STALE_AFTER_MS, verified: float | None = None
) -> Staleness:
    """Whether this frame is too old to say where a target is now."""
    age = age_ms(frame, now_s, verified=verified)
    if age is None:
        # No capture time: nothing to compare against, so nothing is refused here.
        # The refusal for evidence lives in `can_verify`, which is where a missing
        # capture time makes a frame worthless.
        return Staleness(None, False, "")
    if age > limit_ms:
        return Staleness(
            age,
            True,
            f"the frame this line was read from is {age / 1000:.1f} s old, so the target may have moved",
        )
    # A frame whose source had stopped delivering is not a still screen we checked:
    # the pixels matched, and that is all that was known. The capture records it rather
    # than stamping a verification, and this is where that becomes a verdict.
    source_age = source_age_s(frame)
    if verified is None and source_age is not None and source_age * 1000.0 > limit_ms:
        return Staleness(
            age,
            True,
            f"the frame source had not delivered a frame for {source_age:.1f} s, "
            "so the picture may be the last one before it stopped rather than the screen now",
        )
    return Staleness(age, False, "")


def can_verify(frame: Any, action_s: float | None) -> tuple[bool, str]:
    """Whether this frame may stand as the evidence that an action worked.

    A frame captured before the action cannot show the action's effect. A frame
    with no capture time cannot either: it is a picture of some moment, and which
    moment is exactly what nobody can say.
    """
    taken = captured_s(frame)
    if taken is None:
        return False, "the frame carries no capture time, so it cannot be the evidence for an action"
    source_age = source_age_s(frame)
    if verified_s(frame) is None and source_age is not None and source_age * 1000.0 > STALE_AFTER_MS:
        return (
            False,
            f"the frame source had not delivered a frame for {source_age:.1f} s, "
            "so these pixels cannot be dated and cannot be the evidence for an action",
        )
    if action_s is None:
        return True, ""
    if taken < float(action_s):
        return (
            False,
            f"the frame was captured {max(0.0, (float(action_s) - taken) * 1000.0) / 1000:.1f} s before the action, "
            "so it cannot show what the action did",
        )
    return True, ""


def after_action(frames: Any, action_s: float | None) -> list[Any]:
    """The frames that could be evidence for an action, in the order given.

    A one-line wrapper over `can_verify`, which is what the engine calls. Nothing calls
    this: kept as the list form, not wired, because two ways to ask "is this frame
    evidence" is how the answer starts differing between call sites.
    """
    return [frame for frame in frames if can_verify(frame, action_s)[0]]
