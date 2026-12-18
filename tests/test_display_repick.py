"""A session that is already capturing must follow the screens when they change.

The bug this covers: `pick_display` ran once, when the capturer was built, and the
capturer grabs with the geometry it was given on every frame. Plug in a monitor, unplug
one, dock a laptop, or drag the window the person asked about onto the other screen, and
the brain kept photographing the screen it started on - or a screen that is no longer
there at all - while the model was told that is what the person was looking at.

Two things are tested: the decision (`repick` says whether the pick changed), and the
place it is asked from (a call that reaches a session already capturing re-picks).
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from drishti.capture import displays
from drishti.engine.types import DisplayGeometry


def screen(display_id: int, x: float = 0.0, width: float = 1920.0) -> DisplayGeometry:
    return DisplayGeometry(display_id=display_id, x=x, y=0.0, width_pt=width, height_pt=1080.0, scale=1.0)


@pytest.fixture()
def two_screens(monkeypatch: pytest.MonkeyPatch) -> list[DisplayGeometry]:
    screens = [screen(1), screen(2, x=1920.0)]
    monkeypatch.setattr(displays, "list_displays", lambda: list(screens))
    monkeypatch.setattr(displays, "cursor_position", lambda: (100.0, 100.0))
    return screens


def test_an_unchanged_set_asks_for_nothing(two_screens: list[DisplayGeometry]) -> None:
    assert displays.repick(screen(1)) is None


def test_a_monitor_that_goes_away_is_replaced_by_one_that_is_there(two_screens: list[DisplayGeometry]) -> None:
    two_screens.pop(0)  # the screen under the cursor is unplugged
    fresh = displays.repick(screen(1))
    assert fresh is not None
    assert fresh.display_id == 2


def test_a_screen_that_moves_is_the_same_screen_in_a_new_place(two_screens: list[DisplayGeometry]) -> None:
    two_screens[0] = screen(1, x=-1920.0)  # moved to the left of the other one
    fresh = displays.repick(screen(1))
    assert fresh is not None
    assert fresh.display_id == 1
    assert fresh.x == -1920.0


def test_a_pinned_display_is_followed_by_index(two_screens: list[DisplayGeometry]) -> None:
    # index 2 is the second screen in the sorted list, whatever the cursor is over.
    fresh = displays.repick(screen(1), index=2)
    assert fresh is not None
    assert fresh.display_id == 2


def test_no_screen_at_all_keeps_the_one_in_hand(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(displays, "list_displays", lambda: [])
    # Asleep or locked: the geometry stays, the next grab fails and says so.
    assert displays.repick(screen(1)) is None


def test_a_call_into_a_capturing_session_re_picks(monkeypatch: pytest.MonkeyPatch) -> None:
    from drishti.server.session import Session

    calls: list[str] = []
    fake: Any = SimpleNamespace(
        capture=SimpleNamespace(display=screen(1)),
        _repick_display=lambda: calls.append("repick"),
        should_capture=lambda op: pytest.fail("a session already capturing must not be asked to start again"),
    )
    Session.start_capture(fake, "call")
    assert calls == ["repick"]
