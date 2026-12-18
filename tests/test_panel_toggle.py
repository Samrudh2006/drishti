"""The chord's toggle, proved without a window.

Run 50341206581 failed the chord step because the runner does not paint the pill: the job's
console covers its rectangle in every screenshot, so "open" and "closed" cannot be told apart
from the screen there. That is a property of a headless session, not of the chord.

So the toggle's logic is proved here, with the icon stubbed, and the visual proof happens once
on a machine with a compositor. Two proofs of different things, each saying what it covers:
these tests do not prove the chord reaches the client, and the Windows check does not prove the
state machine on a runner that cannot paint it.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any


def entry() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "drishti_client_main", Path(__file__).resolve().parents[1] / "src" / "drishti" / "client" / "__main__.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Icon:
    """The two calls the toggle makes, recorded in order."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.model_ready = False

    def hide(self) -> None:
        self.calls.append("hide")

    def show(self, **_kwargs: Any) -> None:
        self.calls.append("show")


def test_the_chord_opens_a_closed_panel_and_closes_an_open_one() -> None:
    module = entry()
    icon = Icon()
    shown = [False]
    module._toggle(icon, shown)
    assert icon.calls == ["show"], "the first press must open the panel"
    assert shown[0] is True
    module._toggle(icon, shown)
    assert icon.calls == ["show", "hide"], "the second press must close it"
    assert shown[0] is False
    module._toggle(icon, shown)
    assert icon.calls == ["show", "hide", "show"], "the third press must open it again"


def test_a_panel_that_starts_open_closes_first() -> None:
    module = entry()
    icon = Icon()
    shown = [True]
    module._toggle(icon, shown)
    assert icon.calls == ["hide"], "a panel that is already open must close on the first press"
    assert shown[0] is False


def test_the_toggle_asks_the_icon_whether_a_model_is_ready() -> None:
    module = entry()
    shown = [False]
    seen: list[Any] = []

    class Recording(Icon):
        def show(self, **kwargs: Any) -> None:
            seen.append(kwargs.get("model_ready"))
            super().show(**kwargs)

    icon = Recording()
    icon.model_ready = True
    module._toggle(icon, shown)
    assert seen == [True], f"the panel was shown with model_ready={seen}"
