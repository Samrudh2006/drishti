"""Which engine runs a session: ours, and only ours.

The vendored loop was retired on 24 December. There is one implementation of a run
now, and this module is where a session asks for it: `session_brain_class` answers the
class, `report` says which layer serves each piece, and `resolve` reads whatever name a
command line or a config still carries. A name for the retired loop does not select
anything - it runs ours and says so, because a config saved before the retirement must
not stop a session from starting and must not be able to reach a second engine either.

`choice` is the string a command line or a config carries: "", "ours" or "default" for
our engine. "vendored" names the loop that no longer exists; it is read, recorded, and
runs ours.
"""

from __future__ import annotations

from typing import Any

OURS = "ours"

# The name the retired loop was selected by. Nothing selects it any more; it is kept so a
# config that still carries it gets a sentence rather than a crash. The upstream project's
# own name went with the loop: it named the same thing and is not ours to keep in the tree.
RETIRED = ("vendored",)

# The retired loop, as a name. Nothing is ever built from it now. Three call sites still
# ask "is the vendored loop the one running", and the answer is now always no; the name
# stays so those sites say what they mean instead of a bare `False`, and so the answer
# moves in one place if a second engine is ever built.
VENDORED = "vendored"

# Why the engine built is not the one that was named, in a sentence, or "". Set by the
# builders below when a choice cannot be read or a module cannot be imported. The
# fallback stays - a session must still start - but it stops being invisible: `report`
# carries this line, so a person can see which engine their clicks went through and
# why it was not the one they asked for.
last_fallback: str = ""

CHOICES = (OURS,)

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
    """The engine a session should use. There is one, so this answers it and says why
    when the name it was given belongs to the loop that was retired."""
    global last_fallback
    text = (choice or "").strip().lower()
    if text in ("", "ours", "default"):
        last_fallback = ""
        return OURS
    if text in RETIRED:
        last_fallback = (
            f"{choice!r} names the vendored loop, which was retired on 24 December; "
            "this session ran our engine, the only one there is"
        )
        return OURS
    last_fallback = (
        f"unknown engine {choice!r}; our engine is the only one there is, and it ran"
    )
    return OURS


def brain_class(choice: str = "") -> Any:
    """The class a session should build. One engine, so one answer."""
    resolve(choice)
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
_NOT_OURS = ("pointer", "telemetry", "cursor", "ax_chain", "user_idle")


def report(choice: str = "") -> dict[str, str]:
    """Which layer serves each piece right now, for a person to read.

    There is one engine, so every piece here is ours by construction; this says which
    module serves each one, so the answer comes from the code that would actually be
    built rather than from a document. `last_fallback` carries a name that could not be
    read, so a person who set the switch can see that it did not select anything.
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
        out[name] = OURS if module.startswith("drishti.") else str(module or "unknown")
    # The engine is the loop that runs a task, not the brain subclass that hands it
    # commands. The session server is ours now, so the brain's module no longer says
    # which loop runs; the choice does.
    out["engine"] = OURS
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
    """Whether the engine asked for is ours. There is only one engine, so this is yes;
    it still runs `resolve` so a name that could not be read is recorded."""
    resolve(choice)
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
    """The class a live session should build. This is the one function the session calls.

    There is no second implementation to fall back to, so a module that cannot be
    imported raises a named error instead of swapping engines quietly. The import is
    still inside the function and still guarded, because a packaged build that lost
    this module must fail at the point of use with a sentence a person can act on,
    not at import time with a traceback.
    """
    resolve(choice)
    try:
        from .session import SessionOurBrain
    except ImportError as exc:
        raise RuntimeError(
            "the session engine could not be imported (drishti.engine.session: "
            f"{exc}); it is the only engine there is, so this session cannot start"
        ) from exc
    return SessionOurBrain


def build_brain(choice: str = "", **kwargs: Any) -> Any:
    """Build the brain for this choice, from the same arguments a session passes.

    A session passes a few things our engine does not take (the pointer lane, telemetry,
    the cursor and idle probes). They are dropped here and named in `_NOT_OURS`, so the
    difference is visible rather than surprising.
    """
    resolve(choice)
    from .session import SessionOurBrain

    kept = {key: value for key, value in kwargs.items() if key not in _NOT_OURS}
    return SessionOurBrain(**kept)


def ready(choice: str = "") -> tuple[bool, str]:
    """Whether this engine can take a live session, and why not when it cannot."""
    if MISSING_HOOKS:
        return False, "our engine still needs: " + "; ".join(MISSING_HOOKS)
    return True, ""
