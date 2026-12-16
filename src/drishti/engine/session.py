"""Our engine as a session brain: the client's hooks, on top of our loop.

`SessionBrain` is the vendored loop plus the things a live session needs - a stop the
user can press, the app in front, the app being targeted, the recording a session
keeps. This is the same list on our engine, and it is deliberately explicit: each hook
below says what it answers and where the answer comes from.

It is not the default and it is not wired into the server yet. It exists so the hooks
can be implemented and tested against a fake session, and so the next commit is a
switch rather than a rewrite.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .adapter import OurBrain
from .flight import Flight
from .policy import StrokeBudget, guide_refusal
from .recover import Recovery
from .wire import Wire


@dataclass
class SessionOurBrain(OurBrain):
    """Our engine with the session hooks the client needs."""

    # Arguments a session passes that our engine does not use. They are dropped here
    # rather than at the call site, so the session can build either engine with one
    # line and no branching.
    UNUSED = ("pointer", "app_notes", "telemetry", "cursor", "ax_chain", "user_idle")

    def __init__(self, **kwargs: Any) -> None:
        for key in self.UNUSED:
            kwargs.pop(key, None)
        super().__init__(**kwargs)
        # A drawing budget per session; a turn resets it.
        if self.strokes is None:
            self.strokes = StrokeBudget()
        if self.recovery is None:
            self.recovery = Recovery()
        if self.flight is None:
            self.flight = Flight()
        # The vendored brain wires its stop check into the sink only when the
        # sink is the vendored class. Ours needs the same wire, or a stop that
        # lands while the label goes out still posts the line.
        if hasattr(self.executor, "stopping"):
            # The sink keeps whatever stop check it already had (the client's),
            # and gains ours on top. Never self.stopping(): that one asks the
            # sink, and the sink asking back would be a loop.
            client_check = getattr(self.executor, "stopping", None)
            self.executor.stopping = lambda: bool(self._stopped) or (callable(client_check) and bool(client_check()))

    # A session keeps a recording of what it ran; ours is the loop's own trace.
    recording: Any = None
    wire: Wire | None = None
    strokes: StrokeBudget = None  # type: ignore[assignment]
    recovery: Recovery = None  # type: ignore[assignment]
    flight: Flight = None  # type: ignore[assignment]
    _stopped: str = ""

    # -- the client's view --------------------------------------------------

    def frontmost_app(self) -> str | None:
        """The app the client last reported in front, or None before it reports."""
        session = getattr(self.executor, "s", None)
        state = getattr(session, "state", None)
        if not isinstance(state, dict):
            return None
        name = state.get("frontmost_app")
        return name if isinstance(name, str) else None

    def notes_app(self) -> str | None:
        """The target app when the session has one, else the app in front."""
        session = getattr(self.executor, "s", None)
        target = getattr(session, "target_app", None)
        if isinstance(target, str) and target:
            return target
        return self.frontmost_app()

    def stopping(self) -> bool:
        """Has the user pressed stop? Asked before every line, not once per turn."""
        if self._stopped:
            return True
        check = getattr(self.executor, "stopping", None)
        if callable(check):
            try:
                return bool(check())
            except Exception:  # pragma: no cover - a client that cannot answer
                return False
        return False

    def stop(self, reason: str = "user input") -> None:
        """Record the stop, so nothing more is posted this run."""
        self._stopped = reason or "user input"

    # -- posting through the wire ------------------------------------------

    def _wire(self) -> Wire:
        if self.wire is None:
            self.wire = Wire(sink=self.executor, stopping=self.stopping)
        return self.wire

    def mode(self) -> str:
        """The session's mode: guide, dry-run, or a normal acting session."""
        session = getattr(self.executor, "s", None)
        return str(getattr(session, "mode", "") or "")

    def _execute(self, decision: Any) -> Any:
        """Refuse what must be refused, then post one line through the wire."""
        from .loop import Outcome

        refusal = guide_refusal(decision, mode=self.mode())
        if refusal:
            return Outcome(False, detail=refusal)
        over_limit = self.strokes.check(decision)
        if over_limit:
            return Outcome(False, detail=over_limit)
        # Point at the target before acting on it, so a line is never a click out of
        # nowhere. Nothing is aimed at when there is nothing to find.
        self.flight.show(decision, self.elements)
        wire = self._wire()
        sent, reason = wire.post(decision)
        if not sent:
            return Outcome(False, detail=reason)
        outcome = super()._execute(decision)
        if outcome.ok:
            return outcome
        # The client refused the line: retry once if it is the kind that can land on a
        # second look, and stop with the client's own words otherwise.
        verdict = self.recovery.judge(decision, str(outcome.detail))
        if not verdict.retry:
            return Outcome(False, detail=verdict.reason)
        sent_again, reason_again = wire.post(decision)
        if not sent_again:
            return Outcome(False, detail=reason_again)
        again = super()._execute(decision)
        return again if again.ok else Outcome(False, detail=verdict.reason)

    # -- the run ------------------------------------------------------------

    def run_sync(self, task: str) -> Any:
        """Run one task synchronously, which is what a test or a script wants."""
        import asyncio

        return asyncio.run(self.run(task))
