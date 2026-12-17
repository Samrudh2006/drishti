"""Which engine runs a session: the vendored one, ours, or a named one.

The selection point exists before the switch does, so the default is explicit and a
mistake is a one-line diff rather than a hunt. The default is ours: our engine drove a
packaged client on a real Windows desktop with the done check live, and the vendored
loop is still reachable by name for a run that wants the behaviour it had. Which one ran
is never a guess - `resolve` answers it and `report` prints it.

`choice` is the string a command line or a config carries: "", "default" or "vendored"
for the default engine; "ours" for our own loop. A config saved before the rename may
carry an older word for the default; it is accepted and never advertised.
"""

from __future__ import annotations

from typing import Any

VENDORED = "vendored"
OURS = "ours"

# Why the engine built is not the one that was named, in a sentence, or "". Set by the
# builders below when a choice cannot be read or a module cannot be imported. The
# fallback stays - a session must still start - but it stops being invisible: `report`
# carries this line, so a person can see which engine their clicks went through and
# why it was not the one they asked for.
last_fallback: str = ""

CHOICES = (VENDORED, OURS)

# What our engine still has to implement before it can take a server session.
#
# Done, in engine/session.py: frontmost_app, notes_app, the stop control, the
# recording field, and posting every line through the wire with a command id.
#
# Still missing, and each one is a client-visible behaviour rather than a hook:
# What our engine still cannot do in a live session. It was one thing until 17
# December: "a real session on a real desktop". That is no longer true - our engine
# drove the packaged client through a real Windows desktop twice, at 8015a1e and at
# e4f046b, with the done check live - so the list is empty and the default moved.
# An empty tuple is a claim; the runs behind it are named here so it can be checked.
MISSING_HOOKS: tuple[str, ...] = ()


def resolve(choice: str = "") -> str:
    """The engine a session should use, from whatever the caller was given."""
    text = (choice or "").strip().lower()
    # Ours is the default now. It ran a packaged client on a real Windows desktop,
    # twice, with the done check on - that is why the default moved, and it is not a
    # code reading.
    if text in ("", "ours", "default"):
        return OURS
    # "freefall" and "vendored" still name the old loop, for a config saved before
    # the rename or a run that wants the behaviour it had. Neither is advertised.
    if text in ("freefall", "vendored"):
        return VENDORED
    raise ValueError(f"unknown engine {choice!r}; choose one of {', '.join(CHOICES)}")


def brain_class(choice: str = "") -> Any:
    """The class a session should build. The vendored one unless asked otherwise."""
    resolved = resolve(choice)
    if resolved == VENDORED:
        from drishti.server.dispatch import SessionBrain

        return SessionBrain
    from .adapter import OurBrain

    return OurBrain


def frozen() -> bool:
    """Whether this is a packaged build rather than a checkout.

    PyInstaller sets sys.frozen; nothing else in the product needs to know, and a
    packaged build must not change its behaviour on an environment variable a person
    cannot see. Development builds may still choose.
    """
    import sys

    return bool(getattr(sys, "frozen", False))


def engine_from_env(environ: Any = None) -> str:
    """The engine named by the environment, or '' for the default.

    An environment variable rather than a flag, because the brain is built deep inside
    a session that a flag would have to be threaded through. `DRISHTI_ENGINE=ours` is
    the whole switch, and unsetting it is the whole rollback.
    """
    import os

    if frozen():
        # A packaged build has one path. An environment variable that silently
        # chooses different verification is how the same utterance gets two answers,
        # and a person cannot see which one their click went through.
        return ""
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
    if last_fallback:
        # The engine built is not the one named, and this is why. A person who set
        # the switch is entitled to see that it did not take.
        out["engine fallback"] = last_fallback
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


def _wanted(choice: str) -> bool:
    """Whether the engine asked for is ours; a name that cannot be read is the default.

    An unreadable name is a mistake in a setting, not a choice of the old loop. The
    default is ours, so that is what a mistake gets, and the mistake is recorded.
    """
    global last_fallback
    try:
        return resolve(choice) == OURS
    except ValueError as exc:
        last_fallback = f"{exc}; the session ran the default engine instead"
        return True


def _fell_back(sentence: str) -> None:
    global last_fallback
    last_fallback = sentence


def gate_class(choice: str = "") -> Any:
    """The safety gate a live session should build, from the same engine choice.

    Ours reads the keys the client reports as held and counts them with the keys
    the gate approved; the decision itself is still the vendored gate's. It is
    chosen only when the engine is ours. A choice that cannot be read is the
    default, never the vendored gate; a module that cannot be imported falls back
    and says so in `last_fallback`.
    """
    if _wanted(choice):
        try:
            from .gatewire import ClientGate

            return ClientGate
        except ImportError as exc:
            _fell_back(f"our gate could not be imported ({exc}), so the session ran the vendored one")
    from drishti.server.dispatch import WireGate

    return WireGate


def sink_class(choice: str = "") -> Any:
    """The executor a live session should build, from the same engine choice.

    Ours posts commands through `drishti.engine.sink`, whose decisions are held to
    the vendored ones by parity tests. It is chosen only when the engine is ours. A
    choice that cannot be read is the default, never the vendored sink; a module
    that cannot be imported falls back and says so in `last_fallback`.
    """
    if _wanted(choice):
        try:
            from .sink import ClientSink

            return ClientSink
        except ImportError as exc:
            _fell_back(f"our sink could not be imported ({exc}), so the session ran the vendored one")
    from drishti.server.dispatch import WireSink

    return WireSink


def session_brain_class(choice: str = "") -> Any:
    """The class a live session should build, from the engine choice.

    This is the one function the vendored session calls. It never raises, because a
    session must still start. What it does not do is swap engines quietly: a name it
    cannot read is answered with the default engine - the same answer an empty setting
    gets - and a module it cannot import falls back to the vendored brain and records
    why in `last_fallback`. Falling back to the vendored loop on a mistyped name meant
    the person who asked for ours got the one without the done check, and nothing said
    so.
    """
    if _wanted(choice):
        try:
            from .session import SessionOurBrain

            return SessionOurBrain
        except ImportError as exc:
            _fell_back(f"our session brain could not be imported ({exc}), so the session ran the vendored one")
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
    if MISSING_HOOKS:
        return False, "our engine still needs: " + "; ".join(MISSING_HOOKS)
    return True, ""
