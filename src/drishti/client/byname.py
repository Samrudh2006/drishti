"""Finding a control by the name a person said, before anything is clicked.

The page's central claim is that Drishti clicks a control by its name rather than
guessing a pixel. A name that matches nothing must fail loudly and say so; a name
that matches must name what it hit - the element's number, its role, its title and
where the pointer went - because "a click happened" is the same sentence whether it
landed on Save or on Close.

Everything here is pure: it takes the reader's elements and a phrase and returns
what it found. The reading and the clicking live in `__main__.click_by_name`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Sequence

from drishti.structure.elements import ROLE_ACTIONS, Element


def _norm(text: str) -> str:
    return " ".join((text or "").casefold().split())


def _actionable(element: Element) -> bool:
    return bool(element.supported() or ROLE_ACTIONS.get(element.role, frozenset()))


@dataclass
class Found:
    """What one name matched, and what else was close enough to name."""

    name: str
    total: int  # elements searched
    index: int = 0  # 1-based position among the searched elements, 0 when nothing matched
    element: Element | None = None
    matches: int = 0  # how many elements carried the winning score
    alternatives: list[str] = field(default_factory=list)


def find(elements: Sequence[Element] | Iterable[Element], name: str) -> Found:
    """The element `name` means, preferring an exact title and an actionable role.

    Scores: the whole title is the name (3), the title starts with it (2), the title
    contains it (1). A tie goes to the element a person can act on, then to the
    reader's order, so the answer is the same twice.
    """
    items = [element for element in elements]
    wanted = _norm(name)
    found = Found(name=name, total=len(items))
    if not wanted:
        return found
    best = 0
    # How many elements carried each score, so the count of elements that "carried the
    # name" is the number that really did. It used to be a running tally reset whenever
    # a later element won a tie, so three elements with the same title were reported as
    # one - a wrong number in the sentence a person reads.
    carried = {1: 0, 2: 0, 3: 0}
    for position, element in enumerate(items, start=1):
        label = _norm(element.label())
        if not label or element.rect is None:
            continue
        if label == wanted:
            score = 3
        elif label.startswith(wanted):
            score = 2
        elif wanted in label:
            score = 1
        else:
            continue
        carried[score] += 1
        if score > best or (
            score == best and found.element is not None and _actionable(element) and not _actionable(found.element)
        ):
            best, found.index, found.element = score, position, element
    if found.element is not None:
        found.matches = carried[best]
    if found.element is None:
        words = [word for word in wanted.split() if len(word) > 2]
        for position, element in enumerate(items, start=1):
            label = _norm(element.label())
            if label and any(word in label for word in words) and len(found.alternatives) < 3:
                found.alternatives.append(f"#{position} role={element.role} title={element.label()!r}")
        if not found.alternatives:
            # Nothing shares a word with the name. The trace still has to say what was
            # on screen, so it names the controls a person could have meant.
            for position, element in enumerate(items, start=1):
                if _actionable(element) and element.label() and len(found.alternatives) < 3:
                    found.alternatives.append(f"#{position} role={element.role} title={element.label()!r}")
    return found
