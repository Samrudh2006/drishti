"""Every protected field has a role and an owner, and neither list may drift.

The failure this file is built against is a lookup table that drifts from the list it
mirrors: the consent screen kept looking correct while a role was missing from it. The
role check is a set comparison against the same list that stops a cloned repo from
rerouting traffic; the owner check is a set comparison against `SURFACES`, because a
field with a role and no owning surface is a field no test file will notice losing it.

The surfaces are one file each - capture, planner, the safety check, duplex, speech,
the pointer, the phone tunnel - and this file holds the two lists that make those
files possible: every protected field has a role, and every one of them belongs to
exactly one surface.
"""

from __future__ import annotations

from drishti.config import Config
from drishti.disclosure import ADDRESS_FIELDS, ROLES, SURFACES, services, text, unassigned, uncovered


def test_every_protected_field_has_a_role() -> None:
    assert uncovered() == [], "a field a repo may not set is a field the disclosure has to name"


def test_a_new_protected_field_without_a_role_fails(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """The drift this is built against, made to happen on purpose."""
    import drishti.config as config
    import drishti.disclosure as disclosure

    monkeypatch.setattr(config, "CWD_CONFIG_UNTRUSTED", set(config.CWD_CONFIG_UNTRUSTED) | {"new_route"})
    assert disclosure.uncovered() == ["new_route"]


def test_every_protected_field_has_an_owning_surface() -> None:
    """A field nobody owns is one the per-surface files cannot hold to anything."""
    assert unassigned() == []


def test_a_field_claimed_by_two_surfaces_is_reported(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import drishti.disclosure as disclosure

    monkeypatch.setitem(disclosure.SURFACES, "planner", (*disclosure.SURFACES["planner"], "stt"))
    assert "stt: claimed twice" in disclosure.unassigned()


def test_the_surfaces_are_the_ones_that_receive_and_the_two_that_do_not() -> None:
    assert set(SURFACES) == {
        "capture",
        "planner",
        "safety check",
        "duplex model",
        "speech",
        "pointer",
        "image service",
        "phone tunnel",
        "this machine",
        "every hosted service",
    }


def test_every_address_field_is_one_the_disclosure_lists() -> None:
    assert set(ADDRESS_FIELDS) <= set(ROLES)


def test_every_address_field_has_an_owning_surface() -> None:
    for field in ADDRESS_FIELDS:
        assert any(field in fields for fields in SURFACES.values()), field


def test_the_settings_that_stay_on_this_machine_are_not_lines() -> None:
    """Four settings say where local work happens; none of them is a destination."""
    for field in SURFACES["this machine"]:
        assert field not in ADDRESS_FIELDS, field
        assert ROLES[field][0] == "this machine", field


def test_the_shared_address_and_key_belong_to_the_services_not_to_themselves() -> None:
    for field in SURFACES["every hosted service"]:
        assert field not in ADDRESS_FIELDS, field
        assert ROLES[field][0] == "the services above", field


def test_the_default_config_names_all_five_services() -> None:
    roles = {service.role for service in services(Config())}
    assert {"planner", "safety check", "duplex model", "pointer", "speech to text"} <= roles, roles


def test_a_config_with_no_model_says_nothing_leaves() -> None:
    config = Config()
    for field in ADDRESS_FIELDS:
        setattr(config, field, "")
    assert "nothing" in text(config)


def test_the_two_switches_that_decide_where_the_screen_goes_are_not_destinations() -> None:
    """`offline` and `local_when_no_key` decide a destination; neither is one.

    Both are in the protected list because a cloned repository may not flip them, and
    the offline work added them after the disclosure was last walked. A field that
    changes where the screen goes and is named nowhere is exactly the drift the role
    check exists to catch, so each says "this machine" and neither is an address.
    """
    for field in ("offline", "local_when_no_key"):
        assert ROLES[field] == ("this machine", ""), (field, ROLES.get(field))
        assert field not in ADDRESS_FIELDS, field
