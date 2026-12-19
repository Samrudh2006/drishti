"""How each line aimed at the screen: by a control's name, or by a pixel.

The claim this product makes is that it presses controls by name instead of guessing
pixels. A claim like that is worth what its counter says, and until this module there
was no counter anywhere in the task loop: the journal kept the line's text, which
carries `#3` or `120 240` if a reader wants to parse it, and nothing summed it. So
"acts by name" was a description of the grammar, not a measured property of what the
engine did on a screen.

Two jobs, kept together because they have to agree:

* `of()` labels one decision - `name` when it acts on an element number, `pixel` when
  it aims a pointer at a coordinate, and nothing for a line that aims at neither (a
  key chord, a wait, a typed line into whatever already has focus).
* `tally()` counts those labels in a journal, so the answer is a number a person can
  read back from their own machine (`drishti journal`) rather than a sentence in a
  README.

What it does not do is judge. A pixel line is not a mistake - a canvas, a cell and a
terminal have no name to press - and a name line is not proof the right control was
chosen. The count says how the engine aimed; `engine.adapter` is where a pixel aimed
at a control that does have a name is refused.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

__all__ = ["BY_NAME", "BY_PIXEL", "POINTER_VERBS", "Tally", "of", "tally"]

# The two ways a line can aim at something on the screen.
BY_NAME = "name"
BY_PIXEL = "pixel"

# Pointer actions. `move`, `drag`, `scroll`, `hold` and `release` have no name form in
# the grammar at all, so a pixel is the only way to write them; a click or a double
# click does have one, which is what makes a pixel click on a named control worth
# refusing.
POINTER_VERBS = frozenset({"click", "double", "move", "drag", "scroll", "hold", "release"})

# What a journal line that carries no label is, when it is a pointer line: written
# before the label existed, or written by something that did not go through the loop.
UNLABELLED = "unlabelled"


def of(decision: Any) -> str:
    """`name`, `pixel`, or "" for a line that aims at neither.

    `name` comes from the decision itself: an element line carries the number of the
    control in the table the turn was shown, and no pixels at all. `pixel` is the
    pointer verbs, which carry coordinates. Everything else - a key chord, a wait, a
    typed line, a `done` - aims at nothing and is not counted either way.
    """
    if getattr(decision, "on_element", False):
        return BY_NAME
    verb = str(getattr(decision, "verb", "") or "").strip().lower()
    return BY_PIXEL if verb in POINTER_VERBS else ""


@dataclass(frozen=True)
class Tally:
    """How many recorded lines aimed by name, and how many by pixel."""

    named: int = 0
    pixel: int = 0
    # Pointer lines from before this label existed, or from a writer that did not set
    # it. Counted apart rather than guessed at: a journal is evidence, and a number
    # derived from parsing old text would be this module's opinion, not the record.
    unlabelled: int = 0

    @property
    def total(self) -> int:
        """Labelled pointer lines: the only lines this count is about."""
        return self.named + self.pixel

    @property
    def share_named(self) -> float | None:
        """The fraction of labelled pointer lines that aimed by name, or None."""
        if not self.total:
            return None
        return self.named / self.total

    def sentence(self) -> str:
        """One line a person reads, with the numbers it is made of."""
        if not self.total:
            if self.unlabelled:
                return (
                    f"no pointer line has been recorded since lines started carrying a label; "
                    f"{self.unlabelled} older line{'s' if self.unlabelled != 1 else ''} do not say how they aimed"
                )
            return "no pointer line has been recorded yet"
        share = self.share_named or 0.0
        out = (
            f"{self.named} line{'s' if self.named != 1 else ''} by name, "
            f"{self.pixel} by pixel ({round(share * 100)}% by name)"
        )
        if self.unlabelled:
            out += (
                f"; {self.unlabelled} older pointer line{'s' if self.unlabelled != 1 else ''} "
                "carry no label, so they are not counted"
            )
        return out

    def as_dict(self) -> dict[str, Any]:
        return {
            "named": self.named,
            "pixel": self.pixel,
            "unlabelled": self.unlabelled,
            "share_named": self.share_named,
            "sentence": self.sentence(),
        }


def _verb(line: str) -> str:
    """The first word of a recorded line, lowercased: the verb, if it is one."""
    text = str(line or "").strip()
    if not text:
        return ""
    return text.split(None, 1)[0].strip().strip("`*").rstrip(".,:").lower()


def tally(records: Iterable[Mapping[str, Any]]) -> Tally:
    """Count the labels in journal records, oldest or newest first - order is nothing.

    A record written before this field existed has no `by`; a pointer line among those
    is counted as unlabelled, never as either way. A record whose `by` says something
    this module does not know is also unlabelled: a label nobody can interpret is not
    evidence about how a line aimed.
    """
    named = pixel = unlabelled = 0
    for record in records:
        if not isinstance(record, Mapping):
            continue
        label = str(record.get("by") or "").strip().lower()
        if label == BY_NAME:
            named += 1
        elif label == BY_PIXEL:
            pixel += 1
        elif _verb(str(record.get("line") or "")) in POINTER_VERBS:
            unlabelled += 1
    return Tally(named=named, pixel=pixel, unlabelled=unlabelled)
