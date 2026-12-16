"""A plan before the first click: the steps, the rules, and what counts as a go."""

from __future__ import annotations

import pytest

from drishti.engine import plan


def test_a_numbered_plan_becomes_steps_in_order() -> None:
    reply = "1. open Notepad\n2. type hello\n3. done"
    assert plan.steps(reply) == ["open Notepad", "type hello", "done"]


def test_bullets_and_bare_lines_are_read_too() -> None:
    reply = "- open Notepad\n* type hello\nopen Calculator"
    assert plan.steps(reply) == ["open Notepad", "type hello", "open Calculator"]


def test_a_step_this_engine_cannot_send_is_not_part_of_the_plan() -> None:
    """A plan that names a verb we do not have is not a plan we can keep."""
    reply = "1. open Notepad\n2. hallucinate the answer\n3. type hello"
    assert plan.steps(reply) == ["open Notepad", "type hello"]


def test_an_answer_with_no_usable_step_is_refused() -> None:
    with pytest.raises(plan.PlanRefused):
        plan.steps("I would be happy to help you with that.")


def test_an_empty_answer_is_refused() -> None:
    with pytest.raises(plan.PlanRefused):
        plan.steps("")


def test_the_plan_is_capped_at_what_a_person_can_read() -> None:
    reply = "\n".join(f"{n}. open Notepad" for n in range(1, 20))
    assert len(plan.steps(reply)) == plan.MAX_STEPS


def test_only_an_explicit_yes_is_a_go() -> None:
    for answer in ("yes", "Yes.", "go ahead", "ok", "run it"):
        assert plan.approved(answer), answer
    for answer in ("", "what does the second step do?", "no", "wait", "maybe later"):
        assert not plan.approved(answer), answer


def test_the_prompt_asks_for_steps_and_nothing_else() -> None:
    messages = plan.prompt("open Notepad and type hello", screen="Notepad is open, empty")
    assert messages[0][0] == "system"
    assert str(plan.MAX_STEPS) in messages[0][1]
    assert "open Notepad and type hello" in messages[1][1]
    assert "Notepad is open, empty" in messages[1][1]
