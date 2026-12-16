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


@dataclass(frozen=True)
class Verdict:
    """What to do about one failed line."""

    action: str  # retry | stop
    reason: str

    @property
    def retry(self) -> bool:
        return self.action == "retry"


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
