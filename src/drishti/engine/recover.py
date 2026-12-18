"""Per line: stop, or recover, but never carry on as if the line ran.

The vendored session stops or recovers on each line, and it is right to: the lines
after a failed one were planned on it having run, so continuing would type into the
previous app or click a dialog that never opened.

Two answers, and the error decides which:

* **retry** - only for errors that say "that did not land, try again": a stale target
  (the screen moved between the read and the click), a missing acknowledgement (the
  client never said it ran it). One retry, on a fresh frame, and never the same line
  twice in a row without the screen having been re-read.
* **stop** - for everything else, with the client's own error kept in the reason, so the
  user is told what happened rather than that something happened.

A refusal that comes from our own rules (Guide mode, a drawing limit, the safety gate)
is a third case: it stops the turn, because those lines were never meant to run.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# Errors that mean "that did not land", not "that must not happen".
RETRYABLE = frozenset(
    {
        "stale_target",
        "no_ack",
        "timeout",
        "dry_run_only",
        "element_moved",
    }
)

MAX_RETRIES = 1

# The screen failures worth another route rather than another attempt: the control was
# gone, greyed out or something else by the time the line went out. A fresh look can
# change the answer to every one of them, which is what makes them worth a turn.
REPLANNABLE = frozenset(
    {
        "element_moved",
        "element_disabled",
        "element_gone",
        "off_target_element",
        "control_changed",
    }
)

# Waits between attempts. Small enough not to be felt on the first try, capped so a
# client that is not answering cannot hold a turn open by being retried.
BASE_BACKOFF_S = 0.35
MAX_BACKOFF_S = 5.0

# The three answers a failure can have. The reference names five - stop, retry, replan
# on a fresh snapshot, surface a notice, ask for more context - and the last two are left
# out because nothing in our loop produces them; a name with no producer is a branch
# nobody runs, which is the kind of dead code this engine keeps deleting. They are the whole set the loop acts on: a
# failure it cannot place is `stop`, and a name nothing produces would be the kind of
# dead branch this engine keeps finding and deleting.
RETRY = "retry"
REPLAN = "replan"
STOP = "stop"
ACTIONS = (RETRY, REPLAN, STOP)


def backoff_for(attempt: int) -> float:
    """How long to wait before the attempt numbered `attempt` (1 is the first retry)."""
    if attempt <= 0:
        return 0.0
    return float(min(MAX_BACKOFF_S, BASE_BACKOFF_S * (2 ** (attempt - 1))))


@dataclass(frozen=True)
class Verdict:
    """What to do about one failed line, with the attempt and the wait on the object.

    The reason, the attempt number and the wait are decided where the failure is known
    and travel with it, so nothing downstream has to infer them from a count or a
    sentence. `note` is the one line the planner reads next turn, and it is empty for a
    stop: there is no next turn to read anything.
    """

    action: str  # retry | replan | stop
    reason: str = ""
    attempt: int = 0
    wait_s: float = 0.0
    note: str = ""

    @property
    def retry(self) -> bool:
        return self.action == RETRY

    @property
    def replan(self) -> bool:
        return self.action == REPLAN

    @property
    def stop(self) -> bool:
        return self.action == STOP


def classify(
    named: str,
    detail: str,
    *,
    refused: bool = False,
    safety: bool = False,
    attempt: int = 0,
    note: str = "",
) -> Verdict:
    """What a failure means, from the failure itself.

    A refusal from our own rules stops: those lines were never meant to run, so asking
    again asks for the same refusal. A wire failure retries once, because "that did not
    land" is what it says. A screen failure replans, because another attempt at the same
    dead control is a click that fails again. Anything unclassified stops with its own
    words: a recovery invented for an unknown reason is a run that keeps going for a
    cause nobody can state.
    """
    text = (detail or "").strip()
    code = text.split(":", 1)[0].strip().lower()
    if safety or refused:
        return Verdict(STOP, reason=text or "the line was refused before it was sent")
    if code in RETRYABLE:
        if attempt >= MAX_RETRIES:
            return Verdict(STOP, reason=f"{code}: already retried once, so stopping", attempt=attempt)
        return Verdict(RETRY, reason=text or code, attempt=attempt + 1, wait_s=backoff_for(attempt + 1), note=note)
    if code in REPLANNABLE:
        return Verdict(REPLAN, reason=text or code, attempt=attempt, note=note)
    return Verdict(STOP, reason=text or "the line did not work")


@dataclass
class Recovery:
    """Counts the retries so a line cannot be retried forever."""

    retries: dict[str, int] = field(default_factory=dict)

    def reset(self) -> None:
        self.retries.clear()

    def judge(self, decision: Any, error: str) -> Verdict:
        """Retry a transient failure once; stop for anything else."""
        reason = (error or "").strip()
        code = reason.split(":", 1)[0].strip().lower()
        key = _key(decision)
        if code in RETRYABLE and self.retries.get(key, 0) < MAX_RETRIES:
            self.retries[key] = self.retries.get(key, 0) + 1
            return Verdict("retry", f"{code}: retrying once on a fresh look at the screen")
        if code in RETRYABLE:
            return Verdict("stop", f"{code}: already retried once, so stopping")
        return Verdict("stop", reason or "the client refused the line")


def _key(decision: Any) -> str:
    summary = getattr(decision, "summary", None)
    if callable(summary):
        return str(summary())
    return str(getattr(decision, "raw", decision))
