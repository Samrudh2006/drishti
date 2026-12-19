"""The pointer: the one service told where to look, not what to do.

The pointer lane is given the part of the screen it is searching and the target's
description; the address it is reached at is a line, the cleartext switch and the
guard box are settings, and a grounder and a dexter address that name the same place
are one line rather than two.
"""

from __future__ import annotations

from drishti.config import Config
from drishti.disclosure import ADDRESS_FIELDS, ROLES, services, text, unclaimed


def test_every_pointer_field_has_a_role() -> None:
    assert unclaimed("pointer") == []


def test_a_pointer_field_that_loses_its_role_fails_here(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import drishti.disclosure as disclosure

    monkeypatch.delitem(disclosure.ROLES, "grounder")
    assert disclosure.unclaimed("pointer") == ["grounder"]


def test_the_pointer_receives_the_part_of_the_screen_it_searches() -> None:
    assert ROLES["grounder"] == ("pointer", "the part of the screen it is looking for a target in")


def test_the_dexter_address_is_a_destination_and_the_cleartext_switch_is_a_setting() -> None:
    assert "dexter_url" in ADDRESS_FIELDS
    assert ROLES["dexter_allow_cleartext"] == ("pointer", "")
    assert "dexter_allow_cleartext" not in ADDRESS_FIELDS


def test_the_guard_box_is_a_setting_on_this_machine() -> None:
    assert ROLES["pointer_guard_box"] == ("this machine", "")


def test_a_local_pointer_is_not_named_as_a_company() -> None:
    config = Config()
    config.grounder = "http://127.0.0.1:8421"
    assert "pointer -> this machine" in text(config), text(config)


def test_a_grounder_and_a_dexter_address_at_one_place_are_one_line() -> None:
    config = Config()
    config.grounder = "http://127.0.0.1:8421"
    config.dexter_url = "http://127.0.0.1:8421"
    pointers = [service for service in services(config) if service.role == "pointer"]
    assert len(pointers) == 1, [service.line() for service in pointers]
