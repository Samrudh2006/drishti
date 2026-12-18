"""One more look at the screen when a line fails, instead of the end of the task.

A turn is a plan, and every line after a failed one was written on it having run: a
form that did not open, a control that was greyed out, a button that was something
else by the time the line went out. Dropping the rest of the plan and ending there is
safe, and it is what this loop did, but it leaves the person with a half-done job, a
reason they cannot act on, and no way to tell whether the plan was wrong or the
screen was.

The line itself is not retried here. That is `recover`'s one retry, on a fresh frame,
and a second attempt at the same dead control is a click that fails again. What this
module decides is whether the *task* gets another look: the rest of the plan is
dropped, the model is told in words which line failed and why, that the lines after
it were written on it having worked, and it is asked for another route to the same
result. That is the whole of it, and it is one sentence and one turn.

Three things are never repaired, and each is the ending the loop had before this
module existed:

* **a refusal from our own rules** - the safety gate, Guide mode, a plan waiting for
  a go, a line with no element table. Those lines were never meant to run, so asking
  again asks for the same refusal;
* **a wire failure** - no client, no acknowledgement, a timeout. Another route does
  not fix a client that is not there, and the line may already have landed;
* **a failure nobody has named here**. A repair invented for an unknown reason is a
  run that keeps going for a cause no one can state, so an unclassified error keeps
  the ending it had.

The budget is per run rather than per line, and every repair spends a turn from the
loop's own budget, so a repair cannot extend a run past the limit the person set.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .recover import RETRY, Verdict, classify

# The failures the screen produces: the control was not there any more, was greyed
# out, was something else by the time the line went out, or the app had moved on.
# A fresh look at the screen can change the answer to every one of them, which is
# what makes them worth a turn; a failure the screen did not produce is not here.
REPAIRABLE = frozenset(
    {
        "stale_target",
        "element_moved",
        "control_changed",
        "element_disabled",
        "element_gone",
        "off_target_element",
    }
)

# Two looks per run. One repair is a plan that was wrong once; three is a model
# guessing, and the budget it is guessing inside is the person's patience.
DEFAULT_BUDGET = 2

_CODE = re.compile(r"[:\s(]")


def code_of(detail: str) -> str:
    """The error code a failure starts with, read the way `recover` reads it.

    Our own errors and the client's both begin with a snake_case code and a colon
    ("element_disabled: that element is disabled right now"), and a control the guard
    refused carries its state in brackets after the code ("control_changed (moved):
    ..."). Anything that does not start that way is unclassified, and unclassified
    means "not here".
    """
    head = _CODE.split((detail or "").strip(), maxsplit=1)[0].strip().lower()
    if not head or not head.replace("_", "").isalnum():
        return ""
    return head


def reason_of(detail: str) -> str:
    """The part of a failure a person reads: the sentence after the code."""
    text = (detail or "").strip()
    _, _, rest = text.partition(":")
    reason = rest.strip().rstrip(".")
    return reason or text.rstrip(".")


def sentence(named: str, detail: str) -> str:
    """What the model is told when its plan lost a step.

    Three things, and each one is there because its absence costs a run: which line
    failed and why, that the lines after it were dropped rather than run against a
    screen that never got there, and that the next attempt has to be another route.
    `named` is the caller's, already with any typed text withheld, because this
    sentence is kept in the trace and shown in the pill.
    """
    line = named or "the line before this"
    return (
        f"{line} did not work: {reason_of(detail)}. "
        "The lines after it in that plan were written on it having worked, so I dropped them "
        "instead of running them. Take another route to the same result: read the screen again, "
        f"use a different control, or use another way into the same place. Do not repeat {line}."
    )


@dataclass
class Repairs:
    """How many more looks a run may take, and which failures already had one."""

    budget: int = DEFAULT_BUDGET
    taken: int = 0
    done: set[tuple[str, str]] = field(default_factory=set)

    def consider(self, named: str, detail: str, *, refused: bool = False, safety: bool = False) -> Any:
        """The sentence to send back, or None when the run ends as it would have.

        None is the answer for a refusal from our own rules, for a failure nothing
        here has classified, for a line that already had its repair the same way, and
        for a run that has spent its budget. Every one of those is the ending the loop
        had before this module existed, which is what keeps this additive: a repair is
        only ever an extra turn that a named failure bought.
        """
        if safety or refused:
            return None
        code = code_of(detail)
        if code not in REPAIRABLE:
            return None
        # The decision itself belongs to `recover`, which is the one place that knows
        # what a failure means: retry once for a line that did not land, replan for a
        # screen that moved, stop for anything else. What lives here is the budget and
        # the memory of which line already had its look.
        key = (named, code)
        if key in self.done:
            # The same line failed the same way after it was already given another
            # look. The route did not change, and a third telling is a model pressing
            # the same dead control with more words around it.
            return None
        if self.taken >= max(0, self.budget):
            return None
        self.done.add(key)
        self.taken += 1
        verdict = classify(named, detail, note=sentence(named, detail))
        if verdict.retry:
            # A line that did not land is asked for again on a fresh look, and the
            # wait before that look is on the verdict rather than inferred here.
            verdict = Verdict(
                RETRY,
                reason=verdict.reason,
                attempt=verdict.attempt,
                wait_s=verdict.wait_s,
                note=(
                    f"{named or 'the line before this'} did not land: {reason_of(detail)}. "
                    "It was not run again: look at the screen and take another route."
                ),
            )
        if verdict.stop:
            # The ending the loop had before this module existed.
            return None
        return verdict
