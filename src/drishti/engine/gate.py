"""The change gate: is this frame worth a decision, or did nothing that matters move?

Deciding on every frame is what makes a screen agent slow and expensive, and most
frames differ by a blinking caret. The rule here is the same rule the vendored loop
applies - a small changed region means "nothing that matters moved", unless a window
appeared or closed, or the captured area changed size - but it is ours, and it can
also compute the changed region itself when the client does not supply one.

Parity with the vendored rule is a test, not a claim: `tests/test_engine_gate.py`
runs both over a matrix of frames.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence

from ..changed_rect import changed_rect as compute_rect
from ..changed_rect import is_small


@dataclass(frozen=True)
class Frame:
    """One screen frame, with whatever the capture layer knows about it."""

    width: int
    height: int
    at_ms: int = 0
    meta: dict[str, Any] = field(default_factory=dict)
    # What the planner prompt needs to describe the screen: the JPEG the model
    # is shown, when it was captured, and which display it came from. A frame
    # that cannot describe itself is why the adapter could not build a turn's
    # context at all.
    jpeg: bytes = b""
    t: float = 0.0
    display: Any = None
    # The client's sequence number for this frame, when the ring still has it. It is
    # carried here so a frame is one object with one identity: the picture a task is
    # measured from and the sequence its evidence has to be newer than come from the
    # same read, and a second read of the ring cannot move the boundary past a frame
    # that arrived after the task started.
    seq: int | None = None

    @property
    def windows(self) -> Any:
        return self.meta.get("windows")

    @property
    def changed(self) -> list[int] | None:
        """The changed region the client sent, or None when it sent nothing."""
        rect = self.meta.get("changed_rect")
        return rect if isinstance(rect, list) else None


@dataclass
class ChangeCheck:
    """What the change check measured, in the words a person is shown.

    `verdict` is the answer the loop acts on: True changed, False did not change,
    None nothing could be told. `state` says which situation produced it, because
    those are different facts and the pill used to show one sentence for all of
    them - "I could not read the screen" - when the usual truth was that no frame
    captured after the task arrived within the wait. `detail` is the sentence, with
    the window it waited named.
    """

    verdict: bool | None
    state: str
    detail: str
    # The same fact in the product's voice, for the pill. `detail` is for the trace
    # and the tests: it says "frame", "captured" and the window, which is our
    # vocabulary and not the user's. This is what a person reads, and it is empty
    # when there is nothing to tell them (a change, or the check turned off).
    human: str = ""


def same_shape(a: Frame, b: Frame) -> bool:
    return (a.width, a.height) == (b.width, b.height)


def window_count_changed(a: Frame, b: Frame | None) -> bool:
    """A window appeared or closed: that matters however few pixels it covers."""
    if b is None:
        return False
    return bool(a.windows != b.windows)


def small_change(frame: Frame, base: Frame | None = None, *, min_area: float = 0.004) -> bool:
    """True when only a small region changed, so a plan does not need re-deciding.

    A frame with no changed region reported is *not* small: silence about the change
    is not evidence that there was none.
    """
    if base is not None and (window_count_changed(frame, base) or not same_shape(frame, base)):
        return False
    rect = frame.changed
    if rect is None:
        return False
    if rect == []:
        return True
    if len(rect) != 4:
        return False
    return is_small(rect, frame.width, frame.height, min_area)


def needs_decision(
    frame: Frame,
    base: Frame | None,
    *,
    min_area: float = 0.004,
    before_image: Any | None = None,
    after_image: Any | None = None,
) -> bool:
    """Whether to ask the decider about this frame.

    When the client sends no changed region but both frames' images are available,
    the region is computed here, so a client that does not report one still gets the
    gate's benefit instead of a decision on every frame.
    """
    if frame.changed is None and before_image is not None and after_image is not None:
        rect = compute_rect(before_image, after_image)
        frame = Frame(
            width=frame.width,
            height=frame.height,
            at_ms=frame.at_ms,
            meta={**frame.meta, "changed_rect": rect if rect is not None else []},
        )
    if base is None:
        return True
    return not small_change(frame, base, min_area=min_area)


def area_of(rect: Sequence[int] | None) -> int:
    if not rect or len(rect) != 4:
        return 0
    return int(rect[2]) * int(rect[3])
