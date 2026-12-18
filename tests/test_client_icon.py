"""The icon in the client: shown on every run, and a press that goes where it means.

`pill.face` decides the face and what a press means; `client.icon.Icon` puts that on the
surface the indicator already builds and sends the press. Everything that draws is
injected, so the routing is tested here on a machine with no display, and the runner step
(`scripts/ci/icon_entry_check.py`) is what proves the window actually appears on Windows.
"""

from __future__ import annotations

from typing import Any

from drishti.client import icon as icon_module
from drishti.pill import face as face_module


class FakeIndicator:
    """The indicator's two calls the icon makes, recorded."""

    def __init__(self) -> None:
        self.states: list[tuple[str, str]] = []
        self.closed = 0

    def _set(self, state: str, detail: str = "") -> None:
        self.states.append((state, detail))

    def close(self) -> None:
        self.closed += 1


def built() -> tuple[list[Any], Any]:
    made: list[Any] = []

    def build() -> FakeIndicator:
        indicator = FakeIndicator()
        made.append(indicator)
        return indicator

    return made, build


def test_a_fresh_machine_shows_the_no_model_face_and_says_it() -> None:
    made, build = built()
    icon = icon_module.Icon(build=build).show(model_ready=False)
    assert icon.face == face_module.NO_MODEL
    assert made[0].states == [(face_module.NO_MODEL, face_module.NO_MODEL_LINE)]


def test_a_ready_machine_shows_the_ready_face_with_no_sentence() -> None:
    made, build = built()
    icon = icon_module.Icon(build=build).show(model_ready=True)
    assert icon.face == face_module.READY
    assert made[0].states == [(face_module.READY, "")]


def test_the_surface_is_built_once_and_reused() -> None:
    made, build = built()
    icon = icon_module.Icon(build=build).show(model_ready=False)
    icon.show(model_ready=True)
    assert len(made) == 1, "a second window was opened for the same icon"
    assert [state for state, _ in made[0].states] == [face_module.NO_MODEL, face_module.READY]


def test_a_press_with_no_model_opens_setup() -> None:
    _, build = built()
    opened: list[str] = []
    icon = icon_module.Icon(open_setup=lambda: opened.append("setup"), build=build).show(model_ready=False)
    assert icon.press() == "setup"
    assert opened == ["setup"]


def test_a_press_when_ready_starts_listening_instead() -> None:
    _, build = built()
    heard: list[str] = []
    icon = icon_module.Icon(listen=lambda: heard.append("listen"), build=build).show(model_ready=True)
    assert icon.press() == "listen"
    assert heard == ["listen"]


def test_routing_after_the_page_exists_moves_the_press() -> None:
    """The icon is built before the page; the page's URL arrives later."""
    _, build = built()
    seen: list[str] = []
    icon = icon_module.Icon(build=build).show(model_ready=False)
    icon.route(open_setup=lambda: seen.append("page"))
    icon.press()
    assert seen == ["page"]


def test_closing_lets_the_surface_go_and_a_press_after_it_is_harmless() -> None:
    made, build = built()
    icon = icon_module.Icon(build=build).show(model_ready=True)
    icon.close()
    assert made[0].closed == 1
    assert icon.press() == "listen", "a press after close raised instead of doing nothing"
