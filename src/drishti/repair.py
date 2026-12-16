"""Fixing its own mistakes: another route, a correction, and no plausible success.

A voice assistant that clicks wrong once makes the user explain themselves again,
and that is the failure this module exists for. Two halves:

* **Recovery** - when a step fails, read the error, work out which part failed, and
  try another route to the same outcome. The route ladder is the one the capture
  work already uses: the window path (a keyboard shortcut or a direct call), then
  the accessibility tree, then the browser's own protocol, then the pixels. The
  ladder is ordered by reliability, and the pixels come last because they can be
  wrong.
* **Correction** - when a step *succeeded at the wrong thing*, undo it and do it
  right, without being asked. Text typed into the wrong window is removed; the
  wrong track is stopped before the right one starts.

Three rules shape the code:

1. A retry is not a success until it is verified. `Recover` takes a `verify`
   callable and refuses to report success when verification says no, even if the
   route reported that it worked.
2. A correction always undoes before it redoes. Doing the right thing while the
   wrong thing is still on screen leaves both.
3. When nothing works, it says which step failed, which routes it tried and what
   the error actually said. Silence and a plausible-looking success are both worse
   than a clear failure.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Sequence

# The ladder, most reliable first. The pixels are last on purpose: they are the
# only route that can be confidently wrong.
ROUTES: tuple[str, ...] = ("window", "uia", "cdp", "keys", "pixels")

ROUTE_NAMES = {
    "window": "the app's own command",
    "uia": "the accessibility tree",
    "cdp": "the browser's protocol",
    "keys": "a keyboard shortcut",
    "pixels": "the screen pixels",
}


@dataclass(frozen=True)
class Failure:
    """One failed step: what it was trying to do, and what actually happened."""

    step: str
    route: str
    error: str

    def line(self) -> str:
        return f"{self.step} failed via {ROUTE_NAMES.get(self.route, self.route)}: {self.error}"


# What an error usually means, and what to do about it.
_KINDS: tuple[tuple[str, str, str], ...] = (
    (
        r"not found|no such element|no element|unknown element|cannot find",
        "missing",
        "the thing it looked for is not there any more, so the tree has to be read again",
    ),
    (
        r"stale|detached|removed from the (tree|page)|element is gone",
        "stale",
        "the screen changed after it was read, so the element it held is out of date",
    ),
    (
        r"focus|not foreground|behind another window|not active",
        "focus",
        "the window it acted on was not the front window, so the action went nowhere",
    ),
    (
        r"timed out|timeout|did not appear|still loading",
        "slow",
        "the thing did not appear in time; it may appear with a longer wait",
    ),
    (
        r"denied|permission|elevation|administrator|UAC",
        "blocked",
        "this needs rights the session does not have, and no retry route fixes that",
    ),
    (
        r"not supported|unsupported|no such method",
        "unsupported",
        "this route cannot do that at all, so another route has to carry it",
    ),
)


def classify(error: str) -> tuple[str, str]:
    """(kind, why) for an error message. Unknown errors are 'unknown', not guessed."""
    text = (error or "").lower()
    for pattern, kind, why in _KINDS:
        if re.search(pattern, text, re.IGNORECASE):
            return kind, why
    return "unknown", "the error does not match anything known, so the next route is the honest move"


@dataclass(frozen=True)
class Diagnosis:
    """What went wrong, whether another route can help, and which one."""

    kind: str
    why: str
    retryable: bool
    next_route: str = ""


def diagnose(failure: Failure) -> Diagnosis:
    """Which part failed and what to try instead."""
    kind, why = classify(failure.error)
    if kind == "blocked":
        # A permission refusal is not a routing problem. Asking the user to approve
        # elevation is honest; retrying through four routes is not.
        return Diagnosis(kind, why, False)
    remaining = _after(failure.route)
    if not remaining:
        return Diagnosis(kind, why, False)
    return Diagnosis(kind, why, True, remaining[0])


def _after(route: str) -> list[str]:
    if route not in ROUTES:
        return list(ROUTES)
    return list(ROUTES[ROUTES.index(route) + 1 :])


@dataclass
class Outcome:
    """What a route reported, and whether the step is really done."""

    ok: bool
    error: str = ""
    detail: str = ""


@dataclass
class RepairResult:
    """The end of a step: what worked, what was tried, and what to say."""

    ok: bool
    route: str
    said: str
    attempts: list[Failure] = field(default_factory=list)

    @property
    def recovered(self) -> bool:
        return self.ok and bool(self.attempts)


# How a step is carried out on one route, and how the result is checked.
Execute = Callable[[str, str], Outcome]
Verify = Callable[[str], bool]


class Recover:
    """Runs a step down the route ladder until it is done *and* verified."""

    def __init__(
        self,
        execute: Execute,
        verify: Verify,
        *,
        start: str = "window",
        max_attempts: int = len(ROUTES),
        journal: object | None = None,
    ) -> None:
        self.execute = execute
        self.verify = verify
        self.start = start
        self.max_attempts = max(1, max_attempts)
        # A mistake journal, if one is passed, reorders the ladder: the route that
        # worked for this shape of command last time is tried first.
        self.journal = journal

    def _order(self, step: str) -> list[str]:
        if self.journal is not None:
            preferred = self.journal.preferred(step)  # type: ignore[attr-defined]
            if preferred:
                return [str(route) for route in preferred]
        return [self.start, *_after(self.start)]

    def run(self, step: str) -> RepairResult:
        attempts: list[Failure] = []
        order = self._order(step)
        route = order[0] if order else self.start
        tried: set[str] = set()
        for _ in range(self.max_attempts):
            if route in tried:
                break
            tried.add(route)
            outcome = self.execute(step, route)
            if outcome.ok and self.verify(step):
                self._remember(step, attempts, route)
                said = f"{step}: done via {ROUTE_NAMES.get(route, route)}."
                if attempts:
                    said = (
                        f"{step}: done via {ROUTE_NAMES.get(route, route)}, after "
                        f"{len(attempts)} failed attempt{'s' if len(attempts) > 1 else ''}."
                    )
                return RepairResult(True, route, said, attempts)
            error = outcome.error or ("the step reported success but the screen did not change" if outcome.ok else "no reason given")
            failure = Failure(step, route, error)
            attempts.append(failure)
            diagnosis = diagnose(failure)
            if not diagnosis.retryable:
                return RepairResult(False, route, self.give_up(step, attempts, diagnosis.why), attempts)
            route = self._next(order, route, diagnosis.next_route)
        return RepairResult(False, route, self.give_up(step, attempts, ""), attempts)

    def _next(self, order: Sequence[str], route: str, fallback: str) -> str:
        """The next route in the journal's order, else the diagnosis's suggestion."""
        if route in order:
            index = order.index(route)
            if index + 1 < len(order):
                return order[index + 1]
        return fallback

    def _remember(self, step: str, attempts: Sequence[Failure], worked: str) -> None:
        """Record which route failed and which worked, for the next time."""
        if self.journal is None or not attempts:
            return
        last = attempts[-1]
        try:
            self.journal.record(step, failed_route=last.route, worked_route=worked)  # type: ignore[attr-defined]
        except (OSError, ValueError):
            # A journal that cannot be written is not a reason to fail the step.
            return

    def give_up(self, step: str, attempts: Sequence[Failure], why: str) -> str:
        """What it says when it cannot: the step, the routes, and the real error."""
        lines = [f"I could not do this: {step}."]
        for failure in attempts:
            lines.append(f"- {failure.line()}")
        if why:
            lines.append(why.capitalize() + ".")
        lines.append("Nothing else was changed.")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# Correcting a mistake it already made
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Correction:
    """Undo the wrong thing, then do the right one, then check."""

    what: str
    undo: tuple[str, ...]
    redo: tuple[str, ...]

    def render(self) -> str:
        steps = [f"undo: {step}" for step in self.undo] + [f"do: {step}" for step in self.redo]
        return f"{self.what}\n" + "\n".join(f"  {step}" for step in steps)


def wrong_window_typed(text: str, *, wrong: str, right: str) -> Correction:
    """Text went into the wrong window: take it out, then put it where it belongs.

    Select-all then delete is the undo that works in every text field, and it is
    only safe because the wrong window is focused first: deleting in whatever
    window happened to be in front would be a second mistake.
    """
    return Correction(
        what=f"typed {text!r} into {wrong} instead of {right}",
        undo=(f"focus {wrong}", "select all", "delete"),
        redo=(f"focus {right}", f"type {text!r}"),
    )


def wrong_track_started(started: str, wanted: str, *, app: str = "") -> Correction:
    """The wrong thing started playing: stop it before starting the right one."""
    where = f" in {app}" if app else ""
    return Correction(
        what=f"started {started!r} instead of {wanted!r}{where}",
        undo=("stop playback",),
        redo=(f"search{where} for {wanted!r}", "play"),
    )


@dataclass
class CorrectionResult:
    ok: bool
    said: str
    undone: list[str] = field(default_factory=list)
    redone: list[str] = field(default_factory=list)


class Fix:
    """Carries out a correction: undo, redo, verify. Any failure stops it and says so."""

    def __init__(
        self,
        perform: Callable[[str], Outcome],
        verify: Callable[[Correction], bool],
    ) -> None:
        self.perform = perform
        self.verify = verify

    def apply(self, correction: Correction) -> CorrectionResult:
        undone: list[str] = []
        redone: list[str] = []
        for step in correction.undo:
            outcome = self.perform(step)
            if not outcome.ok:
                return CorrectionResult(
                    False,
                    f"I could not undo it: {step} failed ({outcome.error or 'no reason given'}). "
                    "I stopped rather than leaving it half corrected.",
                    undone,
                    redone,
                )
            undone.append(step)
        for step in correction.redo:
            outcome = self.perform(step)
            if not outcome.ok:
                return CorrectionResult(
                    False,
                    f"The undo worked, but {step} failed ({outcome.error or 'no reason given'}). "
                    f"{correction.what} is undone; the right one is not done.",
                    undone,
                    redone,
                )
            redone.append(step)
        if not self.verify(correction):
            return CorrectionResult(
                False,
                f"I undid it and did it again, but the result does not look right, so I am not "
                f"calling it fixed. {correction.what}.",
                undone,
                redone,
            )
        return CorrectionResult(True, f"Fixed: {correction.what}. It is right now.", undone, redone)


def explain_failure(failure: Failure) -> str:
    """One line a person can act on: what failed, on which route, and what it said."""
    kind, why = classify(failure.error)
    return f"{failure.line()}\nThat looks like {kind}: {why}."
