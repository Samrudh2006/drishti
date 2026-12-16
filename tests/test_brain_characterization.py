"""What the vendored brain loop does today, function by function.

This is the first slice of the preparation for porting `src/vendored/brain/loop.py`,
which is 1,839 lines and too big for one series. This slice pins everything that
sits outside the `Brain` class itself: the focus and shortcut rules the loop asks
before it acts, the loose app-name match, the config and result defaults, the
printer, the mono-to-session clock hop, and the timing table.

What is not pinned here: `Brain`'s turn loop, which needs a scripted provider, a
frame ring and a sink. `tests/test_engine_vendored_parity.py` already runs the
same scripted session through both loops and compares the executed actions, so
that is the proof the turn loop keeps its behaviour when it moves.

`MODULE` is the one line the port changes.
"""

from __future__ import annotations

import importlib
import io
from typing import Any

import pytest

MODULE = "vendored.brain.loop"

brain = importlib.import_module(MODULE)

from drishti.engine.commands import Command  # noqa: E402
from vendored.clock import ActionTiming, SessionClock  # noqa: E402


def cmd(verb: str, **args: Any) -> Any:
    """A checked command, the shape the loop passes around."""
    return Command(verb, dict(args), f"{verb} {args}".strip())


# -- which lines may move keyboard focus ------------------------------------


@pytest.mark.parametrize(
    "verb, args",
    [
        ("click", {"element": 3}),
        ("open", {"app": "Mail"}),
        ("type", {"text": "hello"}),
        ("el_focus", {"element": 1}),
        ("el_type", {"element": 1, "text": "hi"}),
        ("el_press", {"element": 1}),
        ("double", {"element": 2}),
        ("click", {"x": 100, "y": 200}),
    ],
)
def test_a_line_that_may_move_focus_says_so(verb: str, args: dict[str, Any]) -> None:
    assert brain.moves_focus(cmd(verb, **args)) is True


@pytest.mark.parametrize(
    "verb, args",
    [
        ("say", {"text": "done"}),
        ("scroll", {"dx": 0, "dy": 3}),
        ("wait", {"seconds": 1}),
        ("done", {"summary": "saved"}),
    ],
)
def test_a_line_that_cannot_move_focus_says_so(verb: str, args: dict[str, Any]) -> None:
    assert brain.moves_focus(cmd(verb, **args)) is False


def test_a_lone_modifier_does_not_count_as_a_focus_move() -> None:
    assert brain.moves_focus(cmd("press", keys=["cmd"])) is False
    assert brain.moves_focus(cmd("press", keys=["shift"])) is False


def test_any_other_key_may_move_focus() -> None:
    assert brain.moves_focus(cmd("press", keys=["escape"])) is True
    assert brain.moves_focus(cmd("press", keys=["cmd", "n"])) is True
    assert brain.moves_focus(cmd("press", keys=["tab"])) is True


def test_holding_a_key_may_move_focus_unless_it_is_a_modifier() -> None:
    for modifier in ("cmd", "control", "option", "shift", "fn"):
        assert brain.moves_focus(cmd("hold", key=modifier)) is False
    assert brain.moves_focus(cmd("hold", key="all")) is True
    assert brain.moves_focus(cmd("hold", key="a")) is True
    assert brain.moves_focus(cmd("release", key="escape")) is True


# -- system-wide shortcuts --------------------------------------------------


def press(*keys: str) -> Any:
    return cmd("press", keys=list(keys))


def test_a_system_shortcut_is_recognised_on_its_platform() -> None:
    assert brain.global_shortcut(press("cmd", "space"), "macos") is True
    assert brain.global_shortcut(press("cmd", "tab"), "windows") is True
    assert brain.global_shortcut(press("option", "tab"), "linux") is True


def test_a_shortcut_from_another_platform_is_not_one_here() -> None:
    assert brain.global_shortcut(press("cmd", "space"), "windows") is False
    assert brain.global_shortcut(press("option", "f2"), "macos") is False


def test_a_right_hand_modifier_counts_as_the_same_key() -> None:
    assert brain.global_shortcut(press("rightcmd", "space"), "macos") is True


def test_only_a_press_can_be_a_system_shortcut() -> None:
    assert brain.global_shortcut(cmd("hold", keys=["cmd", "space"]), "macos") is False


def test_the_shortcut_lists_cover_three_platforms() -> None:
    assert set(brain.GLOBAL_COMBOS) == {"macos", "windows", "linux"}


# -- is the app in front the one we asked for -------------------------------


@pytest.mark.parametrize(
    "opened, front, same",
    [
        ("Mail", "Mail", True),
        ("Chrome", "Google Chrome", True),
        ("Google Chrome", "Chrome", True),
        ("mail", "Mail", True),
        ("Safari.app", "Safari", True),
        ("Downloads", "Finder", True),
        ("Mail", "Notes", False),
        ("", "Mail", False),
        ("Mail", "", False),
    ],
)
def test_the_loose_app_match(opened: str, front: str, same: bool) -> None:
    assert brain.same_app(opened, front) is same


# -- the shapes the loop passes around --------------------------------------


def test_the_config_defaults() -> None:
    cfg = brain.BrainConfig()
    assert (cfg.max_turns, cfg.frames_per_turn, cfg.dry_run, cfg.verify_done) == (6, 1, True, True)
    assert (cfg.app_response_timeout_s, cfg.done_threshold) == (1.5, 0.5)


def test_a_result_starts_with_nothing_in_it() -> None:
    result = brain.RunResult("done")
    assert (result.status, result.summary, result.turns, result.commands) == ("done", "", 0, 0)
    assert (result.timings, result.error, result.verified_p, result.failed_model) == ([], None, None, "")


def test_the_stopped_before_send_marker_is_its_own_word() -> None:
    assert brain.STOPPED_BEFORE_SEND == "stopped_before_send"


def test_the_printer_stamps_every_line_with_the_session_clock() -> None:
    clock = SessionClock()
    out = io.StringIO()
    say = brain.Printer(clock, out)
    say("hello")
    say.raw("plain")
    printed = out.getvalue().splitlines()
    assert printed[0].endswith(" hello")
    assert printed[0].startswith("[")
    assert printed[1] == "plain"


def test_a_mono_time_becomes_a_session_time_or_stays_unknown() -> None:
    clock = SessionClock()
    assert brain._mono_to_session(clock, None) is None
    assert brain._mono_to_session(clock, 5.0) == clock.from_mono(5.0)


# -- the timing table -------------------------------------------------------


def test_the_timing_table_names_its_columns_and_a_missing_mark() -> None:
    table = brain.timing_table([ActionTiming(1, 2, "click(3)")])
    head, rule, row = table.splitlines()
    assert head.split()[0] == "#"
    assert head.split()[1] == "command"
    assert set(table.splitlines()[0].split()[2:]) == {
        "obs",
        "net",
        "inf",
        "line",
        "disp",
        "app",
        "fb",
        "total",
    }
    assert set(rule) == {"-"}
    assert row.startswith("1.2")
    assert "click(3)" in row
    assert row.count("-") == 8  # no mark was recorded for any stage


def test_a_long_command_is_cut_to_fit_the_table() -> None:
    long = 'type "' + "x" * 60 + '"'
    table = brain.timing_table([ActionTiming(1, 1, long)])
    assert long[:31] + "..." in table
    assert long not in table
