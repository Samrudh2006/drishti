"""The doctor's line about acting on a control, as opposed to reading the tree.

Reading the element tree and pressing a control without the mouse are different
abilities: a machine can list elements and still have to move the pointer. The
doctor has to say which one it is reporting, or "element actions: ok" reads as
"clicks will not move my cursor" when it does not mean that.

The names are the same on every desktop. They used to carry "(UIA)" and
"(UIA patterns)", which named the Windows API on a page that also reports Linux
and macOS; the sentence under the name says which API answered.
"""

from __future__ import annotations

import sys

import pytest

from drishti import readiness


def _piece(name: str) -> readiness.Piece:
    return next(piece for piece in readiness.pieces() if piece.name == name)


def test_the_doctor_reports_actions_separately_from_the_tree() -> None:
    names = [piece.name for piece in readiness.pieces()]
    assert "element tree" in names
    assert "element actions" in names


def test_every_platform_answers_all_seven_pieces() -> None:
    assert len(readiness.pieces()) == 7


def test_linux_is_never_told_to_run_windows() -> None:
    """The false first run this replaces: five Linux abilities said "needs Windows"."""
    if not sys.platform.startswith("linux"):
        pytest.skip("this is the Linux answer")
    details = {piece.name: piece.detail for piece in readiness.pieces()}
    assert "needs Windows" not in " ".join(details.values()), details
    assert "AT-SPI" in details["element tree"] or "gdbus" in details["element tree"]
    assert "X11" in details["screen capture"] or "DISPLAY" in details["screen capture"]


def test_linux_reads_the_tree_when_the_bus_and_gdbus_are_there(monkeypatch) -> None:
    monkeypatch.setattr(readiness.sys, "platform", "linux")
    monkeypatch.setattr(readiness.shutil, "which", lambda name: "/usr/bin/gdbus")
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/tmp/bus")
    piece = _piece("element tree")
    assert piece.ok is True
    assert "AT-SPI" in piece.detail


def test_linux_names_the_apt_package_when_the_bus_is_missing(monkeypatch) -> None:
    monkeypatch.setattr(readiness.sys, "platform", "linux")
    monkeypatch.setattr(readiness.shutil, "which", lambda name: None)
    monkeypatch.delenv("DBUS_SESSION_BUS_ADDRESS", raising=False)
    piece = _piece("element tree")
    assert piece.ok is False
    assert "apt install" in piece.detail


def test_linux_says_the_talk_loop_is_not_open_rather_than_needs_windows() -> None:
    if not sys.platform.startswith("linux"):
        pytest.skip("this is the Linux answer")
    for name in ("keyboard hold", "listening pill"):
        piece = _piece(name)
        assert piece.ok is False
        assert "does not open" in piece.detail, (name, piece.detail)


def test_on_windows_with_the_extra_it_promises_the_pointer_stays_put(monkeypatch) -> None:
    monkeypatch.setattr(readiness.sys, "platform", "win32")
    monkeypatch.setattr(readiness, "_has", lambda module: True)
    piece = _piece("element actions")
    assert piece.ok is True
    assert "pointer stays put" in piece.detail


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="faking sys.platform makes shutil.which take the Windows branch, which needs a real Windows",
)
def test_on_windows_without_the_extra_it_names_the_install(monkeypatch) -> None:
    monkeypatch.setattr(readiness.sys, "platform", "win32")
    monkeypatch.setattr(readiness, "_has", lambda module: False)
    piece = _piece("element actions")
    assert piece.ok is False
    assert "uia" in piece.detail


def test_a_missing_piece_is_listed_by_missing(monkeypatch) -> None:
    monkeypatch.setattr(readiness, "_has", lambda module: False)
    names = [piece.name for piece in readiness.missing()]
    assert "element actions" in names or sys.platform == "win32"
