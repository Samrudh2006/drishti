"""Which engine runs a session: the vendored one, ours, or a named one.

The selection point exists before the switch does, so the default is explicit and a
mistake is a one-line diff rather than a hunt. Today the answer is always the vendored
loop: ours does not yet implement the hooks the server's session brain needs, and
listing them here is more useful than pretending they are done.

`choice` is the string a command line or a config carries: "", "default" or "vendored"
for the default engine; "ours" for our own loop. A config saved before the rename may
carry an older word for the default; it is accepted and never advertised.
"""

from __future__ import annotations

from typing import Any

VENDORED = "vendored"
OURS = "ours"

CHOICES = (VENDORED, OURS)

# What our engine still has to implement before it can take a server session.
#
# Done, in engine/session.py: frontmost_app, notes_app, the stop control, the
# recording field, and posting every line through the wire with a command id.
#
# Still missing, and each one is a client-visible behaviour rather than a hook:
MISSING_HOOKS = (
    "a real session on a real desktop: ours has never run one, and until it has, the vendored engine stays the default",
)


def resolve(choice: str = "") -> str:
    """The engine a session should use, from whatever the caller was given."""
    text = (choice or "").strip().lower()
    # "freefall" is accepted and never advertised: a config saved before the rename
    # carries it, and it means the default engine.
    if text in ("", "freefall", "vendored", "default"):
        return VENDORED
    if text == "ours":
        return OURS
    raise ValueError(f"unknown engine {choice!r}; choose one of {', '.join(CHOICES)}")


def brain_class(choice: str = "") -> Any:
    """The class a session should build. The vendored one unless asked otherwise."""
    resolved = resolve(choice)
    if resolved == VENDORED:
        from drishti.server.dispatch import SessionBrain

        return SessionBrain
    from .adapter import OurBrain

    return OurBrain


def engine_from_env(environ: Any = None) -> str:
    """The engine named by the environment, or '' for the default.

    An environment variable rather than a flag, because the brain is built deep inside
    a session that a flag would have to be threaded through. `DRISHTI_ENGINE=ours` is
    the whole switch, and unsetting it is the whole rollback.
    """
    import os

    source = os.environ if environ is None else environ
    return str(source.get("DRISHTI_ENGINE", "") or "")


# Arguments a session passes that our engine does not take. They are dropped rather
# than silently swallowed, and the list is written down so it can shrink.
_NOT_OURS = ("pointer", "app_notes", "telemetry", "cursor", "ax_chain", "user_idle")


def report(choice: str = "") -> dict[str, str]:
    """Which layer serves each piece right now, for a person to read.

    Every one of these is chosen by the same switch, so a session either runs
    ours or the vendored one; this says which, by module, so the answer comes
    from the code that would actually be built rather than from a document.
    """
    choice = choice or engine_from_env()
    pieces = {
        "engine": session_brain_class(choice),
        "sink": sink_class(choice),
        "gate": gate_class(choice),
        "task store": task_store_class(choice),
    }
    out: dict[str, str] = {}
    for name, chosen in pieces.items():
        module = getattr(chosen, "__module__", "")
        out[name] = OURS if module.startswith("drishti.") else VENDORED
    # The engine is the loop that runs a task, not the brain subclass that hands
    # it commands. The session server is ours now, so the brain's module no longer
    # says which loop runs; the engine choice does.
    try:
        out["engine"] = OURS if resolve(choice) == OURS else VENDORED
    except Exception:  # pragma: no cover - a broken install must still report
        out["engine"] = VENDORED
    from .provider import VENDORS

    out["providers"] = OURS
    out["provider vendors we serve"] = ", ".join(sorted(VENDORS))
    return out


def task_store_class(choice: str = "") -> Any:
    """The task store a live session builds: ours, whichever loop runs.

    The vendored store was deleted once ours answered the same calls the same way;
    tests/test_task_store_characterization.py is what holds that. `choice` still
    picks the loop, the sink and the gate, so it stays in the signature for the
    callers that pass it.
    """
    from .tasks import TaskStore

    return TaskStore


def gate_class(choice: str = "") -> Any:
    """The safety gate a live session should build, from the same engine choice.

    Ours reads the keys the client reports as held and counts them with the keys
    the gate approved; the decision itself is still the vendored gate's. It is
    chosen only when the engine is ours, and any failure to resolve the choice
    falls back to the vendored gate.
    """
    try:
        if resolve(choice) == OURS:
            from .gatewire import ClientGate

            return ClientGate
    except Exception:  # pragma: no cover - a broken install must still start
        pass
    from drishti.server.dispatch import WireGate

    return WireGate


def sink_class(choice: str = "") -> Any:
    """The executor a live session should build, from the same engine choice.

    Ours posts commands through `drishti.engine.sink`, whose decisions are held to
    the vendored ones by parity tests. It is chosen only when the engine is ours,
    and any failure to resolve the choice falls back to the vendored sink.
    """
    try:
        if resolve(choice) == OURS:
            from .sink import ClientSink

            return ClientSink
    except Exception:  # pragma: no cover - a broken install must still start
        pass
    from drishti.server.dispatch import WireSink

    return WireSink


def session_brain_class(choice: str = "") -> Any:
    """The class a live session should build, from the engine choice.

    This is the one function the vendored session calls. It returns the vendored class
    unless `ours` was asked for, and it never raises: a session that cannot resolve the
    choice must still start, on the engine that works.
    """
    try:
        if resolve(choice) == OURS:
            from .session import SessionOurBrain

            return SessionOurBrain
    except Exception:  # pragma: no cover - a broken install must still start
        pass
    from drishti.server.dispatch import SessionBrain

    return SessionBrain


def build_brain(choice: str = "", **kwargs: Any) -> Any:
    """Build the brain for this choice, from the same arguments a session passes.

    The vendored constructor takes a few things ours does not (the pointer lane, the
    per-app notes, telemetry, the cursor and idle probes). They are dropped for ours
    and named here, so the difference is visible rather than surprising.
    """
    resolved = resolve(choice)
    if resolved == VENDORED:
        from drishti.server.dispatch import SessionBrain

        builder: Any = SessionBrain
        return builder(**kwargs)
    from .session import SessionOurBrain

    kept = {key: value for key, value in kwargs.items() if key not in _NOT_OURS}
    return SessionOurBrain(**kept)


def ready(choice: str = "") -> tuple[bool, str]:
    """Whether this engine can take a live session, and why not when it cannot."""
    if resolve(choice) == VENDORED:
        return True, ""
    return False, "our engine still needs: " + "; ".join(MISSING_HOOKS)
