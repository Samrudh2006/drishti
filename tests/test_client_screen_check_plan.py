"""The screen check's own plan, and the one thing that made two copies look like a bug.

The check drives the packaged client with a scripted planner: a plan file, one reply per
turn. The planner replays from its first line for every task, and the client splits a
sentence with several verbs into a task per verb - the harness learned this itself, in
`scripts/ci/windows_engine_session.py`, where the same mistake put "hellohello" in a box.

On 20 December the check asked for three things in one sentence ("open Notepad, type the
check line, then click the middle of the screen"), so the plan ran more than once and
Notepad ended up holding two copies of the check line. The run reported "read back 2" and
a night went into the retype, which was never the writer. These tests pin the shape that
prevents it: one instruction, so one task, so one run of the plan.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "ci"))

import client_screen_check as check  # noqa: E402


def test_the_check_asks_for_one_thing_so_the_plan_runs_once() -> None:
    """A second verb is a second task, and a second task replays the plan."""
    utterance = check.run_exe.__defaults__
    # The default utterance is the last positional default that is a sentence.
    said = [value for value in (utterance or ()) if isinstance(value, str) and " " in value][-1]
    assert " then " not in said.lower(), f"the utterance asks for more than one thing: {said!r}"
    assert "," not in said, f"the utterance asks for more than one thing: {said!r}"


def test_the_plan_carries_the_typed_line_exactly_once() -> None:
    plan = check.plan_text()
    assert plan.count(check.TYPED) == 1, plan
    assert plan.count("\ntype ") == 1, plan
    assert plan.startswith('open "Notepad"'), plan
    assert plan.rstrip().endswith('done "typed and clicked"'), plan


def test_the_plan_is_one_reply_not_one_reply_per_task() -> None:
    """No `---` separator: this plan is a single reply, executed once by one task."""
    assert "\n---\n" not in check.plan_text(), check.plan_text()
