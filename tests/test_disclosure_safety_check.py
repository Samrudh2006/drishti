"""The safety check: the second service, and the settings that narrow what runs.

It receives the screen and the line it is about to run, which is the same data the
planner saw and the one extra thing that matters - the action. The risk settings
beside it are settings about that service and never a destination of their own.
"""

from __future__ import annotations

from drishti.config import Config
from drishti.disclosure import ADDRESS_FIELDS, ROLES, SURFACES, services, unclaimed


def test_every_safety_field_has_a_role() -> None:
    assert unclaimed("safety check") == []


def test_a_safety_field_that_loses_its_role_fails_here(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import drishti.disclosure as disclosure

    monkeypatch.delitem(disclosure.ROLES, "decider")
    assert disclosure.unclaimed("safety check") == ["decider"]


def test_the_safety_check_receives_the_screen_and_the_line() -> None:
    assert ROLES["decider"] == ("safety check", "the screen and the line it is about to run")
    assert ROLES["risk_check"] == ("safety check", "the screen and the line it is about to run")


def test_the_risk_settings_are_settings_and_not_destinations() -> None:
    for field in ("risk_threshold", "risk_timeout_s", "risk_fast_path"):
        assert ROLES[field] == ("safety check", ""), field
        assert field not in ADDRESS_FIELDS, field
        assert field in SURFACES["safety check"], field


def test_confirmations_and_the_dry_run_switch_are_about_the_person() -> None:
    for field in ("confirmations", "dry_run"):
        assert ROLES[field][0] == "you", field
        assert field not in ADDRESS_FIELDS, field


def test_a_decider_that_is_the_planner_is_said_once() -> None:
    config = Config()
    config.decider = config.provider
    entries = [(service.role, service.destination) for service in services(config)]
    assert len(entries) == len(set(entries)), entries


def test_a_decider_at_its_own_address_is_its_own_line() -> None:
    config = Config()
    config.decider = "https://api.anthropic.com/v1"
    body = "\n".join(service.line() for service in services(config))
    assert "safety check -> api.anthropic.com" in body, body
