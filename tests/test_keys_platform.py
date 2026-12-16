"""A plan written for a client must mean the same keys wherever the brain runs."""

import sys

import pytest

from drishti.engine.keys import declare_platform, normalize_key, parse_combo


@pytest.fixture(autouse=True)
def _undeclare() -> None:
    yield
    declare_platform(None)


def test_a_windows_client_gets_the_windows_delete() -> None:
    declare_platform("windows")
    assert normalize_key("delete") == "forwarddelete"
    assert parse_combo("cmd+delete") == ["cmd", "forwarddelete"]


def test_a_macos_client_gets_the_macos_delete() -> None:
    declare_platform("macos")
    assert normalize_key("delete") == "delete"
    assert parse_combo("cmd+delete") == ["cmd", "delete"]


def test_the_same_plan_means_different_keys_on_different_clients() -> None:
    declare_platform("windows")
    windows = parse_combo("cmd+delete")
    declare_platform("macos")
    macos = parse_combo("cmd+delete")
    assert windows != macos


def test_nothing_declared_falls_back_to_the_brain_own_os() -> None:
    declare_platform(None)
    # With no client attached the reading is the brain's own OS, so what "delete"
    # means depends on the box this runs on. That is the one place the local
    # platform is the right question, and a Windows runner is a Windows answer.
    expected = "forwarddelete" if sys.platform == "win32" else "delete"
    assert normalize_key("delete") == expected
