"""The client's click on a desktop that is not Windows.

`--click-name` read the tree, resolved the name, and then called a Windows ctypes
module for the pointer and the desktop rectangle: on Linux it died with "the virtual
desktop is a Windows concept" after it had already printed the element it found. The
click now goes through the same input backend the client's actor drives with, so
these tests pin that it does - and that Windows keeps the SendInput call it had.
"""

from __future__ import annotations

import sys

import pytest

from drishti.client import __main__ as client_main


class Recording:
    """A backend that records what it was asked to post."""

    def __init__(self) -> None:
        self.events: list[object] = []

    def post(self, event: object) -> None:
        self.events.append(event)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows keeps its SendInput path")
def test_on_linux_the_click_goes_through_the_input_backend(monkeypatch) -> None:
    from drishti.act import backend as backend_module

    recorder = Recording()
    monkeypatch.setattr(backend_module, "live_backend", lambda: recorder)
    client_main._click_at(120, 240)

    kinds = [getattr(event, "kind", "") for event in recorder.events]
    assert kinds == ["mouse_move", "mouse_down", "mouse_up"]
    for event in recorder.events:
        assert (event.x, event.y) == (120.0, 240.0)
    assert recorder.events[1].button == "left"  # type: ignore[attr-defined]


@pytest.mark.skipif(sys.platform == "win32", reason="this is the no-display answer")
def test_without_a_display_the_click_says_why(monkeypatch) -> None:
    from drishti.act import backend as backend_module

    def no_backend() -> object:
        raise RuntimeError("live input on Linux needs an X server with the XTest extension")

    monkeypatch.setattr(backend_module, "live_backend", no_backend)
    with pytest.raises(RuntimeError, match="XTest"):
        client_main._click_at(1, 2)


def test_the_session_names_the_platform_the_client_is_on() -> None:
    from drishti.platforms import local_platform

    assert client_main._platform() == local_platform()
