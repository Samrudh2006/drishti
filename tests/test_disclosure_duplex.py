"""The duplex model: the surface Live mode opens, and the only one that hears audio.

While Live mode is on the microphone streams continuously rather than on the hold
key, so this line has to say both things it receives - the screen and the mic - and
it has to disappear when nothing is configured for it.
"""

from __future__ import annotations

from drishti.config import Config
from drishti.disclosure import ADDRESS_FIELDS, ROLES, SURFACES, services, text, unclaimed


def test_every_duplex_field_has_a_role() -> None:
    assert unclaimed("duplex model") == []


def test_a_duplex_field_that_loses_its_role_fails_here(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import drishti.disclosure as disclosure

    monkeypatch.delitem(disclosure.ROLES, "live_provider")
    assert disclosure.unclaimed("duplex model") == ["live_provider"]


def test_the_duplex_model_receives_the_screen_and_the_microphone() -> None:
    assert ROLES["live_provider"] == ("duplex model", "the screen and your microphone while Live mode is on")
    assert SURFACES["duplex model"] == ("live_provider",)


def test_the_duplex_model_is_an_address() -> None:
    assert "live_provider" in ADDRESS_FIELDS


def test_no_duplex_model_means_no_duplex_line() -> None:
    config = Config()
    config.live_provider = ""
    roles = {service.role for service in services(config)}
    assert "duplex model" not in roles, roles
    assert "duplex model" not in text(config)
