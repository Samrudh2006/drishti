"""Which engine a session runs: the default is explicit, and the gap is named."""

from __future__ import annotations

import pytest

from drishti.engine.adapter import OurBrain
from drishti.engine.select import MISSING_HOOKS, brain_class, ready, resolve


@pytest.mark.parametrize("choice", ["", "default", "  "])
def test_the_default_is_our_engine(choice: str) -> None:
    """The default moved on 17 December, after our engine drove the packaged client
    on a real Windows desktop twice. It is not a code reading: the client job passed
    at 8015a1e and again at e4f046b with the done check live."""
    assert resolve(choice) == "ours"


def test_the_old_engine_is_still_named_by_its_own_names() -> None:
    """A config saved before the rename, or a run that wants the old behaviour."""
    assert resolve("vendored") == "vendored"
    assert resolve("freefall") == "vendored"


def test_ours_is_selected_by_name() -> None:
    assert resolve("ours") == "ours"
    assert brain_class("ours") is OurBrain


def test_an_unknown_engine_is_refused_rather_than_silently_defaulted() -> None:
    with pytest.raises(ValueError):
        resolve("quantum")


def test_the_vendored_class_is_the_server_session_brain_when_it_is_named() -> None:
    from drishti.server.dispatch import SessionBrain

    assert brain_class("vendored") is SessionBrain
    assert brain_class("") is OurBrain, "the default is ours now"


def test_nothing_is_listed_as_missing_that_a_run_has_since_proved() -> None:
    """The list is the reason the vendored engine stayed the default, and it is empty.

    When a hook goes on it, the default has to move back: a default that runs an
    engine with a known gap is the shape of failure this repository keeps finding.
    """
    assert MISSING_HOOKS == (), MISSING_HOOKS
    ok, why = ready("ours")
    assert ok and why == ""


def test_the_engine_that_runs_by_default_is_ready() -> None:
    """The default is ours, and ours is what has to be ready.

    It was not ready until 17 December, and the reason was one line: a real session
    on a real desktop. Two client runs on a Windows runner took that reason away.
    """
    assert ready("") == (True, "")
    assert ready("vendored") == (True, "")


# -- the switch, before it is wired ----------------------------------------


def test_the_engine_can_be_chosen_from_the_environment() -> None:
    from drishti.engine.select import engine_from_env

    assert engine_from_env({}) == ""
    assert engine_from_env({"DRISHTI_ENGINE": "ours"}) == "ours"


def test_the_factory_builds_the_named_brain() -> None:
    from drishti.server.dispatch import SessionBrain

    from tests.test_engine_session import brain as _unused  # noqa: F401
    from tests.test_engine_vendored_parity import Provider, Ring, Sink

    from drishti.engine.select import build_brain
    from drishti.clock import SessionClock
    from drishti.engine.safety import SafetyGate
    from drishti.killswitch import KillSwitch
    from drishti.engine.tasks import TaskStore

    from tests.test_engine_vendored_parity import BrainConfig

    built = build_brain(
        "vendored",
        provider=Provider([["done \"ok\""]]),
        decider=None,
        ring=Ring(),
        executor=Sink(),
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        config=BrainConfig(dry_run=False, max_turns=2, early_done_threshold=None),
        printer=lambda message: None,
    )
    assert isinstance(built, SessionBrain)


def test_the_factory_builds_ours_when_asked_and_drops_the_arguments_it_does_not_take() -> None:
    from tests.test_engine_vendored_parity import Provider, Ring, Sink

    from drishti.engine.adapter import OurBrain
    from drishti.engine.select import build_brain
    from drishti.clock import SessionClock
    from drishti.engine.safety import SafetyGate
    from drishti.killswitch import KillSwitch
    from drishti.engine.tasks import TaskStore

    from tests.test_engine_vendored_parity import BrainConfig

    built = build_brain(
        "ours",
        provider=Provider([['done "ok"']]),
        decider=None,
        ring=Ring(),
        executor=Sink(),
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        config=BrainConfig(dry_run=False, max_turns=2, early_done_threshold=None),
        printer=lambda message: None,
        pointer=None,
        app_notes=None,
        telemetry=None,
    )
    assert isinstance(built, OurBrain)
    assert not hasattr(built, "pointer")


# -- the one line a live session calls -------------------------------------


def test_a_session_builds_our_engine_by_default() -> None:
    from drishti.server.dispatch import SessionBrain

    from drishti.engine.select import session_brain_class

    assert session_brain_class("") is not SessionBrain, "the default is ours now"
    assert session_brain_class("vendored") is SessionBrain
    assert session_brain_class("freefall") is SessionBrain


def test_a_session_builds_ours_when_the_environment_asks_for_it() -> None:
    from drishti.engine.select import session_brain_class

    assert session_brain_class("ours").__name__ == "SessionOurBrain"


def test_a_choice_that_cannot_be_read_is_the_default_and_says_so() -> None:
    """It still never raises, so a session starts - on the default engine, not the old one.

    This used to assert the vendored class: a mistyped name quietly selected the loop
    without the done check, which is the opposite of what the person setting the switch
    was asking for. An unreadable name is now the same answer as an empty one, and the
    reason is recorded where `report` prints it.
    """
    from drishti.server.dispatch import SessionBrain

    from drishti.engine import select
    from drishti.engine.select import session_brain_class

    select.last_fallback = ""
    assert session_brain_class("nonsense") is not SessionBrain, "a typo chose the engine without the done check"
    assert "nonsense" in select.last_fallback, select.last_fallback
    assert "engine fallback" in select.report("nonsense"), "the fallback was not reported"


def test_the_vendored_session_calls_the_choice_and_not_a_hardcoded_class() -> None:
    """The patch that makes the switch real: one line, and it is this one."""
    import inspect

    import drishti.server.session as session_module

    source = inspect.getsource(session_module)
    assert "session_brain_class(engine_from_env())" in source
    assert "b = brain_cls(" in source


def test_our_session_brain_accepts_the_arguments_a_session_passes() -> None:
    """The session builds either engine with the same call, so ours must not choke."""
    from drishti.engine.session import SessionOurBrain

    assert "pointer" in SessionOurBrain.UNUSED
    assert "telemetry" in SessionOurBrain.UNUSED
