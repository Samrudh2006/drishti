"""The disclosure names every service, or it is not a disclosure.

The failure this file is built against is a lookup table that drifts from the list
it mirrors: the consent screen kept looking correct while a role was missing from
it. So the test is a set comparison against the same list that stops a cloned repo
from rerouting traffic - a new protected field with no role fails here.
"""

from __future__ import annotations

from drishti.config import Config
from drishti.disclosure import ADDRESS_FIELDS, ROLES, on_this_machine, services, text, uncovered


def test_every_protected_field_has_a_role() -> None:
    assert uncovered() == [], "a field a repo may not set is a field the disclosure has to name"


def test_a_new_protected_field_without_a_role_fails(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """The drift this is built against, made to happen on purpose."""
    import drishti.config as config
    import drishti.disclosure as disclosure

    monkeypatch.setattr(config, "CWD_CONFIG_UNTRUSTED", set(config.CWD_CONFIG_UNTRUSTED) | {"new_route"})
    assert disclosure.uncovered() == ["new_route"]


def test_every_address_field_is_one_the_disclosure_lists() -> None:
    assert set(ADDRESS_FIELDS) <= set(ROLES)



def test_phone_tunnel_ports_are_local_settings_not_destinations() -> None:
    ports = {"tunnel_brain_port", "tunnel_consent_port", "tunnel_origin_port"}
    assert not ports.intersection(ADDRESS_FIELDS)
    assert all(ROLES[port][0].startswith("local ") and ROLES[port][1] == "" for port in ports)


def test_the_default_config_names_all_five_services() -> None:
    roles = {service.role for service in services(Config())}
    assert {"planner", "safety check", "duplex model", "pointer", "speech to text"} <= roles, roles


def test_a_service_that_stays_on_this_machine_says_so() -> None:
    config = Config()
    config.stt = "whisper-local"
    config.provider = "lmstudio:qwen3-vl-8b"
    config.base_urls = "http://127.0.0.1:1234/v1"
    found = {service.role: service for service in services(config)}
    assert found["speech to text"].on_this_machine is True
    assert "this machine" in text(config)


def test_a_local_endpoint_is_not_named_as_a_company() -> None:
    assert on_this_machine("http://127.0.0.1:8080/v1") is True
    assert on_this_machine("localhost:8765") is True
    assert on_this_machine("openai:gpt-6-luna") is False
    assert on_this_machine("openrouter:google/gemini-3.1-flash-lite") is False
    assert on_this_machine("https://api.deepseek.com/v1") is False


def test_an_unset_service_is_not_a_line() -> None:
    config = Config()
    config.status_tts = None
    config.dexter_url = ""
    assert all("none" not in service.line() for service in services(config))


def test_the_same_service_is_not_listed_twice() -> None:
    config = Config()
    config.decider = config.provider
    entries = [(service.role, service.destination) for service in services(config)]
    assert len(entries) == len(set(entries)), entries


def test_the_words_name_what_each_one_receives() -> None:
    body = text(Config())
    assert "microphone" in body
    assert "screen" in body
    assert "password field" in body, "the password rule belongs in the disclosure, not only in the code"
    assert body.count("\n") >= 5


def test_a_config_with_no_model_says_nothing_leaves() -> None:
    config = Config()
    for field in ADDRESS_FIELDS:
        setattr(config, field, "")
    assert "nothing" in text(config)
