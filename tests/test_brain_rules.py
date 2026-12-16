"""The planner loop's own rules, without a session, a screen or a model.

moves_focus decides whether the client's last focus report may still be trusted;
global_shortcut decides whether a key combination belongs to the system rather
than the app; same_app decides whether what came to the front is what `open`
asked for. Each one is a rule the loop applies to every line, so they are tested
directly here rather than through a served brain.
"""

from __future__ import annotations

import pytest

from drishti.brain.loop import global_shortcut, moves_focus, same_app
from drishti.engine.commands import parse_line


def cmd(line: str):  # type: ignore[no-untyped-def]
    parsed = parse_line(line)
    assert not isinstance(parsed, Exception), line
    return parsed


@pytest.mark.parametrize(
    "line",
    ["click 10 20", "double 10 20", "drag 10 20 30 40", 'open "notepad"', 'type "hello"', "press Return", "press Escape", "hold right"],
)
def test_a_line_that_may_move_focus_says_so(line: str) -> None:
    assert moves_focus(cmd(line)) is True


@pytest.mark.parametrize("line", ["hold cmd", "release cmd", "press cmd", "press shift", "hold shift"])
def test_a_bare_modifier_does_not_move_focus(line: str) -> None:
    assert moves_focus(cmd(line)) is False


def test_a_shortcut_is_the_system_s_not_the_app_s() -> None:
    # cmd+space is Spotlight on macOS and not a system combination on Windows.
    assert global_shortcut(cmd("press cmd+space"), "macos") is True
    assert global_shortcut(cmd("press cmd+space"), "windows") is False
    assert global_shortcut(cmd("press alt+tab"), "windows") is True


def test_a_key_that_is_not_a_press_is_never_a_global_shortcut() -> None:
    assert global_shortcut(cmd("hold cmd"), "macos") is False


@pytest.mark.parametrize(
    ("opened", "front", "expected"),
    [
        ("Chrome", "Google Chrome", True),
        ("Chrome", "chrome", True),
        ("Safari", "Finder", True),  # a folder opens in Finder
        ("Safari", "Mail", False),
        ("", "Mail", False),
    ],
)
def test_what_came_to_the_front_is_what_open_asked_for(opened: str, front: str, expected: bool) -> None:
    assert same_app(opened, front) is expected
