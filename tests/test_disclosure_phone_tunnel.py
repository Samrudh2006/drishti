"""The phone tunnel: three ports on this machine, and no new destination.

A person reading "phone" in a consent screen will assume their phone is a service
somewhere. It is not: the three fields are loopback ports, they add no line, and the
only thing that leaves for a phone is what the person already chose to send.
"""

from __future__ import annotations

from drishti.config import Config
from drishti.disclosure import ADDRESS_FIELDS, ROLES, SURFACES, services, text, unclaimed


def test_every_phone_tunnel_field_has_a_role() -> None:
    assert unclaimed("phone tunnel") == []


def test_a_phone_tunnel_field_that_loses_its_role_fails_here(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import drishti.disclosure as disclosure

    monkeypatch.delitem(disclosure.ROLES, "tunnel_brain_port")
    assert disclosure.unclaimed("phone tunnel") == ["tunnel_brain_port"]


def test_the_three_ports_are_local_settings_not_destinations() -> None:
    ports = set(SURFACES["phone tunnel"])
    assert ports == {"tunnel_brain_port", "tunnel_consent_port", "tunnel_origin_port"}
    assert not ports.intersection(ADDRESS_FIELDS)
    assert all(ROLES[port][0].startswith("local ") and ROLES[port][1] == "" for port in ports)


def test_setting_the_ports_adds_no_line() -> None:
    config = Config()
    config.tunnel_brain_port = 8765
    config.tunnel_consent_port = 8766
    config.tunnel_origin_port = 8767
    assert len(services(config)) == len(services(Config()))
    assert text(config) == text(Config())
