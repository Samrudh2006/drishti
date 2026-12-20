"""The pass a gate issues and an executor spends: one decision, one line, one use.

The gate decides, and the executor is where the decision has to be honoured. Between
the two there used to be only a call site: `EngineAdapter._refused` asked the gate, and
every other way of reaching `executor.execute` simply did not. `_remove_text` - the
recovery that clears text which landed in the wrong control - did not, so a model that
typed into a control that was not a field reached `press ctrl+a` and `press backspace`
with no gate, no question and no token, and `backspace` on content is in the destroy
class.

So a decision now leaves a mark on the command it was made about. `SafetyGate.finalize`
issues a pass for the exact bytes it allowed, the command carries the pass, and the
sink spends it once before anything is sent. A state-changing line that arrives without
one is refused there, whatever produced it and whatever it says about itself.

What this is not: a security boundary against code running inside the brain. It is a
boundary against the model's output, which is what a model controls - the same scope
`engine/personlock.py` states for itself.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from typing import Any

# How long an unspent pass stays good. A pass is spent in the same turn that issued
# it in the ordinary case; the bound exists so one left behind by a crash is not
# authority minutes later.
PASS_LIFETIME_S = 300.0


@dataclass(frozen=True)
class Pass:
    """One gate decision, as the sink reads it back when it spends the pass."""

    line: str
    verb: str
    action: str
    reason: str
    tier: str
    answer: str
    confirm_id: str
    at: float


class Passes:
    """The passes a gate has issued and nothing has spent yet."""

    def __init__(self, lifetime_s: float = PASS_LIFETIME_S) -> None:
        self._open: dict[str, Pass] = {}
        self.lifetime_s = float(lifetime_s)

    def issue(self, cmd: Any, verdict: Any, *, answer: str = "", confirm_id: str = "") -> str:
        """Record that the gate allowed this line, and return the pass to carry."""
        nonce = uuid.uuid4().hex
        self._open[nonce] = Pass(
            line=str(getattr(cmd, "as_written", "") or ""),
            verb=str(getattr(cmd, "verb", "") or ""),
            action=str(getattr(verdict, "action", "") or ""),
            reason=str(getattr(verdict, "reason", "") or ""),
            tier=str(getattr(verdict, "tier", "") or ""),
            answer=str(answer or ""),
            confirm_id=str(confirm_id or ""),
            at=time.monotonic(),
        )
        return nonce

    def spend(self, cmd: Any) -> Pass | None:
        """Take the pass this command carries, once, or None.

        The pass is removed before it is judged, so a line whose bytes do not match the
        bytes that were allowed spends it and gets nothing: one answer, one use.
        """
        nonce = str(getattr(cmd, "gate_pass", "") or "")
        if not nonce:
            return None
        held = self._open.pop(nonce, None)
        if held is None:
            return None
        if held.line != str(getattr(cmd, "as_written", "") or ""):
            return None
        if time.monotonic() - held.at > self.lifetime_s:
            return None
        return held

    def open_count(self) -> int:
        return len(self._open)

    def clear(self) -> None:
        self._open.clear()
