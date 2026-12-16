"""The pill's running step comes from the task, not from a drawing.

Every step it shows is a line the engine sent, and a tick is an acknowledgement
from the client. These tests are the difference between a running-step indicator
and decoration.
"""

from __future__ import annotations

from drishti.pill.feed import PillFeed


def test_a_sent_line_becomes_the_running_step() -> None:
    feed = PillFeed()
    feed.started("open Notepad")
    feed.command('open "Notepad"')
    assert feed.running_step() == 'open "Notepad"'
    assert feed.ticked() == []


def test_a_step_is_ticked_only_when_the_client_acknowledges_it() -> None:
    feed = PillFeed()
    feed.command('open "Notepad"')
    assert feed.ticked() == []
    feed.result(True)
    assert feed.ticked() == ['open "Notepad"']
    assert feed.running_step() == ""


def test_a_refused_line_marks_the_step_failed_and_does_not_tick_it() -> None:
    feed = PillFeed()
    feed.command("click #99")
    feed.result(False)
    states = [step.state for step in feed.model.steps]
    assert states == ["failed"], states
    assert feed.ticked() == []
    assert feed.running_step() == ""


def test_the_second_line_ticks_the_first_and_runs_the_second() -> None:
    feed = PillFeed()
    feed.command('open "Notepad"')
    feed.result(True)
    feed.command('type "hello"')
    assert [step.state for step in feed.model.steps] == ["done", "running"]
    assert feed.running_step() == 'type "hello"'


def test_a_new_line_without_an_acknowledgement_still_finishes_the_last_one() -> None:
    """The engine moving on is itself the end of the previous step."""
    feed = PillFeed()
    feed.command('open "Notepad"')
    feed.command('type "hello"')
    assert [step.state for step in feed.model.steps] == ["done", "running"]


def test_finishing_leaves_nothing_marked_as_running() -> None:
    feed = PillFeed()
    feed.command('open "Notepad"')
    feed.finished(ok=True)
    assert [step.state for step in feed.model.steps] == ["done"]
    assert feed.running_step() == ""


def test_a_failed_task_does_not_leave_a_tick_on_a_running_step() -> None:
    feed = PillFeed()
    feed.command('open "Notepad"')
    feed.failed("the app is not on this machine")
    assert [step.state for step in feed.model.steps] == ["failed"]
    # A task with a list stays a list: the failed row carries the reason and the
    # header follows the worst outcome, instead of collapsing to a single line.
    assert feed.model.phase == "plan"
    assert feed.model.worst() == "failed"
    assert feed.model.steps[0].reason == "the app is not on this machine"


def test_a_shown_plan_is_on_screen_before_anything_runs() -> None:
    """The plan arrives before the first line, and no step claims to be running."""
    feed = PillFeed()
    feed.plan_shown(["open Notepad", "type hello"])
    assert [step.text for step in feed.model.steps] == ["open Notepad", "type hello"]
    assert [step.state for step in feed.model.steps] == ["pending", "pending"]
    assert feed.running_step() == ""
    assert feed.ticked() == []


def test_the_plan_moves_from_pending_to_running_as_the_lines_go() -> None:
    feed = PillFeed()
    feed.plan_shown(["open Notepad", "type hello"])
    feed.command('open "Notepad"')
    assert [step.state for step in feed.model.steps] == ["running", "pending"]
    feed.result(True)
    feed.command('type "hello"')
    assert [step.state for step in feed.model.steps] == ["done", "running"]


def test_the_instructions_waiting_behind_the_plan_are_kept() -> None:
    """Several asks in one breath: the pill shows what is queued behind this one."""
    feed = PillFeed()
    feed.plan_shown(["open Notepad"])
    feed.queued(["type hello", "open Calculator"])
    assert feed.model.queue == ["type hello", "open Calculator"]
    # An empty title is not a queued instruction and must not appear as one.
    feed.queued(["", "  ", "open Calculator"])
    assert feed.model.queue == ["open Calculator"]


def test_a_finished_queue_is_cleared_when_the_pill_goes_back_to_waiting() -> None:
    feed = PillFeed()
    feed.queued(["type hello"])
    feed.model.hold()
    assert feed.model.queue == []
