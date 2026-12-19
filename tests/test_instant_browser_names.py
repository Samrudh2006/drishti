"""Which apps count as a browser, for the shortcuts that are the browser's own key.

`find`, back, forward, reload and new tab are one chord in a browser and something else
elsewhere: cmd+r is Run in Xcode and Reply in Mail. So the phrase runs only when the app
it would land in is a browser. The list of browsers is the whole safety of that rule, and
it was missing the two Firefox-based browsers a privacy-minded person is most likely to
be using: Tor Browser and Mullvad Browser.

Both are named in full on purpose. "tor" alone is the daemon and "mullvad" alone is the
VPN app, and a cmd+r pressed into either of those is a keystroke into something that is
not a page.
"""

from __future__ import annotations

import pytest

from drishti import instant


@pytest.mark.parametrize(
    "app",
    ["Tor Browser", "tor browser", "Tor Browser.exe", "Mullvad Browser", "mullvad browser", "Mullvad Browser.app"],
)
def test_the_firefox_based_browsers_count_as_browsers(app: str) -> None:
    assert instant.is_browser(app), app


@pytest.mark.parametrize("app", ["Mullvad VPN", "Mullvad", "tor", "Tor", "tor.exe", "Vidalia"])
def test_the_things_that_are_not_browsers_still_are_not(app: str) -> None:
    assert not instant.is_browser(app), app


@pytest.mark.parametrize("said", ["go back", "reload", "find", "new tab"])
def test_a_shortcut_runs_in_tor_browser(said: str) -> None:
    got = instant.match(said, app="Tor Browser", platform="linux")
    assert got is not None, said
    assert got.kind == "press"


def test_a_shortcut_does_not_run_in_the_mullvad_vpn_app() -> None:
    """The name that must not be mistaken for the browser beside it."""
    assert instant.match("go back", app="Mullvad VPN", platform="linux") is None
    assert instant.match("reload", app="Mullvad VPN", platform="linux") is None


def test_the_shortcuts_are_the_same_chords_in_the_new_browsers() -> None:
    assert instant.match("go back", app="Tor Browser", platform="linux").keys == ("alt", "left")
    assert instant.match("reload", app="Mullvad Browser", platform="macos").keys == ("cmd", "r")
