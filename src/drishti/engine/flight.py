"""Pointing at the target before acting on it.

A line that clicks somewhere invisible feels arbitrary, and a wrong click feels like the
assistant was not looking. So before a line runs, the overlay flies a marker to where it
is about to act: the element's own rectangle when the line addresses an element, a small
square at the point when it uses coordinates.

Two rules:

* **Aim only where the line will act.** No marker for `wait`, `say` or `done`; nothing to
  point at.
* **Never aim at something we could not find.** An element that is not in the table, or
  has no rectangle, gets no marker rather than a guess at where it used to be.

The overlay owns the animation; this module owns the target and the duration, so both are
testable without a window.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Mapping, Sequence

from ..structure.elements import Rect

# Where a marker starts: the pointer, or the middle of the screen when unknown.
BASE_MS = 120
MS_PER_1000_PX = 260
MAX_MS = 420

AIMED_VERBS = frozenset(
    {"click", "double", "move", "drag", "scroll", "type", "press", "hold", "release", "focus", "point"}
)


def target_rect(decision: Any, elements: Mapping[int, Any] | Sequence[Any] | None = None) -> Rect | None:
    """The rectangle the line is about to act on, or None when there is nothing to aim at."""
    verb = getattr(decision, "verb", "")
    if verb not in AIMED_VERBS and not (verb == "ink" and getattr(decision, "target", "") in AIMED_VERBS):
        return None
    element = getattr(decision, "element", 0)
    if element:
        found = _element_rect(element, elements)
        return found
    if verb in ("click", "double", "move", "scroll", "drag", "point"):
        # A point is not an area: aim at a small square centred on it.
        size = 24
        return Rect(int(getattr(decision, "x", 0)) - size // 2, int(getattr(decision, "y", 0)) - size // 2, size, size)
    return None


def _element_rect(element: int, elements: Any) -> Rect | None:
    # A live session hands over the store that keeps the newest table.
    for _ in range(3):
        if elements is None or isinstance(elements, (Mapping, list, tuple, set, frozenset)):
            break
        inner = getattr(elements, "latest", None)
        if inner is None:
            inner = getattr(elements, "elements", None)
        elements = inner
    if elements is None:
        return None
    item: Any = None
    if isinstance(elements, Mapping):
        item = elements.get(element)
    else:
        for candidate in elements:
            if int(getattr(candidate, "id", getattr(candidate, "eid", -1)) or -1) == element:
                item = candidate
                break
    if item is None:
        return None
    rect = getattr(item, "rect", None) if not isinstance(item, Mapping) else item.get("rect")
    if isinstance(rect, Rect):
        return rect
    if isinstance(rect, (list, tuple)) and len(rect) == 4:
        return Rect(int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3]))
    return None


def flight_ms(rect: Rect, *, from_point: tuple[int, int] = (0, 0)) -> int:
    """How long the marker takes: short for a small move, capped so it never delays work."""
    cx, cy = rect.center
    distance = ((cx - from_point[0]) ** 2 + (cy - from_point[1]) ** 2) ** 0.5
    return int(min(MAX_MS, BASE_MS + distance * MS_PER_1000_PX / 1000))


@dataclass
class Flight:
    """Aims the overlay at a line's target, through whatever overlay it is given."""

    aim: Callable[[Rect, int], None] | None = None
    from_point: tuple[int, int] = (0, 0)
    aimed: list[tuple[Rect, int]] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.aimed is None:
            self.aimed = []

    def show(self, decision: Any, elements: Mapping[int, Any] | Sequence[Any] | None = None) -> bool:
        """Aim at the target. True when a marker was sent, False when there was nothing to aim at."""
        rect = target_rect(decision, elements)
        if rect is None or self.aim is None:
            return False
        ms = flight_ms(rect, from_point=self.from_point)
        self.aim(rect, ms)
        self.aimed.append((rect, ms))
        return True
