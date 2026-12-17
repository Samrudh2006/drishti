"""Our own core loop: capture, gate, decide, act, verify - and stop.

The vendored loop is one large object that owns a session, a queue, a model, a
client and a printer. Ours is a small loop over four injected pieces, so each part
can be replaced or tested alone:

    capture  -> frames
    gate     -> whether a frame is worth a decision (engine.gate)
    decide   -> a list of typed decisions for a frame and a task
    execute  -> one outcome per decision, verified

What the loop owns is the part that is easy to get wrong: the budget, the stop
conditions, the refusal accounting, and the trace. It stops on `done`, on a refusal
that cannot be retried, on the step budget, or when the user interrupts; and it never
reports a step as done because a decision was produced - only because the executor
verified it.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Protocol, Sequence

from .decide import Decision, Refusal
from .gate import ChangeCheck, Frame, needs_decision

MAX_STEPS = 40
MAX_REFUSALS = 3


class ModelTimeout(Exception):
    """The model did not answer inside the bound, so the task ends with a reason.

    Raised by the one place that reads a provider stream, caught by the loop, and
    turned into an ending a person can read. It carries the sentence rather than a
    code: a task that ends because nothing came back has to say so in words the
    person watching the pill can act on.
    """

    def __init__(self, sentence: str, *, waited: float, which: str) -> None:
        super().__init__(sentence)
        self.sentence = sentence
        self.waited = waited
        self.which = which


class Capture(Protocol):
    def newest(self) -> Frame | None: ...


@dataclass(frozen=True)
class Turn:
    """What the loop knows about the turn it is asking for.

    The loop is the one place that knows how far a run has got, so the turn
    number and the commands already confirmed come from here rather than from a
    counter in the adapter that would drift the first time a turn is retried.
    """

    turn: int
    max_turns: int
    confirmed: tuple[str, ...] = ()
    held: str = "none"
    feedback: tuple[str, ...] = ()


# A list or a generator: a decider may hand each line over as the model writes it,
# and the loop carries it out before asking for the next one.
Decide = Callable[[Frame, str, Sequence[str], Turn], Iterable[Decision | Refusal]]
Execute = Callable[[Decision], "Outcome"]


@dataclass
class Outcome:
    """What the executor says happened, and whether it verified it."""

    ok: bool
    verified: bool = False
    detail: str = ""
    shown: str | None = None  # what the field held afterwards, when it could be read
    # The safety gate refused this line, rather than the screen or the wire failing it.
    # A refusal like that is never treated as "already done", however often it repeats.
    safety: bool = False

    @property
    def counts(self) -> bool:
        """A step only counts when it worked and was checked."""
        return self.ok and self.verified


@dataclass(frozen=True)
class Step:
    """One line of the trace."""

    index: int
    summary: str
    ok: bool
    verified: bool
    detail: str = ""
    # What a `type` actually put in the field, and what the field showed afterwards
    # when the client could read it back. The done check compares these against the
    # literal the person asked for.
    typed: str | None = None
    shown: str | None = None
    # The line as the model wrote it, so a repeat of a step that already worked can be
    # told apart from a first attempt that failed.
    raw: str = ""

    def line(self) -> str:
        mark = "ok" if self.counts else ("unverified" if self.ok else "failed")
        return f"{self.index}. {self.summary} [{mark}]" + (f" - {self.detail}" if self.detail else "")

    @property
    def counts(self) -> bool:
        return self.ok and self.verified


@dataclass
class Run:
    """A whole turn: the task, the trace, why it stopped."""

    task: str = ""
    steps: list[Step] = field(default_factory=list)
    said: list[str] = field(default_factory=list)
    # Every command that went to the sink, in order, so the next turn can say
    # what was already confirmed and the model does not repeat it.
    confirmed: list[str] = field(default_factory=list)
    stopped: str = "budget"
    done_summary: str = ""
    # Why the run stopped, when the reason is more than the label.
    detail: str = ""
    # How many times a done was refused because the effect did not match the ask.
    unverified_dones: int = 0
    # How many times a repeat of a step that already worked was ignored.
    repeats: int = 0

    @property
    def finished(self) -> bool:
        return self.stopped == "done"

    @property
    def verified_steps(self) -> int:
        return sum(1 for step in self.steps if step.counts)

    def render(self) -> str:
        head = f"{self.task or 'task'}: {self.stopped}"
        lines = [head, *[step.line() for step in self.steps]]
        if self.done_summary:
            lines.append(f"done: {self.done_summary}")
        return "\n".join(lines)


TYPING_VERBS = frozenset({"type", "el_type"})


def _repeats_a_step_that_worked(run: Run, decision: Any) -> bool:
    """Whether this line is a repeat of one that already counted in this task."""
    raw = getattr(decision, "raw", "") or ""
    if not raw:
        return False
    return any(step.raw == raw and step.counts for step in run.steps[:-1])


def _as_change(value: Any) -> ChangeCheck:
    """A change check's answer, whichever shape the caller hands over.

    The engine's own check answers a ChangeCheck, which carries the reason. A caller
    that answers a bare True, False or None keeps the meaning it always had: None is
    "nothing could tell", and it is named as an unreadable screen because a caller
    that says nothing about the state has told us nothing about the screen either.
    """
    if isinstance(value, ChangeCheck):
        return value
    if value is None:
        return ChangeCheck(
            None,
            "unreadable",
            "I could not read the screen, so I did not mark it done",
            "I could not read the screen, so I cannot say it worked",
        )
    if value:
        return ChangeCheck(True, "changed", "the screen changed")
    return ChangeCheck(
        False,
        "unchanged",
        "the screen did not change",
        "the screen did not change, so I cannot say it worked",
    )


def unverified_typing(task: str, steps: list[Step]) -> str | None:
    """Why the typed text does not match what was asked, or None when it does.

    None also when the person gave no literal: there is nothing to compare, and a
    check that fires on absence would break the ordinary case.
    """
    from .textcheck import requested_text, typed_as_asked

    wanted = requested_text(task)
    if wanted is None:
        return None
    typed = [step.typed for step in steps if step.typed is not None]
    if not typed:
        return f"nothing was typed, and the request was to type {wanted!r}"
    for text in typed:
        if typed_as_asked(wanted, text):
            return None
    return f"typed {typed[-1]!r} but the request was {wanted!r}"


class EngineLoop:
    """The loop itself: no model, no client, no window - those are injected."""

    def __init__(
        self,
        *,
        capture: Capture,
        decide: Decide,
        execute: Execute,
        min_area: float = 0.004,
        max_steps: int = MAX_STEPS,
        max_refusals: int = MAX_REFUSALS,
        max_unverified_dones: int = 2,
        changed: Callable[[], bool | None] | None = None,
        verify: Callable[[str], float | None] | None = None,
        done_threshold: float = 0.5,
        still_wait: float = 0.0,
    ) -> None:
        self.capture = capture
        self.decide = decide
        self.execute = execute
        # Whether the screen has changed since the last action, as the caller can
        # see it: True, False, or None when it cannot tell (no newer frame arrived).
        # None is not a pass and not a change - a done on an unreadable screen ends
        # unverified, which is what the shipped loop does with no verdict too. When
        # the caller supplies nothing the check does not run, which is the old
        # behaviour and is why every loop test that predates this still passes.
        self.changed = changed
        # The done verdict: a probability that the screen supports the claim, or None
        # when nothing could judge it. None is unverified, never a pass - a missing
        # verdict is not evidence that the work happened. The threshold is the shipped
        # loop's own (0.5): below it the done goes back to the model.
        self.verify = verify
        self.done_threshold = float(done_threshold)
        self.min_area = min_area
        self.max_steps = max(1, max_steps)
        self.max_refusals = max(1, max_refusals)
        # A model that says done twice without doing the work is not going to do it
        # on the third try, and a loop that keeps asking is a hang with extra steps.
        self.max_unverified_dones = max(1, max_unverified_dones)
        # Repeats of a step that already worked are forgiven, but not forever: a model
        # that keeps repeating itself is stuck, and stuck has to look like stuck.
        self.max_repeats = 2
        # How long to wait for the screen to change before spending a turn on
        # "nothing moved". A screen that has not changed yet is ordinary: a window
        # opening, a page loading, an app redrawing a second later. Zero is the old
        # behaviour (look once, spend the turn), which is why every loop test that
        # predates this still passes; the adapter passes the session's own response
        # window, so a real run waits rather than concluding.
        self.still_wait = max(0.0, float(still_wait))
        self._interrupted: str = ""

    def _wait_for_change(self, base: Frame | None, current: Frame) -> Frame | None:
        """Look again until the screen changes, or the bound runs out.

        The bound is the same response window the done check uses, so a screen that
        genuinely never changes cannot hold the loop: when it expires the caller ends
        the run with the sentence it prints today. Polling rather than waiting on the
        ring keeps this usable with any Capture, including the one-frame double.
        """
        if self.still_wait <= 0.0:
            return None
        deadline = time.monotonic() + self.still_wait
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            time.sleep(min(0.05, left))
            frame = self.capture.newest()
            if frame is None:
                return None
            if frame is not current and needs_decision(frame, base, min_area=self.min_area):
                return frame

    def interrupt(self, reason: str = "user input") -> None:
        """Stop after the current step. A stop is a stop, not a crash."""
        self._interrupted = reason or "user input"

    def run(self, task: str) -> Run:
        run = Run(task=task)
        base: Frame | None = None
        refusals = 0
        steps = 0
        # How many turns were skipped because nothing on screen had moved. A run whose
        # turns were all skipped was never asked anything again: the model is not stuck
        # and the budget is not what ended it. The screen did not change, and that is
        # what the ending has to say.
        still = 0
        turns = 0
        while turns < self.max_steps:
            if self._interrupted:
                run.stopped = f"interrupted ({self._interrupted})"
                return run
            frame = self.capture.newest()
            if frame is None:
                run.stopped = "no frame"
                return run
            if not needs_decision(frame, base, min_area=self.min_area):
                # Nothing that matters moved. Look again before concluding: wait,
                # bounded, for the ring to hand over a frame that did change. A
                # skipped turn is not a turn spent - a person watching a slow window
                # should see the work continue, not the task die at six - and a screen
                # that genuinely never changes still ends with the sentence below.
                changed_frame = self._wait_for_change(base, frame)
                if changed_frame is None:
                    run.stopped = "no change in the turn budget"
                    run.detail = (
                        "the screen did not change after the last action, so the model was not asked "
                        f"again in {self.max_steps} turns"
                    )
                    return run
                frame = changed_frame
                still += 1
            turns += 1
            turn = Turn(turn=turns, max_turns=self.max_steps, confirmed=tuple(run.confirmed))
            decisions = self.decide(frame, task, run.said[-3:], turn)
            # A decider may be a list or a generator, and a generator hands each line
            # over as the model writes it. That is the point: the first action runs
            # while the rest of the plan is still coming, which is what the shipped
            # loop does and what this one used to undo by draining the reply first.
            # The wait above decides when a turn starts; this decides when, inside the
            # turn, a line may run - the two do not touch each other.
            # `taken` is what "nothing to do" is counted on, because a generator that
            # yielded nothing is not an empty list and does not look like one.
            taken = 0
            try:
                for decision in decisions:
                    taken += 1
                    if isinstance(decision, Refusal):
                        refusals += 1
                        steps += 1
                        run.steps.append(Step(steps, decision.summary(), False, False, decision.reason))
                        if refusals >= self.max_refusals:
                            run.stopped = "too many refusals"
                            return run
                        continue
                    if decision.verb == "done":
                        # Kept even when the claim is refused: the person is shown
                        # "Not verified: <what it claimed>", which is only possible if the
                        # claim is on the run.
                        run.done_summary = decision.text
                        mismatch = unverified_typing(task, run.steps)
                        if mismatch is not None:
                            # The work is not what was asked for. Refusing the done is
                            # right, but refusing it and ending there would leave the
                            # person with a half-done task and no chance to fix it, so
                            # the refusal goes back to the model as feedback first. A
                            # model that keeps claiming done without doing it is stopped
                            # rather than looped.
                            run.unverified_dones += 1
                            if run.unverified_dones >= self.max_unverified_dones:
                                run.stopped = "done with unverified text"
                                run.detail = mismatch
                                return run
                            run.said.append(f"Not done: {mismatch}. Do that, then say done.")
                            continue
                        # A task that says it is done without one line having gone
                        # out is a false success, and a false success is worse than
                        # a failure: it makes every other result untrustworthy.
                        if not any(step.counts for step in run.steps) and not run.said:
                            run.stopped = "done with nothing sent"
                            return run
                        if run.steps and not any(step.counts for step in run.steps):
                            # Every line this run sent was planned rather than posted, so
                            # the screen could not have changed because of it. The run
                            # planned what it was asked to plan and was never permitted to
                            # act: that is neither a success nor a failure, and it does not
                            # become done however the screen looks. The change check is not
                            # skipped - it simply cannot be evidence either way here, and
                            # this branch is what the check's answer means in a dry run.
                            run.stopped = "planned"
                            run.detail = "planned and did not act: nothing was sent, so the screen could not change"
                            return run
                        if self.changed is not None:
                            moved = _as_change(self.changed())
                            if moved.verdict is None:
                                # Nothing could tell whether the screen changed, and the
                                # sentence says which of the situations it was: no frame
                                # captured after the task arrived within the wait, or one
                                # that arrived and could not be read. Either way it is
                                # unverified, not a pass.
                                run.stopped = (
                                    "done with no newer frame"
                                    if moved.state == "no-newer-frame"
                                    else "done with an unreadable screen"
                                )
                                run.detail = moved.detail
                                return run
                            if moved.verdict is False:
                                if not any(step.counts for step in run.steps):
                                    # Nothing this run sent could have changed the screen:
                                    # a dry run's lines are planned, not posted. The check
                                    # still ran and still answered "the screen did not
                                    # change", which is correct. What changes is the name
                                    # of the outcome, because a run that was never
                                    # permitted to act did not fail and did not succeed -
                                    # it planned. The check is not skipped here; its
                                    # answer is simply not evidence against a claim that
                                    # nothing was allowed to make true.
                                    run.stopped = "planned"
                                    run.detail = "planned and did not act: nothing was sent, so the screen could not change"
                                    return run
                                # Nothing on screen changed since the last action, so the
                                # claimed effect is not there. Refused with the reason,
                                # and after two refusals the run ends unverified rather
                                # than asking a model that is not going to do it.
                                run.unverified_dones += 1
                                if run.unverified_dones >= self.max_unverified_dones:
                                    run.stopped = "done with an unchanged screen"
                                    run.detail = f"{moved.detail}, so I did not mark it done"
                                    return run
                                run.said.append(
                                    "Not done: the screen has not changed since your last action. "
                                    "Do the work, then say done."
                                )
                                continue
                        if self.verify is not None:
                            verdict = self.verify(decision.text)
                            if verdict is None:
                                # No verdict: nothing could judge the claim. The work may
                                # have happened, but nothing says so, and "nothing says so"
                                # is unverified rather than done.
                                run.stopped = "done with no verdict"
                                run.detail = "I could not check whether the screen shows it, so I did not mark it done"
                                return run
                            if verdict < self.done_threshold:
                                run.unverified_dones += 1
                                if run.unverified_dones >= self.max_unverified_dones:
                                    run.stopped = "done below the verifier's threshold"
                                    run.detail = "the screen does not show it yet, so I did not mark it done"
                                    return run
                                run.said.append(
                                    f"Not done: the screen scored {verdict:.2f}, so the effect is not there yet. "
                                    "Do the work, then say done."
                                )
                                continue
                        run.done_summary = decision.text
                        run.stopped = "done"
                        return run
                    if decision.verb in ("say", "note"):
                        run.said.append(decision.text)
                        continue
                    outcome = self.execute(decision)
                    run.confirmed.append(decision.raw or decision.summary())
                    steps += 1
                    run.steps.append(
                        Step(
                            steps,
                            decision.summary(),
                            outcome.ok,
                            outcome.verified,
                            outcome.detail,
                            typed=(decision.text or None) if decision.verb in TYPING_VERBS else None,
                            shown=outcome.shown,
                            raw=decision.raw or "",
                        )
                    )
                    if outcome.ok and not outcome.verified:
                        # The line went out and nothing was checked: a dry run's plan, a
                        # task-list note, a rectangle on the overlay. It is not an action,
                        # so it does not count, and it does not end the turn either - the
                        # rest of the plan still runs, and the run can only end unverified.
                        continue
                    if not outcome.counts:
                        # A model that does the work and then does it again is the ordinary
                        # way a person repeats themselves. When the repeat is of a line that
                        # already worked, and the refusal is the screen saying "already in
                        # that state" rather than the gate saying "not this", ending the task
                        # as failed tells the person their work did not happen when it did.
                        if not outcome.safety and _repeats_a_step_that_worked(run, decision):
                            run.repeats += 1
                            run.said.append(
                                f"That line was already done earlier in this task; the repeat was "
                                f"ignored ({outcome.detail}). If the work is finished, say done."
                            )
                            if run.repeats >= self.max_repeats:
                                run.stopped = "step failed"
                                run.detail = outcome.detail
                                return run
                            continue
                        # A step that did not work ends the turn: the retry ladder is the
                        # repair module's job, and inventing a second one here would mean
                        # two places that decide what "another route" means.
                        run.stopped = "step failed"
                        return run
            except ModelTimeout as exc:
                # Nothing came back from the model inside the bound. The task ends
                # here with the sentence the person is shown, rather than staying
                # active with no reason - which is what a hung provider call did.
                # Caught around the loop and not around the decider: a decider is a
                # generator that hands each line over as the model writes it, so
                # draining it first (list()) would undo the reason it is one.
                run.stopped = "no answer from the model"
                run.detail = exc.sentence
                return run
            finally:
                # The turn can end in the middle of the reply - a done, a refusal that
                # cannot be retried, a step that failed. Closing the decider there is
                # what closes the provider's stream, instead of leaving a model writing
                # a plan nobody is going to read.
                closer = getattr(decisions, "close", None)
                if callable(closer):
                    closer()
            if not taken:
                run.stopped = "nothing to do"
                return run
            base = frame
        if still and still >= self.max_steps - 1:
            run.stopped = "no change in the turn budget"
            run.detail = (
                f"the screen did not change after the last action, so the model was not asked again "
                f"in {self.max_steps} turns"
            )
            return run
        run.stopped = "budget"
        return run
