"""The element reader runs when the screen is on the same machine as the brain.

`self.local` is `ws is None`, so it means "the brain has no client attached" - an
embedded brain. The reader needs a different fact: is the screen it would read on this
machine? A packaged client that connects to its own brain over loopback is exactly the
deployment the product ships, and on that path `local` is False, so the reader refused
with `elements: not read (local=False, platform='windows')` in the client-exe run of
2026-12-17. The promise that Drishti clicks a control by its name rests on this.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from drishti.server.session import Session, _is_loopback
from drishti.structure.elements import Rect


def ws(host: str) -> Any:
    return SimpleNamespace(remote_address=(host, 51234))


def test_a_client_on_this_machine_is_on_this_machine() -> None:
    assert _is_loopback(ws("127.0.0.1")) is True
    assert _is_loopback(ws("::1")) is True


def test_a_client_elsewhere_is_not() -> None:
    assert _is_loopback(ws("10.1.2.3")) is False


def test_no_client_means_an_embedded_brain_which_is_local_too() -> None:
    assert _is_loopback(None) is True


class Element:
    """The reader's own shape, not a convenient one.

    This used to carry x/y/w/h, because the payload builder only knew those names. The
    builder was wrong - `structure.elements.Element` carries a `Rect` - so on a real
    desktop it dropped 35 of 35 elements while this fake passed. A fake shaped like the
    builder instead of the reader is a test that proves the fake.
    """

    role = "button"
    title = "Save"
    rect = Rect(10, 10, 40, 20)


class Store:
    """The element store, keeping the payload it was given and counting like the real
    one: the brain logs the count after a read, and a fake without it would only prove
    the fake is smaller than the store."""

    def __init__(self) -> None:
        self.payload: dict[str, Any] | None = None

    def receive(self, payload: dict[str, Any]) -> None:
        self.payload = payload

    @property
    def count(self) -> int:
        return len((self.payload or {}).get("elements") or [])


def session_with(client: Any) -> Any:
    s = object.__new__(Session)
    s.ws = client
    s.local = client is None
    s.same_machine = _is_loopback(client)
    s.platform = "windows"
    s.displays = {0: SimpleNamespace(display_id=0, width_pt=1000.0, height_pt=800.0, scale=1.0, origin=[0, 0])}
    s.elements = Store()
    frame = SimpleNamespace(
        width=1000,
        height=800,
        jpeg=b"",
        t=1.0,
        seq=7,
        display=0,
        meta={"windows": 1},
    )
    s.ring = SimpleNamespace(newest=lambda: frame)
    return s


def test_a_loopback_client_gets_a_real_element_read(monkeypatch: Any) -> None:
    import drishti.structure.reader as seam

    monkeypatch.setattr(seam, "make_reader", lambda **_: SimpleNamespace(read=lambda: [Element()]))
    s = session_with(ws("127.0.0.1"))
    Session.refresh_elements(s)
    assert s.elements.payload is not None, "a loopback client on Windows got no element table"
    assert s.elements.payload["elements"], s.elements.payload


def test_a_client_elsewhere_gets_none(monkeypatch: Any) -> None:
    import drishti.structure.reader as seam

    monkeypatch.setattr(seam, "make_reader", lambda **_: SimpleNamespace(read=lambda: [Element()]))
    s = session_with(ws("10.1.2.3"))
    Session.refresh_elements(s)
    assert s.elements.payload is None, "a remote client's brain read a screen that is not its own"


def test_a_loopback_client_on_linux_reads_through_atspi(monkeypatch: Any) -> None:
    """The gate used to say Windows only, so `structure/atspi_linux.py` was never called.

    Same machine is the fact the reader needs; the desktop decides which reader. A
    Linux client on this machine is read through AT-SPI, and the table reaches the
    store the same way a Windows one does.
    """
    import drishti.structure.reader as seam

    asked: list[str] = []

    def make_reader(**kwargs: Any) -> Any:
        asked.append(str(kwargs.get("platform")))
        return SimpleNamespace(read=lambda: [Element()])

    monkeypatch.setattr(seam, "make_reader", make_reader)
    s = session_with(ws("127.0.0.1"))
    s.platform = "linux"
    Session.refresh_elements(s)
    assert s.elements.payload is not None, "a Linux brain on this machine read nothing"
    assert s.elements.payload["elements"], s.elements.payload
    assert asked == ["linux"], asked


def test_a_loopback_client_on_macos_still_gets_none(monkeypatch: Any) -> None:
    """Same machine is necessary, not sufficient: there is no macOS reader in this build."""
    import drishti.structure.reader as seam

    monkeypatch.setattr(seam, "make_reader", lambda **_: SimpleNamespace(read=lambda: [Element()]))
    s = session_with(ws("127.0.0.1"))
    s.platform = "macos"
    Session.refresh_elements(s)
    assert s.elements.payload is None, "a macOS brain read a tree this build cannot read"
    assert "no accessibility reader for" in s.elements.note
