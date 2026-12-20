"""The executor a loop is given, with the gate at the place a line is sent.

The ask belongs where a person answers it, and the gate still asks there. What was
missing is the other half: nothing made the executor check that the ask had happened.
`EngineAdapter._refused` asked, and it was one call site among several - `_remove_text`
reached `self.executor.execute` twice without it - and `EngineAdapter._gate` answers
None when no session gate is attached, which is the default.

So this wrapper is the object the loop is handed, and the raw sink stays private to the
two places that build it. A state-changing line arrives here carrying the pass the gate
issued for its exact bytes (`engine/gatepass.py`); the wrapper spends that pass once and
refuses the line if there is nothing to spend. It takes no verdict, because a parameter
that let a caller say "this one is fine" would be the arrangement this replaces.

What it cannot do is stop code inside the brain: a patched build, a hostile local
process, or a sink constructed behind the loop's back is outside it, exactly as
`engine/personlock.py` says of its own scope. What it does stop is the model's output -
the one thing a model controls - reaching the machine unasked.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from drishti.act.executor import ExecResult

from .commands import MUTATING

NO_PASS = "no_gate_pass: this line would change something and no gate decision is recorded for it, so it was not sent"


class GatedSink:
    """A sink with one rule in front of it, and no way to ask for an exception."""

    def __init__(self, sink: Any, gate: Any = None, session: Any = None, runs_dir: str = "") -> None:
        object.__setattr__(self, "_sink", sink)
        object.__setattr__(self, "_gate", gate)
        object.__setattr__(self, "_session", session if session is not None else getattr(sink, "s", None))
        object.__setattr__(
            self,
            "_record_from",
            _journal_hook(object.__getattribute__(self, "_session"), str(runs_dir or "")),
        )

    # -- what the loop is given --------------------------------------------

    @property
    def wrapped(self) -> Any:
        """The sink underneath. For construction and tests, never for the loop."""
        return self._sink

    async def execute(self, cmd: Any, frame: Any = None) -> ExecResult:
        verb = str(getattr(cmd, "verb", "") or "")
        if verb in MUTATING:
            spent = self._spend(cmd)
            if spent is None:
                self._write(cmd, action="deny", reason=NO_PASS, verb=verb)
                return ExecResult(cmd, error=NO_PASS, safety=True)
            self._write(
                cmd,
                action="allow",
                reason=spent.reason,
                verb=spent.verb,
                tier=spent.tier,
                answer=spent.answer,
                confirm_id=spent.confirm_id,
            )
        result: ExecResult = await self._sink.execute(cmd, frame)
        return result

    # -- the pass ----------------------------------------------------------

    def _spend(self, cmd: Any) -> Any:
        gate = self._gate
        if gate is None:
            return None
        passes = getattr(gate, "passes", None)
        if passes is None:
            return None
        return passes.spend(cmd)

    # -- the record --------------------------------------------------------

    def _write(
        self,
        cmd: Any,
        *,
        action: str,
        reason: str,
        verb: str,
        tier: str = "",
        answer: str = "",
        confirm_id: str = "",
    ) -> None:
        """Write what the gate decided about this line, with the bytes it was about.

        The line is `as_written`: the exact text the decision was made about, not a
        rendering of it. That is what makes "who approved this press" a fact a later
        reader can check rather than an inference from a sentence.
        """
        record = self._record_from
        if record is None:
            return
        written = str(getattr(cmd, "as_written", "") or "")
        try:
            record(
                {
                    "line": written,
                    "sent": action == "allow",
                    "detail": reason,
                    "by": "gate",
                    "action": {
                        "safety": {
                            "action": action,
                            "reason": reason,
                            "verb": verb,
                            "tier": tier,
                            "answer": answer,
                            "confirm_id": confirm_id,
                            "as_written": written,
                        }
                    },
                }
            )
        except OSError:
            # A folder that cannot be written is not a reason to refuse the work. The
            # record is a record of the work, not a condition of it - the same rule
            # `ClientSink._journal` states for the action journal.
            return

    # -- everything else belongs to the sink -------------------------------

    def __getattr__(self, name: str) -> Any:
        return getattr(object.__getattribute__(self, "_sink"), name)

    def __setattr__(self, name: str, value: Any) -> None:
        if name.startswith("_"):
            object.__setattr__(self, name, value)
        else:
            # The session sets `stopping` on the object it is given, and the sink reads
            # it from itself. Forwarding the write keeps the one wire.
            setattr(self._sink, name, value)


def _journal_hook(session: Any, runs_dir: str = "") -> Any:
    """Where a decision is written down, or None when there is nowhere to keep it.

    Two entry points, one record. The window path has a session and reads the folder off
    its config; `drishti run` in a terminal has no session at all, which is why it used
    to write no safety record while the window did - the asymmetry is closed by passing
    the folder in rather than by leaving one path unrecorded.
    """
    from .journal import Journal

    cfg = getattr(session, "cfg", None)
    folder = str(runs_dir or getattr(cfg, "runs_dir", "") or "").strip()
    if not folder:
        return None
    try:
        return Journal(Path(folder) / "journal.jsonl").record_from
    except OSError:
        return None
