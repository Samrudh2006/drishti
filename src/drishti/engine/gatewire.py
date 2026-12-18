"""Our gate: the safety decision, told what the client says is really held down.

The gate's own held set holds only keys it approved. The client reports what is
really down, and after a desync (a reconnect with cmd still down, the set
cleared on Paused or Listening) either one can miss a key. A key either of them
holds counts, so `press delete` under a reported cmd asks the user the way
`press cmd+delete` would.

The decision itself is still the vendored SafetyGate's. What is ours here is the
reported-key reading, the union rule, the confirmation round-trip and the
finished event.
"""

from __future__ import annotations

from typing import Any

from drishti.engine import confirmwire
from drishti.engine.safety import MODIFIER_KEYS, SafetyGate

__all__ = ["ClientGate", "reported_keys"]

def reported_keys(state: Any) -> set[str]:
    """Keys the client says are down, named the way the gate names them.

    A report the gate cannot read counts as every modifier held: a broken
    report must make the gate ask more, never less.
    """
    names = (state or {}).get("held") or []
    if not isinstance(names, list) or not all(isinstance(k, str) for k in names):
        return set(MODIFIER_KEYS)
    return {"mouse" if k.startswith("mouse") else k for k in names}


class ClientGate(SafetyGate):
    """A safety gate that also believes what the client reports."""

    def __init__(self, session: Any, decider: Any) -> None:
        self.s = session
        cfg = session.cfg
        live = session.mode != "dry-run"
        super().__init__(
            decider,
            live=live,
            confirm=self.ask,
            threshold=cfg.risk_threshold,
            timeout_s=cfg.risk_timeout_s,
            # risk_check = "off" applies to dry runs only. In background and
            # drive mode a send, delete, purchase, payment or credential is
            # always risk-checked, whatever the config file says.
            mode=cfg.risk_check if not live else "mutating",
            confirmations=getattr(session, "confirmations", True),
            platform=getattr(session, "platform", None),
            fast_path=cfg.risk_fast_path,
            # The per-app permission levels this session reads (engine/appperms.py).
            permissions=getattr(session, "app_permissions", None),
        )
        self.held = session.held
        self.desktop_app = lambda: str(
            (getattr(session, "target_app", None) if session.mode == "background" else None)
            or session.state.get("frontmost_app") or ""
        )
        if getattr(session, "tasks", None) is not None:
            self.audit_preference = lambda reason: session.tasks.audit_approval(
                reason, getattr(session, "line_task", None)
            )

    def reported_held(self) -> set[str]:
        return reported_keys(self.s.state)

    def held_keys(self, held: Any = ()) -> set[str]:
        return super().held_keys(set(held) | self.reported_held())

    def mouse_held(self, held: Any = ()) -> bool:
        return super().mouse_held(set(held) | self.reported_held())

    async def ask(self, cmd: Any, verdict: Any) -> bool:
        return await confirmwire.ask(self.s, cmd, verdict, self.held)

    async def finalize(self, cmd: Any, verdict: Any) -> Any:
        ordered = self.ordered_verdict(cmd, verdict)
        s = self.s
        await s.emit(
            "computer.safety.finished",
            cmd_id=s.cmd_id,
            outcome="block" if ordered.action == "deny" else ordered.action,
            risk=ordered.risk,
            reason=ordered.reason,
        )
        return await super().finalize(cmd, ordered)
