"""Guide mode refuses acting lines, and drawing stops at the limit instead of at the user."""

from __future__ import annotations

import pytest

from drishti.engine.decide import parse
from drishti.engine.policy import (
    GUIDE_VERBS,
    MAX_POINTS_PER_STROKE,
    MAX_STROKES_PER_TURN,
    StrokeBudget,
    guide_refusal,
)


def decision(line: str):  # type: ignore[no-untyped-def]
    parsed = parse(line)
    assert parsed is not None, line
    return parsed


# -- Guide mode -------------------------------------------------------------


@pytest.mark.parametrize("line", ['click 10 20', 'type "hello"', "press ctrl+s", "scroll 1 2 0 300"])
def test_guide_mode_refuses_every_acting_line(line: str) -> None:
    reason = guide_refusal(decision(line), mode="guide")
    assert reason and "does not act" in reason
    assert "Switch to Background or Drive to let it act." in reason


@pytest.mark.parametrize("line", ['point 10 20 "here"', 'say "it is in the menu"', 'done "shown"',
                                  'box 10 20 30 40 "Send"', 'label 10 20 "here"'])
def test_guide_mode_allows_showing_and_talking(line: str) -> None:
    assert guide_refusal(decision(line), mode="guide") == ""


def test_a_normal_session_refuses_nothing_on_that_ground() -> None:
    assert guide_refusal(decision("click 10 20"), mode="act") == ""


def test_guide_verbs_are_the_ones_the_prompt_offers() -> None:
    assert {"point", "say", "done"} <= GUIDE_VERBS
    assert "click" not in GUIDE_VERBS and "type" not in GUIDE_VERBS


# -- drawing limits ---------------------------------------------------------


def test_a_stroke_is_counted_and_the_points_reset() -> None:
    budget = StrokeBudget()
    assert budget.check(decision("drag 1 2 3 4")) == ""
    assert budget.check(decision("move 5 5")) == ""
    assert budget.check(decision("move 6 6")) == ""
    assert budget.used == (1, 2)
    assert budget.check(decision("drag 7 8 9 10")) == ""
    assert budget.used == (2, 0)


def test_past_the_stroke_limit_the_line_is_refused_with_a_reason() -> None:
    budget = StrokeBudget(max_strokes=2)
    budget.check(decision("drag 1 2 3 4"))
    budget.check(decision("drag 1 2 3 4"))
    reason = budget.check(decision("drag 1 2 3 4"))
    assert reason and "2 strokes" in reason
    assert budget.refused == 1


def test_past_the_point_limit_the_line_is_refused() -> None:
    budget = StrokeBudget(max_points=3)
    budget.check(decision("drag 1 2 3 4"))
    for _ in range(3):
        assert budget.check(decision("move 1 1")) == ""
    assert "3 points" in budget.check(decision("move 1 1"))


def test_ink_shapes_count_as_strokes_too() -> None:
    budget = StrokeBudget(max_strokes=1)
    assert budget.check(decision("box 10 20 30 40")) == ""
    assert budget.check(decision("circle 10 10 20")) != ""


def test_a_new_turn_starts_with_a_clean_budget() -> None:
    budget = StrokeBudget(max_strokes=1)
    budget.check(decision("drag 1 2 3 4"))
    budget.check(decision("drag 1 2 3 4"))
    budget.reset()
    assert budget.used == (0, 0)
    assert budget.check(decision("drag 1 2 3 4")) == ""


def test_the_defaults_are_written_down() -> None:
    assert MAX_STROKES_PER_TURN >= 4
    assert MAX_POINTS_PER_STROKE >= 20
