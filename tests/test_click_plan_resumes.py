"""The click plan is two replies, so a new turn resumes instead of pressing again.

The click run failed twice with `the click landed 3 times for 3 click lines`, and the
product was right at every step. The plan was ONE reply holding `click fx fy` and `done`,
and the fake provider repeats its LAST reply whenever a task asks again - which it does,
legitimately, when the screen did not change, because the product's rule is to say what it
measured and let the model choose another route (`tests/test_nothing_changed_sentence.py`,
a second route that works finishes the task). So the legitimate second turn was answered
with the plan from line 1, and line 1 is the click.

Written as two replies, the planner resumes: turn one the click, turn two the done, and a
turn after that repeats the done rather than pressing again. That is the fix, and it is in
the fixture because the fixture is what replays.

These tests use the provider's OWN splitter - `fake.create` reading the same file the
harness writes - so the separator in the plan is the separator the provider reads, rather
than a copy of the rule asserted against itself.
"""

from __future__ import annotations

from pathlib import Path

from drishti.engine.provider import fake
from scripts.ci.client_screen_check import click_plan


def the_replies(tmp_path: Path, monkeypatch) -> list[str]:  # type: ignore[no-untyped-def]
    plan = tmp_path / "plan-click.txt"
    plan.write_text(click_plan(288, 213), encoding="utf-8")
    monkeypatch.setenv("DRISHTI_FAKE_SCRIPT_FILE", str(plan))
    return list(fake.create("fake:", None).scripts)


def test_the_click_run_is_two_replies_not_one(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """One reply means every new turn re-sends the click, which is the replay."""
    replies = the_replies(tmp_path, monkeypatch)
    assert len(replies) == 2, f"the plan is {len(replies)} reply/replies, so a new turn replays it"


def test_the_click_reply_carries_no_done_and_the_done_reply_carries_no_click(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """The second turn must not be able to press again."""
    click, done = the_replies(tmp_path, monkeypatch)
    assert click.strip() == "click 288 213", click
    assert "done" not in click, click
    assert not any(line.startswith("click ") for line in done.splitlines()), done
    assert done.strip().startswith("done"), done


def test_the_click_is_where_the_plan_says_it_is() -> None:
    """The point the harness computed reaches the line the model reads."""
    assert click_plan(640, 360).startswith("click 640 360\n"), click_plan(640, 360)
