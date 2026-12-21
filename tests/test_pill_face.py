"""The floating icon's decisions: what it says at rest, what a press does, where it sits.

He wants the app's face to be a small floating icon with everything reachable from it,
instead of a browser tab. The window is `pill.win.PillWindow` and it already draws the
listening indicator; what was missing is the part that decides the rest face, the meaning
of a press, and the icon's position between runs. That part is `pill.face`, and it is
pure, so these tests run on a machine with no display.

The no-model face is the one that matters most: on a fresh install it is the first thing
anyone sees, so it is the main screen rather than an error, and pressing it has to open
setup rather than do nothing.
"""

from __future__ import annotations

import json
from pathlib import Path

from drishti.pill import face


def test_a_machine_with_no_model_wears_the_no_model_face_and_says_so() -> None:
    chosen = face.face_for(model_ready=False)
    assert chosen == face.NO_MODEL
    assert face.label(chosen) == "no model yet"
    assert face.color(chosen) == "#b7791f", "a missing model is something to do, not a failure"
    # The line is the `no_model` row's title and fix, so the icon and the table agree.
    from drishti.failures import row as failure_row

    missing = failure_row("no_model")
    assert face.NO_MODEL_LINE == f"{missing.title}. {missing.fix}"


def test_a_missing_model_outranks_a_busy_or_stopped_run() -> None:
    """Nothing can run without a model, so 'working' would be a lie and 'ready' worse."""
    assert face.face_for(model_ready=False, busy=True) == face.NO_MODEL
    assert face.face_for(model_ready=False, stopped=True) == face.NO_MODEL


def test_a_ready_machine_is_idle_until_it_is_working_and_shows_a_stop() -> None:
    assert face.face_for(model_ready=True) == face.READY
    assert face.face_for(model_ready=True, busy=True) == face.WORKING
    assert face.face_for(model_ready=True, stopped=True) == face.STOPPED
    assert face.face_for(model_ready=True, busy=True, stopped=True) == face.STOPPED


def test_pressing_the_icon_with_no_model_opens_setup() -> None:
    assert face.pressed(face.NO_MODEL) == "setup"


def test_pressing_it_otherwise_starts_listening() -> None:
    assert face.pressed(face.READY) == "listen"
    assert face.pressed(face.WORKING) == "listen"


def test_a_drop_near_an_edge_snaps_to_the_nearest_one() -> None:
    # A 120x32 icon on a 1920x1080 screen.
    assert face.snap_to_edge(5, 500, 120, 32, 1920, 1080) == (24, 500)
    assert face.snap_to_edge(1790, 500, 120, 32, 1920, 1080) == (1776, 500)
    assert face.snap_to_edge(900, 3, 120, 32, 1920, 1080) == (900, 24)
    assert face.snap_to_edge(900, 1040, 120, 32, 1920, 1080) == (900, 1024)


def test_a_drop_in_a_corner_keeps_both_edges_it_is_near() -> None:
    x, y = face.snap_to_edge(1810, 1030, 120, 32, 1920, 1080)
    assert (x, y) == (1776, 1024), (x, y)


def test_a_screen_smaller_than_the_icon_still_gives_a_visible_spot() -> None:
    x, y = face.snap_to_edge(0, 0, 400, 200, 320, 240)
    assert x >= 0 and y >= 0, (x, y)


def test_the_icon_remembers_where_it_was_put(tmp_path: Path) -> None:
    path = face.store(tmp_path)
    assert face.remember(path, 1776, 500) is True
    assert face.restore(path, 120, 32, 1920, 1080) == (1776, 500)


def test_a_spot_on_a_monitor_that_is_gone_is_clamped_not_restored(tmp_path: Path) -> None:
    path = face.store(tmp_path)
    face.remember(path, 3000, 900)
    assert face.restore(path, 120, 32, 1920, 1080) == (1800, 900), "the icon came back off-screen"


def test_nothing_saved_and_a_broken_file_both_mean_the_caller_picks(tmp_path: Path) -> None:
    # tmp_path, not /tmp: on the Windows runner /tmp does not exist, and this test failed
    # there on the write rather than on the behaviour it is about.
    path = face.store(tmp_path / "does-not-exist-here")
    assert face.restore(path, 120, 32, 1920, 1080) is None
    broken = tmp_path / "broken-pill-position.json"
    broken.write_text("{not json", encoding="utf-8")
    assert face.restore(broken, 120, 32, 1920, 1080) is None
    broken.write_text(json.dumps({"x": "left"}), encoding="utf-8")
    assert face.restore(broken, 120, 32, 1920, 1080) is None


def test_a_folder_that_cannot_be_written_is_not_a_failure(tmp_path: Path) -> None:
    blocked = tmp_path / "file"
    blocked.write_text("not a folder", encoding="utf-8")
    assert face.remember(blocked / "nested" / "position.json", 10, 10) is False
