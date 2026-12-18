"""The element reader is chosen by the desktop, in one place, and nothing skips it.

The failure this covers is not a crash: `structure/atspi_linux.py` was written, tested
and imported by nothing, so on Linux every caller either failed at the import or reported
that the reader could not run, and the Linux vocabulary was a module nobody could reach.
A second copy of the choice in a caller is how that happens again, so one of these tests
fails if a caller goes back to naming the Windows module directly.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from drishti.structure import reader
from drishti.structure.elements import Element

ROOT = Path(__file__).resolve().parents[1]


def test_windows_gets_the_uia_reader() -> None:
    from drishti.structure import uia_win

    assert reader.reader_for("win32") is uia_win.read_elements


def test_linux_gets_the_atspi_reader() -> None:
    chosen = reader.reader_for("linux")
    assert chosen is not None
    assert chosen is not reader.reader_for("win32")


def test_an_unknown_desktop_is_named_rather_than_guessed() -> None:
    assert reader.reader_for("freebsd") is None


def test_reading_on_this_platform_returns_elements_and_does_not_raise(monkeypatch: pytest.MonkeyPatch) -> None:
    """The seam, end to end, without a desktop: the Linux reader's dicts become Elements."""
    from drishti.structure import atspi_linux

    monkeypatch.setattr(
        atspi_linux,
        "elements",
        lambda limit=50: [{"eid": "atspi:/0/1", "role": "button", "name": "Save", "depth": 1, "enabled": True}],
    )
    if not sys.platform.startswith("linux"):
        pytest.skip("this half drives the Linux reader")
    got = reader.read_elements()
    assert len(got) == 1
    assert isinstance(got[0], Element)
    assert got[0].name == "Save"
    assert got[0].role == "button"


def test_no_caller_imports_the_windows_reader_by_name() -> None:
    """The choice belongs in `reader.py`. A second copy is how the Linux module went unused."""
    offenders = []
    for path in sorted(ROOT.joinpath("src").rglob("*.py")):
        if path.name in {"uia_win.py", "reader.py", "uia_watch.py"}:
            continue  # the reader itself, and the watcher, which is a Windows-only object
        text = path.read_text(encoding="utf-8")
        if "structure.uia_win import read_elements" in text or "from .uia_win import read_elements" in text:
            offenders.append(str(path.relative_to(ROOT)))
    assert offenders == []
