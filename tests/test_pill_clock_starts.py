"""The task's clock starts when the task does, on every path that starts one.

The real-window check caught this and the renderer did not: the pill painted three
times in 2.2s and the two captures a second apart were identical, because the elapsed
string is drawn from `model.task_started`, and only the feed's `_begin` ever set it.
A pill driven through `PillModel.plan` - which is the path the window itself uses -
drew "0:00" on every frame, so the picture could not change and the clock looked
stopped while the task ran.
"""

from __future__ import annotations

import pytest

from drishti.pill.draw import render
from drishti.pill.model import PillModel
from drishti.pill.theme import PillTheme

THEME = PillTheme()


def test_a_plan_starts_the_task_clock() -> None:
    model = PillModel()
    assert model.task_started is None
    model.plan(["open Notepad", "type the notes"])
    assert model.task_started is not None, "the task started and its clock never did"


def test_the_picture_a_second_later_is_not_the_same_picture() -> None:
    """What the real window checks: two captures a second apart must differ."""
    model = PillModel()
    model.plan(["open Notepad", "type the notes"])
    started = model.task_started
    assert started is not None
    first = render(model, THEME, at=started + 1.0).convert("RGB")
    later = render(model, THEME, at=started + 2.0).convert("RGB")
    assert first.tobytes() != later.tobytes(), "the clock did not change the panel in a second"


def test_a_second_task_starts_its_own_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """The clock restarts, measured on a clock the test owns.

    This read `time.monotonic()` twice in a row and asserted the second reading was
    greater. On Windows the monotonic clock ticks about every 15.6 ms, so two plans in
    the same tick produced the same number and the test failed on the runner while
    passing on Linux - a test of the clock's resolution rather than of the model. The
    clock is now the test's to move, so the assertion is about what the model does with
    it: a task that starts thirty seconds after the first has a start time thirty
    seconds later, not the first task's.
    """
    from drishti.pill import model as model_module

    now = [100.0]
    monkeypatch.setattr(model_module.time, "monotonic", lambda: now[0])
    model = PillModel()
    model.plan(["open Notepad"])
    first = model.task_started
    assert first == 100.0, first
    model.stopped("stopped")
    now[0] = 130.0
    model.plan(["type the notes"])
    assert model.task_started == 130.0, "the second task kept the first task's clock"
