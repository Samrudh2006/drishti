"""The task's clock starts when the task does, on every path that starts one.

The real-window check caught this and the renderer did not: the pill painted three
times in 2.2s and the two captures a second apart were identical, because the elapsed
string is drawn from `model.task_started`, and only the feed's `_begin` ever set it.
A pill driven through `PillModel.plan` - which is the path the window itself uses -
drew "0:00" on every frame, so the picture could not change and the clock looked
stopped while the task ran.
"""

from __future__ import annotations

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


def test_a_second_task_starts_its_own_clock() -> None:
    model = PillModel()
    model.plan(["open Notepad"])
    first = model.task_started
    model.stopped("stopped")
    model.plan(["type the notes"])
    assert model.task_started is not None and first is not None
    assert model.task_started > first, "the second task kept the first task's clock"
