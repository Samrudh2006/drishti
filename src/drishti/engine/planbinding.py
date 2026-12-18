"""A yes is about the plan that was shown, not about whatever runs next.

A plan is shown, a person says yes, and then the run starts. Between those two moments
the plan can change: the model is asked again and answers differently, a repair rewrites
the remaining steps after a failure, a target is renumbered by a new element table, or a
line's argument comes out different from the one on screen. Every one of those is a run
that is not the thing that was approved, and approving a plan that then runs something
else is worse than not showing a plan at all.

So the approval carries the plan's hash, and the hash is over the plan's own content:
the steps in order, each canonicalised (whitespace collapsed, so two spellings of one
line are one line) and hashed together. Three checks follow from that, and each one is
tested against its own refusal:

* **The approval is bound to the hash it was given.** An `Approval` whose digest does
  not match its own steps is not an approval of those steps, and it covers nothing.
* **A line that is not in the approved plan does not run.** Not a different step, not a
  changed target, not a changed argument: a line is either one the person saw or it is
  refused with the reason.
* **A line runs no more times than the plan showed it.** A plan that says one `click #3`
  is not permission for five.

What this does not claim: that the plan was a good plan. This module is about the
identity of the plan, and nothing about its content being wise.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

# A plan this engine will not show at all is not an approval of anything.
REFUSED_DIGEST = ""


def canonical(line: str) -> str:
    """One step, in the form the hash and the comparison both use.

    Whitespace is collapsed and the ends are trimmed, because a line that differs only
    in spacing is the same line; nothing else is normalised, because a different
    argument is a different step and the whole point is to notice it.
    """
    return " ".join((line or "").split())


def digest(steps: Iterable[str]) -> str:
    """The plan's hash: its canonical steps, in order, joined and hashed."""
    body = "\n".join(canonical(step) for step in steps)
    return hashlib.sha256(body.encode("utf-8")).hexdigest() if body else REFUSED_DIGEST


@dataclass
class Approval:
    """A plan a person said yes to, and the lines that may therefore run."""

    task: Any
    steps: tuple[str, ...]
    digest: str
    # How many times each line may still run, counted down as they do.
    _left: Counter[str] = field(default_factory=Counter, repr=False)

    def __post_init__(self) -> None:
        self.steps = tuple(canonical(step) for step in self.steps)
        self._left = Counter(self.steps)

    @property
    def bound(self) -> bool:
        """Whether the hash is the hash of these steps. A plan that changed after the
        person approved it is not bound to that approval, and covers nothing."""
        return bool(self.digest) and self.digest == digest(self.steps)

    def check(self, line: str) -> str:
        """'' when this line may run, or the sentence that says why it may not."""
        if not self.bound:
            return "the plan changed after you approved it, so nothing from it was run"
        wanted = canonical(line)
        if not wanted:
            return "that line is empty, so it is not a step of the plan you approved"
        if wanted not in self._left:
            return f"'{wanted[:120]}' is not in the plan you approved, so it was not run"
        if self._left[wanted] <= 0:
            return f"the plan you approved has '{wanted[:120]}' fewer times than this run asked for"
        return ""

    def took(self, line: str) -> None:
        """Count one use of a line, after it was allowed to run."""
        wanted = canonical(line)
        if wanted in self._left:
            self._left[wanted] -= 1

    def covers(self, line: str) -> bool:
        return self.check(line) == ""


def shown(task: Any, steps: Sequence[str]) -> Approval:
    """The approval a shown plan would carry, before anyone has answered."""
    return Approval(task=task, steps=tuple(steps), digest=digest(steps))
