"""Finding a control by the name a person said, before anything is clicked.

The page's central claim is that Drishti clicks a control by its name rather than
guessing a pixel. A name that matches nothing must fail loudly and say so; a name
that matches must name what it hit - the element's number, its role, its title and
where the pointer went - because "a click happened" is the same sentence whether it
landed on Save or on Close.

The matching itself is `structure.ladder`, the same ladder the engine resolves a
recorded routine with, so the client and the engine cannot disagree about what "Save"
means. What lives here is the translation: the reader's elements in, the ladder's
answer out, in the shape the trace and the check already print.

One behaviour changed when the ladder arrived, and it is the point of it: two controls
that carry the name are no longer a tie to break. A tie is a question, so `find`
answers with no element, the count, and both names - and `click_by_name` says so
instead of clicking the first of them.

Everything here is pure: it takes the reader's elements and a phrase and returns
what it found. The reading and the clicking live in `__main__.click_by_name`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Sequence

from drishti.structure import ladder
from drishti.structure.elements import ROLE_ACTIONS, Element

# The roles a click can land on: the vocabulary's own table, not a second list.
CLICKABLE = frozenset(role for role, actions in ROLE_ACTIONS.items() if actions)


@dataclass
class Found:
    """What one name matched, and what else was close enough to name."""

    name: str
    total: int  # elements searched
    index: int = 0  # 1-based position among the searched elements, 0 when nothing matched
    element: Element | None = None
    matches: int = 0  # how many controls carried the name; more than one is a question
    alternatives: list[str] = field(default_factory=list)
    # Which recovery answered, and the sentence for a person when it is a question.
    rung: str = ""
    state: str = ""
    question: str = ""


def _rows(items: Sequence[Element]) -> list[ladder.Row]:
    """The reader's elements in the ladder's shape: position is the id a line uses."""
    out = []
    for position, element in enumerate(items, start=1):
        rect = element.rect
        out.append(
            ladder.Row(
                number=position,
                role=element.role,
                name=element.label(),
                rect=(rect.x, rect.y, rect.width, rect.height) if rect is not None else None,
                enabled=element.enabled,
                # A row a picture produced says so in its own id. The ladder uses it to
                # let a word in a picture be pressed as text, which is the one thing the
                # role table refuses on purpose: a tree's static label is not a control.
                ocr=str(getattr(element, "eid", "") or "").startswith("ocr:"),
            )
        )
    return out


def _picture_roles(items: Sequence[Element]) -> frozenset[str]:
    """The roles a picture's own rows can be pressed as, taken from the rows.

    Only a row that came from a picture contributes one, so this cannot turn a
    labelled button into a two-control question on a screen that has a tree.
    """
    return frozenset(
        str(element.role or "").strip().lower()
        for element in items
        if str(getattr(element, "eid", "") or "").startswith("ocr:")
    )


def find(elements: Sequence[Element] | Iterable[Element], name: str) -> Found:
    """The element `name` means, or a question when the name is not one control.

    The ladder decides: an exact name, then a case and whitespace variant, then a name
    that carries or is carried by the one asked for, then a label beside an unnamed
    control. A rung that finds more than one control stops and is reported here as
    `matches` with no element - the caller asks, it does not pick.
    """
    items = [element for element in elements]
    found = Found(name=name, total=len(items))
    answer = ladder.resolve(_rows(items), name, roles=CLICKABLE | _picture_roles(items))
    found.state, found.rung, found.question = answer.state, answer.rung, answer.question
    # How many elements carry the name on screen, whatever their role: the trace prints
    # this, and a static label that carries the same word is part of the answer a person
    # reads. It is a count, never a tie-break - which control to press is the ladder's
    # decision, and the roles it may press are CLICKABLE.
    wanted = ladder.normalised(name)
    carried = sum(1 for element in items if wanted and ladder.normalised(element.label()) == wanted)
    if answer.state == ladder.FOUND and answer.row is not None and 1 <= answer.row.number <= len(items):
        found.index = answer.row.number
        found.element = items[answer.row.number - 1]
        found.matches = max(1, carried)
        return found
    if answer.state == ladder.ASK:
        found.matches = len(answer.candidates)
        found.alternatives = [candidate.describe() for candidate in answer.candidates[:3]]
        return found
    found.alternatives = list(answer.alternatives)
    return found
