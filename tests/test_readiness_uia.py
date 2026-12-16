"""The doctor's line about acting through UIA, as opposed to reading the tree.

Reading the element tree and pressing a control without the mouse are different
abilities: a machine can list elements and still have to move the pointer. The
doctor has to say which one it is reporting, or "element tree (UIA): ok" reads as
"clicks will not move my cursor" when it does not mean that.
"""

from __future__ import annotations

import sys

import pytest

from drishti import readiness


def _piece(name: str) -> readiness.Piece:
    return next(piece for piece in readiness.pieces() if piece.name == name)


def test_the_doctor_reports_actions_separately_from_the_tree() -> None:
    names = [piece.name for piece in readiness.pieces()]
    assert "element tree (UIA)" in names
    assert "element actions (UIA patterns)" in names


def test_off_windows_it_says_needs_windows_rather_than_a_module_name() -> None:
    if sys.platform == "win32":
        return  # the Windows answer is tested where Windows runs
    piece = _piece("element actions (UIA patterns)")
    assert piece.ok is False
    assert "needs Windows" in piece.detail


def test_on_windows_with_the_extra_it_promises_the_pointer_stays_put(monkeypatch) -> None:
    monkeypatch.setattr(readiness.sys, "platform", "win32")
    monkeypatch.setattr(readiness, "_has", lambda module: True)
    piece = _piece("element actions (UIA patterns)")
    assert piece.ok is True
    assert "pointer stays put" in piece.detail


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="faking sys.platform makes shutil.which take the Windows branch, which needs a real Windows",
)
def test_on_windows_without_the_extra_it_names_the_install(monkeypatch) -> None:
    monkeypatch.setattr(readiness.sys, "platform", "win32")
    monkeypatch.setattr(readiness, "_has", lambda module: False)
    piece = _piece("element actions (UIA patterns)")
    assert piece.ok is False
    assert "uia" in piece.detail


def test_a_missing_piece_is_listed_by_missing(monkeypatch) -> None:
    monkeypatch.setattr(readiness, "_has", lambda module: False)
    names = [piece.name for piece in readiness.missing()]
    assert "element actions (UIA patterns)" in names or sys.platform == "win32"
