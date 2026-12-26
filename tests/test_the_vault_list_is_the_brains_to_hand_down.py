"""The brain owns the list of applications whose windows must not be in a frame.

The Windows client blacks a password manager's window out of a full-screen
frame, and it has to know which executables those are. Keeping a second copy of
the list in Rust would be two lists that drift, so the brain sends its own in
`session.created` and the client applies it.

Only to a client that advertises `vault.redact`: a client that does not know
the field would refuse the handshake it arrives in, and a released client is not
a client this change may break.
"""

from __future__ import annotations

from drishti.capture import vault
from drishti.server.session import vault_apps_for


def test_a_client_that_can_black_a_vault_window_out_is_sent_the_list() -> None:
    carried = vault_apps_for({"vault.redact"})
    assert carried == {"vault_apps": sorted(vault.executable_names())}, carried
    # Lower-cased on the way out: the client compares a window's executable
    # case-insensitively, so the list it is compared against is one case.
    assert "1password.exe" in carried["vault_apps"]
    assert "credentialuibroker.exe" in carried["vault_apps"], "the Windows credential UI is the same class of thing"


def test_a_client_that_cannot_is_not_sent_it() -> None:
    assert vault_apps_for(set()) == {}
    assert vault_apps_for({"ax.query", "ax.elements", "draw"}) == {}


def test_the_list_is_executable_names_because_that_is_what_a_window_reports() -> None:
    names = vault_apps_for({"vault.redact"})["vault_apps"]
    assert names == sorted(names), "the order is stable, so two runs compare"
    assert all(name.lower().endswith(".exe") for name in names), names
