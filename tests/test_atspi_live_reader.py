"""The live AT-SPI reader: what a session holds across a run, on Linux.

`UiaReader` was the only reader a session could hold, so a Linux session could not read
its own screen's tree mid-run at all. The shape a session needs is small - which window,
then that window's elements - and the AT-SPI side already knew how to walk a tree; what
it lacked was an object to hold and a key to hold a cache against.

These tests drive the reader through a fake gdbus layer, because the real one needs a
session bus, an accessibility bridge and an application that speaks AT-SPI. The walk
itself is proven against a real GTK application in `test_atspi_linux.py`; this file
proves the object and the key.
"""

from __future__ import annotations

import inspect
import sys

import pytest

from drishti.structure import atspi_linux
from drishti.structure import reader as reader_mod

pytestmark = [
    pytest.mark.linux,
    pytest.mark.skipif(
        not sys.platform.startswith("linux"), reason="this is the Linux AT-SPI reader"
    ),
]


class FakeBus:
    """A two-node application: a frame holding one button named Save."""

    def __init__(self) -> None:
        # The registry root is what `focused_application` asks first; everything below
        # it is this fake's own paths.
        self.registry_root = atspi_linux.reader.REGISTRY_ROOT
        self.children = {
            (self.registry_root, 0): (":1.7", "/root/0"),
            ("/root/0", 0): (":1.7", "/root/0/0"),
        }

    def address(self) -> str:
        return "unix:path=/tmp/fake"

    def child(self, address: str, dest: str, path: str, index: int):  # type: ignore[no-untyped-def]
        return self.children.get((path, index))

    def role(self, address: str, dest: str, path: str) -> str:
        return {
            self.registry_root: "application",
            "/root/0": "frame",
            "/root/0/0": "push button",
        }.get(path, "filler")


@pytest.fixture()
def bus(monkeypatch: pytest.MonkeyPatch) -> FakeBus:
    fake = FakeBus()
    monkeypatch.setattr(atspi_linux.reader, "_address", fake.address)
    monkeypatch.setattr(atspi_linux, "_child", fake.child)
    monkeypatch.setattr(atspi_linux.reader, "_role", fake.role)
    monkeypatch.setattr(atspi_linux, "_property", lambda address, dest, path, name: "Save" if path.endswith("/0") else "")
    monkeypatch.setattr(atspi_linux.reader, "_call", lambda *a, **k: None)
    return fake


def test_the_window_is_the_focused_application_and_its_bus_name(bus: FakeBus) -> None:
    reader = atspi_linux.AtspiReader()
    window = reader.window()
    assert window == (":1.7", "/root/0"), "the key must name the application, not just a path"
    assert reader.window() == window


def test_reading_that_window_returns_elements(bus: FakeBus) -> None:
    reader = atspi_linux.AtspiReader()
    root = reader.window()
    elements = reader.read(root)
    assert elements, "the walk found nothing in a two-node application"
    names = [element.name for element in elements]
    assert "Save" in names
    assert any(element.role == "button" for element in elements)


def test_no_application_means_no_window_and_no_crash(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(atspi_linux.reader, "_address", lambda: None)
    reader = atspi_linux.AtspiReader()
    assert reader.window() is None
    assert reader.read() == []


def test_the_session_asks_for_a_reader_instead_of_naming_the_windows_one() -> None:
    """The guard: the choice stays in `reader.py`, where the platform is known."""
    from drishti.server.session import Session

    source = inspect.getsource(Session._elements_read)
    assert "make_reader" in source
    assert "uia_win import" not in source


def test_a_reader_is_chosen_per_desktop() -> None:
    assert type(reader_mod.make_reader("linux")).__name__ == "AtspiReader"
    with pytest.raises(reader_mod.ReaderUnavailable):
        reader_mod.make_reader("freebsd")
