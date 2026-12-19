"""Which application the accessibility tree is read from.

The reader used to take child 0 of the AT-SPI registry root: the first application
that registered, not the one in front. With one application on the desktop those are
the same, so every test passed; with a window manager and a second application they
are not, and the client would read and click the first application's controls while
the person looked at another. These tests pin the match, the fallback, and the
difference between the two.
"""

from __future__ import annotations

import pytest

from drishti.structure import atspi_linux as atspi


@pytest.fixture()
def two_apps(monkeypatch):
    monkeypatch.setattr(atspi.reader, "_address", lambda: "unix:path=/tmp/bus")
    monkeypatch.setattr(
        atspi,
        "applications",
        lambda address: [(":1.0", "/org/a11y/atspi/accessible/root"), (":1.2", "/org/a11y/atspi/accessible/root")],
    )
    return monkeypatch


def test_the_focused_application_is_the_one_whose_window_has_the_active_title(two_apps) -> None:
    two_apps.setattr(atspi, "active_window", lambda: (42, "hello.txt (/tmp) - gedit"))
    two_apps.setattr(
        atspi,
        "_window_titles",
        lambda address, app: ["xfwm4"] if app[0] == ":1.0" else ["hello.txt (/tmp) - gedit"],
    )
    assert atspi.focused_application_exact() == (":1.2", "/org/a11y/atspi/accessible/root")
    assert atspi.focused_application() == (":1.2", "/org/a11y/atspi/accessible/root")


def test_a_title_two_applications_share_is_not_guessed(two_apps) -> None:
    """Two windows with one title is a question, and neither answer is given."""
    two_apps.setattr(atspi, "active_window", lambda: (42, "Untitled Document"))
    two_apps.setattr(atspi, "_window_titles", lambda address, app: ["Untitled Document"])
    assert atspi.focused_application_exact() is None
    assert atspi.focused_application() is None


def test_no_active_window_with_two_applications_is_not_a_guess(two_apps) -> None:
    """Without a window manager there is no _NET_ACTIVE_WINDOW, and no title to match.

    Two applications and nothing to choose between them is where a fallback to the
    first registered one would read and click the wrong program, so the answer is
    none.
    """
    two_apps.setattr(atspi, "active_window", lambda: (0, ""))
    two_apps.setattr(atspi, "_window_titles", lambda address, app: ["anything"])
    assert atspi.focused_application_exact() is None
    assert atspi.focused_application() is None


def test_one_application_is_not_a_choice_so_it_is_answered(monkeypatch) -> None:
    monkeypatch.setattr(atspi.reader, "_address", lambda: "unix:path=/tmp/bus")
    monkeypatch.setattr(atspi, "applications", lambda address: [(":1.0", "/root")])
    monkeypatch.setattr(atspi, "active_window", lambda: (0, ""))
    monkeypatch.setattr(atspi, "_window_titles", lambda address, app: ["anything"])
    assert atspi.focused_application() == (":1.0", "/root")


def test_no_bus_means_no_application(monkeypatch) -> None:
    monkeypatch.setattr(atspi.reader, "_address", lambda: None)
    assert atspi.focused_application() is None
    assert atspi.focused_application_exact() is None


def test_an_empty_registry_is_not_an_application(monkeypatch) -> None:
    monkeypatch.setattr(atspi.reader, "_address", lambda: "unix:path=/tmp/bus")
    monkeypatch.setattr(atspi, "applications", lambda address: [])
    assert atspi.focused_application() is None
