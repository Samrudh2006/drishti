"""What runs is the plan that was shown and approved, or it does not run.

Three ways a plan changes after the go - a step, a target, an argument - and each one
has to be refused. The tests below change one thing at a time so the refusal is the
thing being proved, not the coincidence of a hash.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from drishti.engine import planbinding
from drishti.engine.commands import Command
from drishti.engine.sink import ClientSink

PLAN = ["click #3", 'type #7 "quarterly report"', "press #9"]


def approval(steps: list[str] = PLAN, digest: str | None = None) -> planbinding.Approval:
    return planbinding.Approval(task=1, steps=tuple(steps), digest=digest or planbinding.digest(steps))


# -- the hash ---------------------------------------------------------------


def test_the_same_plan_has_the_same_hash_however_it_is_spaced() -> None:
    assert planbinding.digest(["click #3", 'type #7 "a b"']) == planbinding.digest(["  click   #3 ", 'type #7 "a b"'])


@pytest.mark.parametrize("changed", [
    ["click #4", 'type #7 "quarterly report"', "press #9"],       # a target
    ["click #3", 'type #7 "quarterly report!"', "press #9"],      # an argument
    ["click #3", "press #9", 'type #7 "quarterly report"'],       # the order
    ["click #3", 'type #7 "quarterly report"'],                   # a step removed
])
def test_any_change_to_the_plan_changes_the_hash(changed: list[str]) -> None:
    assert planbinding.digest(changed) != planbinding.digest(PLAN)


def test_an_empty_plan_is_not_an_approval() -> None:
    assert planbinding.digest([]) == planbinding.REFUSED_DIGEST
    assert not approval([]).bound


# -- the binding ------------------------------------------------------------


def test_the_approved_steps_are_covered() -> None:
    approved = approval()
    assert approved.bound
    for step in PLAN:
        assert approved.covers(step), step


def test_a_plan_that_changed_after_the_go_covers_nothing() -> None:
    """The hash is the approval: a different plan under the old hash is not approved."""
    forged = planbinding.Approval(
        task=1,
        steps=("click #4", 'type #7 "quarterly report"', "press #9"),
        digest=planbinding.digest(PLAN),  # the hash of what the person actually saw
    )
    assert not forged.bound
    for step in forged.steps:
        assert not forged.covers(step)
    assert "changed after you approved it" in forged.check("click #4")


def test_a_step_that_was_not_shown_is_refused() -> None:
    approved = approval()
    why = approved.check("click #8")
    assert why and "not in the plan you approved" in why


def test_a_changed_target_is_refused() -> None:
    approved = approval()
    assert approved.check("click #3") == ""
    assert approved.check("click #4")  # same verb, a different control


def test_a_changed_argument_is_refused() -> None:
    approved = approval()
    assert approved.check('type #7 "quarterly report"') == ""
    assert approved.check('type #7 "annual report"')


def test_a_step_runs_no_more_times_than_the_plan_showed() -> None:
    approved = approval()
    assert approved.check("press #9") == ""
    approved.took("press #9")
    why = approved.check("press #9")
    assert why and "fewer times" in why


def test_a_line_is_not_covered_by_a_different_one_that_looks_like_it() -> None:
    approved = approval()
    assert approved.check('type  #7   "quarterly report"') == ""  # spacing between words is not a change
    assert approved.check('type #7 "quarterly reports"')


# -- the sink holds the run to the plan -------------------------------------


def session(approved: Any) -> Any:
    return SimpleNamespace(
        clock=SimpleNamespace(now=lambda: 0.0),
        pending_plan=None,
        plan_refusals=[],
        line_task=1,
        scripted_ok=lambda mode: True,
        mode="background",
        local=False,
        state={"frontmost_app": "Notepad"},
        target_app=None,
        platform="windows",
        app_permissions=None,
        approved_plan=approved,
        posted_lines=[],
    )


def test_the_sink_refuses_a_line_the_plan_does_not_contain() -> None:
    s = session(approval())
    out = asyncio.run(ClientSink(s).execute(Command("click", {"x": 1, "y": 2, "el": 4}, "click #4"), None))
    assert out.error and out.error.startswith("plan_changed")
    assert s.plan_refusals and s.plan_refusals[0]["line"] == "click #4"


def test_the_sink_refuses_every_line_of_a_plan_whose_hash_does_not_match() -> None:
    forged = planbinding.Approval(task=1, steps=("click #4",), digest="not-the-hash")
    out = asyncio.run(ClientSink(session(forged)).execute(Command("click", {"x": 1, "y": 2, "el": 4}, "click #4"), None))
    assert out.error and out.error.startswith("plan_changed")


def test_the_sink_lets_a_covered_line_past_this_check() -> None:
    s = session(approval())
    assert ClientSink(s)._plan_changed(Command("click", {"x": 1, "y": 2, "el": 3}, "click #3")) == ""


def test_with_no_plan_approved_nothing_is_held_to_one() -> None:
    s = session(None)
    assert ClientSink(s)._plan_changed(Command("click", {"x": 1, "y": 2, "el": 3}, "click #3")) == ""
