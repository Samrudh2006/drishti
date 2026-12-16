"""Which engine a session runs: the default is explicit, and the gap is named."""

from __future__ import annotations

import pytest

from drishti.engine.adapter import OurBrain
from drishti.engine.select import MISSING_HOOKS, brain_class, ready, resolve


@pytest.mark.parametrize("choice", ["", "freefall", "vendored", "default", "  "])
def test_the_default_is_the_vendored_engine(choice: str) -> None:
    assert resolve(choice) == "vendored"


def test_ours_is_selected_by_name() -> None:
    assert resolve("ours") == "ours"
    assert brain_class("ours") is OurBrain


def test_an_unknown_engine_is_refused_rather_than_silently_defaulted() -> None:
    with pytest.raises(ValueError):
        resolve("quantum")


def test_the_vendored_class_is_the_server_session_brain() -> None:
    from vendored.server.dispatch import SessionBrain

    assert brain_class("") is SessionBrain


def test_ours_is_not_ready_for_a_live_session_and_says_what_is_missing() -> None:
    ok, why = ready("ours")
    assert not ok
    assert "real session" in why
    assert len(MISSING_HOOKS) >= 1


def test_the_vendored_engine_is_ready() -> None:
    assert ready("") == (True, "")


# -- the switch, before it is wired ----------------------------------------


def test_the_engine_can_be_chosen_from_the_environment() -> None:
    from drishti.engine.select import engine_from_env

    assert engine_from_env({}) == ""
    assert engine_from_env({"DRISHTI_ENGINE": "ours"}) == "ours"


def test_the_factory_builds_the_vendored_brain_by_default() -> None:
    from vendored.server.dispatch import SessionBrain

    from tests.test_engine_session import brain as _unused  # noqa: F401
    from tests.test_engine_vendored_parity import Provider, Ring, Sink

    from drishti.engine.select import build_brain
    from vendored.clock import SessionClock
    from drishti.engine.safety import SafetyGate
    from vendored.safety.killswitch import KillSwitch
    from drishti.engine.tasks import TaskStore

    from tests.test_engine_vendored_parity import BrainConfig

    built = build_brain(
        "",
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
    from vendored.clock import SessionClock
    from drishti.engine.safety import SafetyGate
    from vendored.safety.killswitch import KillSwitch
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


def test_a_session_builds_the_vendored_engine_by_default() -> None:
    from vendored.server.dispatch import SessionBrain

    from drishti.engine.select import session_brain_class

    assert session_brain_class("") is SessionBrain
    assert session_brain_class("freefall") is SessionBrain


def test_a_session_builds_ours_when_the_environment_asks_for_it() -> None:
    from drishti.engine.select import session_brain_class

    assert session_brain_class("ours").__name__ == "SessionOurBrain"


def test_the_session_choice_never_raises_so_a_broken_install_still_starts() -> None:
    from vendored.server.dispatch import SessionBrain

    from drishti.engine.select import session_brain_class

    assert session_brain_class("nonsense") is SessionBrain


def test_the_vendored_session_calls_the_choice_and_not_a_hardcoded_class() -> None:
    """The patch that makes the switch real: one line, and it is this one."""
    import inspect

    import vendored.server.session as session_module

    source = inspect.getsource(session_module)
    assert "session_brain_class(engine_from_env())" in source
    assert "b = brain_cls(" in source


def test_our_session_brain_accepts_the_arguments_a_session_passes() -> None:
    """The session builds either engine with the same call, so ours must not choke."""
    from drishti.engine.session import SessionOurBrain

    assert "pointer" in SessionOurBrain.UNUSED
    assert "telemetry" in SessionOurBrain.UNUSED
