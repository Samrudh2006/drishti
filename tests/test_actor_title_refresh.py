"""The window title is read again, because a window exists before its page does.

The searching scenario failed with "Untitled - Google Chrome" on a run whose own window
list showed "Example Domain - Google Chrome": the actor had the window and never read
its title a second time, so the page could load and the run could never see it.
"""

from __future__ import annotations

from typing import Any

from drishti.actor import DesktopActor


class Actor(DesktopActor):
    """An actor with the window calls replaced, so the logic can be read on any box."""

    def __init__(self) -> None:
        self.window = 42
        self.title = "Untitled - Google Chrome"
        self.exe = "chrome.exe"
        self.candidates = ("chrome.exe",)
        self.titles = ["Example Domain - Google Chrome"]

    def _title(self, _hwnd: int) -> str:
        return self.titles.pop(0) if self.titles else "Example Domain - Google Chrome"

    def _window_of(self, _exe: str) -> int:  # pragma: no cover - must not be needed
        raise AssertionError("a known window must not be looked for again")


def test_a_known_window_has_its_title_read_again() -> None:
    actor = Actor()
    assert actor.refresh_window() is True
    assert actor.title == "Example Domain - Google Chrome"
