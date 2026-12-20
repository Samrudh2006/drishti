"""A second opinion nobody consults: do not wire these in.

Two rules live here - "the typing landed exactly once" and "the window changed before a
done" - and both are already enforced where they are acted on: the actor's own read-back
(`actor.py`, `TypingMismatch` and `readback.MATCH/DIFFERS`) and `done_needs_change` in the
engine. Wiring these would put two implementations of "did the typing land" side by side,
and two implementations of one rule drift: one of them starts answering a slightly
different question and nothing says which is right.

Kept rather than deleted because `tests/test_post_action_verify.py` is the record that
this was considered. A deletion removes the record and the next person derives it again.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class VerifyResult:
    ok: bool
    state: str
    reason: str


def verify_typed_once(*, before: str | None, after: str | None, expected: str) -> VerifyResult:
    if after is None:
        return VerifyResult(ok=False, state="unobserved", reason="could not read field value back")
    prior = before or ""
    if after == prior:
        return VerifyResult(ok=False, state="unchanged", reason="field value did not change after typing")
    if not expected:
        return VerifyResult(ok=False, state="mismatch", reason="expected text is empty")
    delta = after.count(expected) - prior.count(expected)
    if delta == 1:
        return VerifyResult(ok=True, state="ok", reason="typed once")
    if delta >= 2:
        return VerifyResult(ok=False, state="duplicated", reason=f"typed {delta} times instead of once")
    return VerifyResult(ok=False, state="mismatch", reason="expected text not found in field value")


def can_report_done(*, window_changed: bool) -> VerifyResult:
    if not window_changed:
        return VerifyResult(ok=False, state="unchanged", reason="window did not change; refusing to report done")
    return VerifyResult(ok=True, state="ok", reason="window changed")
