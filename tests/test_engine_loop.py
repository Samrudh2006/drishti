"""Our core loop: budget, stop conditions, verification, and a scripted session."""

from __future__ import annotations

import pytest

from typing import Any

from drishti.engine.decide import parse
from drishti.engine.gate import Frame
from drishti.engine.loop import EngineLoop, Outcome, Run


class Frames:
    """A capture that hands out frames in order, then repeats the last one."""

    def __init__(self, frames: list[Frame]) -> None:
        self.frames = frames
        self.index = 0

    def newest(self) -> Frame | None:
        if not self.frames:
            return None
        frame = self.frames[min(self.index, len(self.frames) - 1)]
        self.index += 1
        return frame


def changed() -> Frame:
    return Frame(width=1000, height=800, meta={"windows": 3, "changed_rect": [0, 0, 900, 700]})


def quiet() -> Frame:
    return Frame(width=1000, height=800, meta={"windows": 3, "changed_rect": []})


def decision(line: str):  # type: ignore[no-untyped-def]
    parsed = parse(line)
    assert parsed is not None
    return parsed


def loop(
    script,
    *,
    frames=None,
    verify=True,
    max_steps=10,
    max_refusals=3,
    focus_role="AXSearchField",
    log=None,
    secure_field=None,
):  # type: ignore[no-untyped-def]
    """A loop whose decider reads one scripted turn after another."""
    turns = list(script)
    executed: list[str] = []

    def decide(frame: Frame, task: str, said, turn: Any = None) -> list:  # type: ignore[no-untyped-def]
        return turns.pop(0) if turns else [decision('done "finished"')]

    def execute(item) -> Outcome:  # type: ignore[no-untyped-def]
        executed.append(item.summary())
        return Outcome(True, verified=verify)

    engine = EngineLoop(
        capture=Frames(frames if frames is not None else [changed()] * 20),
        decide=decide,
        execute=execute,
        max_steps=max_steps,
        max_refusals=max_refusals,
        # These scripts press Return and are about something else, so the client says
        # the field owns its own submit and the Return rule lets it through. Without
        # this the rule would refuse every Return here and the subject - repeats,
        # failures, budgets - would be tested through a different path. A test that is
        # about the rule itself passes `focus_role=None` and reads what it did.
        focus_role=lambda: focus_role,
        secure_field=secure_field,
        log=log,
    )
    return engine, executed


# -- a whole turn -----------------------------------------------------------


def test_a_turn_runs_its_steps_and_stops_on_done() -> None:
    engine, executed = loop([[decision("click #12"), decision('done "sent the form"')]])
    run = engine.run("send the form")
    assert run.finished
    assert run.steps[0].summary == "click #12"
    assert run.steps[0].counts
    assert run.done_summary == "sent the form"
    assert executed == ["click #12"]


def test_a_step_that_was_not_verified_does_not_count() -> None:
    """An accepted line with no check behind it is not a failed step, and not a success.

    It used to end the turn as "step failed", which conflated "the client refused
    this" with "the client took it and nothing was checked". A dry run is the case
    that shows the difference: every line is accepted and nothing is carried out, so
    the plan must still run to the end and the task must end unverified, never done.
    """
    engine, _ = loop([[decision("click #12")]], verify=False)
    run = engine.run("send the form")
    assert not run.finished
    assert run.stopped != "step failed", "an accepted line was reported as a refused one"
    assert run.verified_steps == 0
    assert "[unverified]" in run.render()


def test_the_loop_stops_on_a_failed_step_instead_of_going_on() -> None:
    calls: list[str] = []

    def execute(item) -> Outcome:  # type: ignore[no-untyped-def]
        calls.append(item.summary())
        return Outcome(False, detail="the button was not there")

    engine = EngineLoop(
        capture=Frames([changed()] * 5),
        decide=lambda frame, task, said, turn=None: [decision("click #12"), decision("click #13")],
        execute=execute,
    )
    run = engine.run("send")
    assert run.stopped == "step failed"
    assert calls == ["click #12"]
    assert "the button was not there" in run.render()


def test_the_budget_stops_a_run_that_never_finishes() -> None:
    """Different actions every turn, so it is the budget that ends this, not the
    repeat guard: the same action three turns running is the guard's business."""
    engine, _ = loop([[decision(f"move {10 * turn} 10")] for turn in range(1, 21)], max_steps=3)
    run = engine.run("wander")
    assert run.stopped == "budget"
    assert len(run.steps) == 3


def test_three_turns_where_every_line_was_refused_stops_the_run() -> None:
    """The count is of turns that ran nothing, not of refusals anywhere in the run.

    A refusal is one line the gate or the table would not carry out. A long run can have
    one and still be worth finishing; three turns in a row where the model wrote nothing
    that ran is a run going nowhere, and it says so in those words.
    """
    turn = [parse("click #99", elements={12}), parse("click #98", elements={12})]
    engine, executed = loop([list(turn) for _ in range(4)], max_refusals=3)
    run = engine.run("click the ghosts")
    assert run.stopped == "3 turns in a row where every line was refused"
    assert "every one of them was refused" in run.detail
    assert executed == []


def test_refusals_spread_over_turns_do_not_end_a_run() -> None:
    """Three refused lines in three different turns, each with a line that ran."""
    script = [
        [parse("click #99", elements={12}), decision("click #12")],
        [parse("click #99", elements={12}), decision("click #13")],
        [parse("click #99", elements={12}), decision("click #14")],
        [decision('done "ok"')],
    ]
    engine, executed = loop(script, max_refusals=3)
    run = engine.run("do it")
    assert run.finished, run.stopped
    assert executed == ["click #12", "click #13", "click #14"]


def test_a_turn_that_runs_nothing_after_one_that_did_starts_the_count_again() -> None:
    script = [
        [decision("click #12")],
        [parse("click #99", elements={12})],
        [decision("click #12")],
        [parse("click #99", elements={12})],
        [decision('done "ok"')],
    ]
    engine, executed = loop(script, max_refusals=2)
    run = engine.run("do it")
    assert run.finished, run.stopped


def test_a_single_refusal_is_recorded_and_the_turn_goes_on() -> None:
    engine, executed = loop([[parse("click #99", elements={12}), decision("click #12"), decision('done "ok"')]])
    run = engine.run("do it")
    assert run.finished
    assert run.steps[0].ok is False and "not in the table" in run.steps[0].detail
    assert executed == ["click #12"]


def test_an_interrupt_stops_the_turn_and_says_why() -> None:
    engine, _ = loop([[decision("click #12")]] * 5)
    engine.interrupt("the user moved the mouse")
    run = engine.run("send")
    assert run.stopped == "interrupted (the user moved the mouse)"
    assert run.steps == []


def test_no_frame_is_reported_rather_than_guessed_at() -> None:
    engine, _ = loop([], frames=[])
    run = engine.run("send")
    assert run.stopped == "no frame"


def test_nothing_to_do_ends_the_turn_cleanly() -> None:
    engine, _ = loop([[]])
    run = engine.run("send")
    assert run.stopped == "nothing to do"


# -- the gate inside the loop ----------------------------------------------


def test_an_unchanged_frame_does_not_ask_for_a_decision() -> None:
    asked: list[Frame] = []

    def decide(frame: Frame, task: str, said, turn: Any = None) -> list:  # type: ignore[no-untyped-def]
        asked.append(frame)
        return [decision('done "nothing to change"')]

    frames = [quiet(), quiet(), quiet(), changed()]
    engine = EngineLoop(capture=Frames(frames), decide=decide, execute=lambda item: Outcome(True, True))
    run = engine.run("wait for it")
    assert len(asked) == 1, "only the frame that changed was decided on"
    # The turn was only `done`, so nothing was ever sent: that is a failure now,
    # not a finished run, and the point of this test is the frame count above.
    assert not run.finished
    assert run.stopped == "done with nothing sent"


def test_say_and_note_are_kept_and_not_executed() -> None:
    engine, executed = loop(
        [[decision('say "opening the form"'), decision('note "checked twice"'), decision('done "ok"')]]
    )
    run = engine.run("send")
    assert run.said == ["opening the form", "checked twice"]
    assert executed == []
    assert run.finished


def test_the_render_lists_every_step_with_its_state() -> None:
    engine, _ = loop([[decision("click #12"), decision("press ctrl+s"), decision('done "saved"')]])
    said = engine.run("save the file").render()
    assert said.startswith("save the file: done")
    assert "1. click #12 [ok]" in said
    assert "2. press ctrl+s [ok]" in said
    assert said.endswith("done: saved")


def test_a_run_with_no_steps_is_not_a_finished_run() -> None:
    assert not Run(task="x").finished


# -- a done has to match what was asked for -----------------------------------


def test_a_done_is_refused_when_the_typed_text_is_not_what_was_asked_for() -> None:
    """The bug from the real run: invented text, a counting step, and a done.

    The ack says the line ran. It does not say the field holds the sentence the
    person asked for, and a done that means "something ran" makes every other done
    untrustworthy.
    """
    engine, _ = loop([[decision('type "lorem ipsum"'), decision('done "typed the draft"')]])
    run = engine.run('type "first draft"')
    assert not run.finished
    assert run.stopped == "done with unverified text"


def test_a_done_is_accepted_when_the_text_matches() -> None:
    # The send is in the transcript because this test is about the text check, and a task
    # that ends on a bare type is now asked about sending first (see the nudge tests
    # below). Without it, the done that is accepted is the one after the nudge.
    engine, _ = loop([[decision('type "first draft"'), decision("click #4"), decision('done "typed the draft"')]])
    run = engine.run('type "first draft"')
    assert run.finished
    assert run.done_summary == "typed the draft"
    assert run.typed_unsent == 0


def test_extra_spacing_and_case_still_count_as_the_same_text() -> None:
    engine, _ = loop([[decision('type "First   Draft"'), decision('done "typed the draft"')]])
    run = engine.run('type "first draft"')
    assert run.finished


def test_no_literal_asked_for_means_no_refusal() -> None:
    """A check that fires on absence would break the ordinary "type the draft"."""
    engine, _ = loop([[decision('type "anything at all"'), decision('done "typed it"')]])
    run = engine.run("type the draft")
    assert run.finished


def test_a_done_after_typing_that_nobody_sent_is_asked_about_once() -> None:
    """The commonest false "done": text typed into a box, and nothing sent it.

    A field holding the text is the screen looking right while the task is not done -
    the search was never run, the message never went. The loop does not accept the done;
    it tells the model to look again, and only once, so a model that answers "it was
    already sent" is believed rather than looped.
    """
    engine, executed = loop(
        [
            [decision('type "quarterly numbers"'), decision('done "searched"')],
            [decision('done "the search ran when I typed it"')],
        ]
    )
    run = engine.run("search for the quarterly numbers")
    assert run.finished
    assert run.typed_unsent == 1, "the done after typing was accepted without a second look"
    assert any("sent" in line for line in run.said), run.said
    assert executed == ['type "quarterly numbers"'], "the nudge must not send anything by itself"
    assert run.turns == 2, "the nudge costs exactly one extra turn"


def test_a_done_after_a_real_send_costs_no_extra_turn() -> None:
    """The nudge must not fire when something did send the text."""
    engine, executed = loop([[decision('type "quarterly numbers"'), decision("click #4"), decision('done "searched"')]])
    run = engine.run("search for the quarterly numbers")
    assert run.finished
    assert run.typed_unsent == 0
    assert run.turns == 1
    assert executed == ['type "quarterly numbers"', "click #4"]


def test_a_step_that_did_not_type_at_all_is_not_a_done() -> None:
    engine, _ = loop([[decision("click #12"), decision('done "typed the draft"')]])
    run = engine.run('type "first draft"')
    assert not run.finished
    assert run.stopped == "done with unverified text"


def test_the_requested_literal_is_read_from_quotes_first() -> None:
    from drishti.engine.textcheck import requested_text

    assert requested_text('type "first draft" into the box') == "first draft"
    assert requested_text("type 'release notes'") == "release notes"
    assert requested_text("type hello") == "hello"


def test_a_request_that_names_a_thing_has_no_literal_to_compare() -> None:
    """Otherwise every ordinary request would be refused for not matching itself."""
    from drishti.engine.textcheck import requested_text

    for task in ("type the draft", "type your name", "write a summary", "type this"):
        assert requested_text(task) is None, task


def test_the_prompt_is_told_the_clients_platform_not_the_brains() -> None:
    """A Linux brain driving a Windows client was writing the macOS prompt.

    The planner was told cmd+space on a machine with no cmd key, which is a wrong
    instruction delivered with confidence - the worst kind.
    """
    import sys

    from drishti.engine import context

    if sys.platform == "win32":
        return  # the brain's own OS and the client's agree there, so this proves nothing
    windows = context.system_prompt(platform="windows")
    macos = context.system_prompt(platform="macos")
    assert "cmd+space" not in windows
    assert "cmd+space" in macos
    assert windows != macos


def test_the_screen_unit_follows_the_client_too() -> None:
    """A Windows client sends physical pixels whatever the brain runs on."""
    import sys

    from drishti.engine.context import build_context
    from drishti.engine.types import Frame

    if sys.platform == "win32":
        return
    picture = Frame(width=800, height=600, t=0.0, jpeg=b"", meta={"display": 1})
    text = build_context(
        task="look",
        frame=picture,
        turn=1,
        max_turns=3,
        held="none",
        confirmed=[],
        feedback=[],
        platform="windows",
    )
    assert "px" in text


def test_one_function_answers_which_platform_the_client_is() -> None:
    """The name to point at: `client_platform`. Nothing else may guess an OS."""
    from drishti.engine.context import client_platform

    class Config:
        platform = "windows"

    class Silent:
        pass

    assert client_platform(Config()) == "windows"
    assert client_platform(None) in ("macos", "windows", "linux")  # the brain's own, last resort
    assert client_platform(Silent()) == client_platform(None)


def test_a_refused_done_goes_back_to_the_model_as_feedback() -> None:
    """Refusing is right; refusing and ending leaves the person with a half-done task."""
    engine, _ = loop(
        [
            [decision('type "lorem ipsum"')],
            [decision('done "typed the draft"')],
            [decision('type "first draft"')],
            [decision('done "typed the draft"')],
        ]
    )
    run = engine.run('type "first draft"')
    assert run.finished
    assert any("Not done" in line for line in run.said)


def test_a_model_that_keeps_claiming_done_is_stopped_not_looped() -> None:
    engine, _ = loop(
        [
            [decision('type "lorem ipsum"')],
            [decision('done "typed it"')],
            [decision('done "typed it"')],
            [decision('done "typed it"')],
        ]
    )
    run = engine.run('type "first draft"')
    assert not run.finished
    assert run.stopped == "done with unverified text"
    assert run.unverified_dones == 2
    assert "first draft" in run.detail


def loop_where(script, *, fail: dict[str, tuple[str, bool, int]], **kwargs):  # type: ignore[no-untyped-def]
    """A loop whose executor fails chosen lines.

    `fail` maps a line to (detail, is_a_safety_refusal, after): the line works the
    first `after` times and fails from the next one, which is how a real screen
    behaves when a rename already happened.
    """
    turns = list(script)
    executed: list[str] = []
    seen: dict[str, int] = {}

    def decide(frame: Frame, task: str, said, turn: Any = None) -> list:  # type: ignore[no-untyped-def]
        return turns.pop(0) if turns else [decision('done "finished"')]

    def execute(item) -> Outcome:  # type: ignore[no-untyped-def]
        raw = item.raw or item.summary()
        executed.append(raw)
        seen[raw] = seen.get(raw, 0) + 1
        hit = fail.get(raw)
        if hit is None:
            return Outcome(True, verified=True)
        detail, safety, after = hit
        if seen[raw] <= after:
            return Outcome(True, verified=True)
        return Outcome(False, detail=detail, safety=safety)

    kwargs.setdefault("focus_role", lambda: "AXSearchField")
    engine = EngineLoop(
        capture=Frames([changed()] * 40),
        decide=decide,
        execute=execute,
        **kwargs,
    )
    return engine, executed


def test_a_repeat_of_a_step_that_worked_does_not_end_the_task() -> None:
    """The rename landed, the model said the same three lines again, the repeat refused."""
    lines = ["press F2", 'type "final.txt"', "press return"]
    engine, _ = loop_where(
        [list(map(decision, lines)), list(map(decision, lines)), [decision('done "renamed it"')]],
        fail={"press return": ("invalid fixture rename destination", False, 1)},
    )
    run = engine.run("rename the document to final.txt")
    assert run.stopped == "done", run.stopped
    assert run.repeats == 1
    assert any("already done earlier in this task" in line for line in run.said)


def test_a_safety_refusal_on_a_repeat_still_ends_the_task() -> None:
    """A gate refusal is never forgiven, however many times the model asks again."""
    lines = ["press shift+forwarddelete"]
    engine, _ = loop_where(
        [list(map(decision, lines)), list(map(decision, lines)), [decision('done "deleted"')]],
        fail={"press shift+forwarddelete": ("this deletes something that cannot be brought back", True, 1)},
    )
    run = engine.run("delete that file")
    assert run.stopped == "step failed", run.stopped
    assert run.repeats == 0


def test_a_failure_on_a_line_that_never_worked_is_still_a_failure() -> None:
    engine, _ = loop_where(
        [[decision("press return")], [decision('done "sent"')]],
        fail={"press return": ("the client refused the line", False, 0)},
    )
    run = engine.run("send the message")
    assert run.stopped == "step failed", run.stopped
    assert run.repeats == 0


def test_a_model_that_keeps_repeating_is_stopped_not_looped() -> None:
    """The third identical turn is skipped and the run says it is stuck.

    The screen did not change after the second turn's actions (one frame object is
    handed back every time), so a third copy of them cannot be progress.
    """
    lines = ["press F2", 'type "final.txt"', "press return"]
    engine, executed = loop_where(
        [list(map(decision, lines))] * 4,
        fail={"press return": ("invalid fixture rename destination", False, 1)},
    )
    run = engine.run("rename the document to final.txt")
    assert run.stopped == "stuck", run.stopped
    assert run.repeats == 2
    # Two turns of three lines ran; the third turn's first line was not sent.
    assert len(executed) == 6, executed
    assert "press F2" in run.detail, run.detail


def test_a_slow_screen_is_looked_at_again_instead_of_ending_the_turn_budget() -> None:
    """A screen that has not changed yet is ordinary, not the end of the task.

    A window opening, a page loading, an app redrawing a second later: on a real
    desktop the frame that shows the effect arrives after the action, not with it.
    The loop used to spend one of its six turns on every look at a still frame, so a
    slow screen could exhaust the budget in microseconds and the task died saying the
    screen never changed. It now looks again, bounded, before spending a turn.
    """
    import time

    from drishti.engine.decide import parse
    from drishti.engine.gate import Frame
    from drishti.engine.loop import EngineLoop, Outcome

    still = Frame(width=1000, height=800, meta={"changed_rect": []})
    moved = Frame(width=1000, height=800, meta={"changed_rect": [0, 0, 900, 700]})

    class Slow:
        def __init__(self) -> None:
            self.start = time.monotonic()
            self.calls = 0

        def newest(self):
            self.calls += 1
            if self.calls == 1:
                return moved  # the first look: worth deciding on
            if time.monotonic() - self.start < 0.3:
                return still  # nothing has moved yet
            return moved  # it moved, 300 ms later

    seen: list[Frame] = []

    def decide(frame, task, said, turn=None):
        seen.append(frame)
        if len(seen) == 1:
            line = parse("click 10 10")
            assert line is not None
            return [line]
        return []

    loop = EngineLoop(
        capture=Slow(),
        decide=decide,
        execute=lambda item: Outcome(True, verified=True),
        max_steps=2,
    )
    # What the adapter passes: the session's own response window.
    loop.still_wait = 1.0
    run = loop.run("open the slow window")

    assert len(seen) >= 2, (
        "the loop never looked again: one still frame ended the run with "
        f"stopped={run.stopped!r} after {len(seen)} decision(s)"
    )
    assert seen[-1] is moved, f"the second look was not the changed frame: {seen[-1]!r}"
    assert run.stopped != "no change in the turn budget", run.detail


# -- the repeat guard: a repeat is stuck only when the screen stopped moving -----


def guard_loop(script, *, frames, fail=None, **kwargs):  # type: ignore[no-untyped-def]
    """The guard's own loop: a chosen frame sequence, and every line counted.

    `frames` is handed over as given, so a single frame object means "no new frame
    ever arrived" and a list of fresh ones means "the screen kept producing frames".
    """
    turns = list(script)
    executed: list[str] = []
    seen: dict[str, int] = {}

    def decide(frame: Frame, task: str, said, turn: Any = None) -> list:  # type: ignore[no-untyped-def]
        return turns.pop(0) if turns else [decision('done "finished"')]

    def execute(item) -> Outcome:  # type: ignore[no-untyped-def]
        raw = item.raw or item.summary()
        executed.append(raw)
        seen[raw] = seen.get(raw, 0) + 1
        hit = (fail or {}).get(raw)
        if hit is None:
            return Outcome(True, verified=True)
        detail, safety, after = hit
        if seen[raw] <= after:
            return Outcome(True, verified=True)
        return Outcome(False, detail=detail, safety=safety)

    # The re-check window is real time, so the suite sets it small unless a test is about
    # the window itself: six seconds of sleeping per refused claim is not a test.
    kwargs.setdefault("verify_window_s", 0.05)
    kwargs.setdefault("focus_role", lambda: "AXSearchField")
    engine = EngineLoop(capture=Frames(frames), decide=decide, execute=execute, **kwargs)
    return engine, executed


def fresh(count: int) -> list[Frame]:
    """`count` separate frames, each reporting a change: the screen keeps moving."""
    return [changed() for _ in range(count)]


def test_the_first_repeat_runs_and_the_model_is_told_it_repeated() -> None:
    """A person repeating a click is ordinary, so the copy is sent - once."""
    engine, executed = guard_loop(
        [[decision("click 10 20")], [decision("click 10 20")], [decision('done "clicked"')]],
        frames=[changed()],
    )
    run = engine.run("press the button")
    assert run.stopped == "done", run.stopped
    assert executed == ["click 10 20", "click 10 20"]
    assert run.repeats == 1
    assert any("the same actions as last turn" in line for line in run.said), run.said


def test_the_same_click_that_changed_the_screen_is_progress_not_stuck() -> None:
    """A wizard's Next: the same line three times, and the screen moves each time."""
    engine, executed = guard_loop(
        [[decision("click 10 20")]] * 3 + [[decision('done "through the wizard"')]],
        frames=fresh(20),
    )
    run = engine.run("go through the wizard")
    assert run.stopped == "done", run.stopped
    assert executed.count("click 10 20") == 3, executed


def test_the_third_identical_turn_is_skipped_and_the_run_is_stuck() -> None:
    engine, executed = guard_loop([[decision("click 10 20")]] * 4, frames=[changed()])
    run = engine.run("press the button")
    assert run.stopped == "stuck", run.stopped
    assert executed == ["click 10 20", "click 10 20"], executed
    assert run.repeats == 2
    assert "click 10 20" in run.detail, run.detail


def test_a_done_in_the_third_identical_turn_does_not_report_it_finished() -> None:
    """The guard's decision is taken at the top of the turn, before the done is read.

    A model that repeats itself twice and then claims done has not done the work, and
    a passing verifier must not turn that into a finished task.
    """
    engine, executed = guard_loop(
        [
            [decision("click 10 20")],
            [decision("click 10 20")],
            [decision("click 10 20"), decision('done "clicked it"')],
        ],
        frames=[changed()],
        verify=lambda summary: 1.0,
        changed=lambda: True,
    )
    run = engine.run("press the button")
    assert run.stopped == "stuck", run.stopped
    assert run.done_summary == "", run.done_summary
    assert executed == ["click 10 20", "click 10 20"], executed


def test_a_press_after_a_click_somewhere_else_is_not_the_same_action() -> None:
    """The guard keys on the line and where it lands, not on the words alone."""
    engine, executed = guard_loop(
        [
            [decision("click 5 5"), decision("press return")],
            [decision("click 9 9"), decision("press return")],
            [decision('done "sent"')],
        ],
        frames=[changed()],
    )
    run = engine.run("send it")
    assert run.stopped == "done", run.stopped
    assert run.repeats == 0, run.repeats
    assert executed == ["click 5 5", "press return", "click 9 9", "press return"], executed


def test_a_typed_line_in_a_stuck_ending_does_not_print_what_was_typed() -> None:
    """A password typed twice must not be quoted back in the sentence the pill shows."""
    engine, _ = guard_loop(
        [[decision('type "hunter2"')]] * 3,
        frames=[changed()],
    )
    run = engine.run('type "hunter2" into the field')
    assert run.stopped == "stuck", run.stopped
    assert "hunter2" not in run.detail, run.detail
    assert "type" in run.detail, run.detail


# -- an acknowledgement is not an effect ---------------------------------------


def test_a_line_the_client_accepted_is_sent_and_not_verified() -> None:
    """The one fact this file exists for: ok from the client is not a result.

    The sink answering ok says the input was posted. Nothing has shown that anything
    on screen changed, so the step does not count, and the trace says "sent" rather
    than "ok" over a step nothing checked.
    """
    from drishti.engine.loop import Step

    step = Step(1, "click 10 20", True, False, sent=True)
    assert step.counts is False
    assert step.line().endswith("[sent]"), step.line()
    # A step something really checked keeps the word it had.
    assert Step(2, "click 10 20", True, True).line().endswith("[ok]")


def test_a_run_whose_lines_were_sent_is_not_called_a_plan() -> None:
    """Sent-but-unverified is not "planned": the client carried the lines out."""
    engine, executed = guard_loop(
        [[decision("click 10 20")], [decision('done "clicked"')]],
        frames=[changed()],
    )
    engine.execute = lambda item: Outcome(True, verified=False, sent=True)  # type: ignore[assignment]
    run = engine.run("press the button")
    assert [step.summary for step in run.steps] == ["click 10 20"], run.steps
    assert run.stopped != "planned", run.stopped
    assert run.steps and run.steps[0].sent and not run.steps[0].counts


def test_a_done_after_a_screen_that_did_not_move_is_refused_with_the_check_off() -> None:
    """The one branch that refuses a done on the gate's own measurement.

    The model was told, in words, that the screen had not changed since its last
    action, and then said done. Nothing else in this run can refuse it: there is no
    change check and no verifier. That branch asks whether a line went out, and a line
    the client accepted went out whether or not anything watched the screen - asking
    whether a step counted made it unreachable in the live lane the moment an
    acknowledgement stopped counting, and the done was accepted.
    """
    script = [[decision("click 10 20")], [decision('done "clicked"')], [decision('done "clicked"')]]

    def decide(frame: Frame, task: str, said: Any, turn: Any = None) -> list:  # type: ignore[no-untyped-def]
        return script.pop(0) if script else [decision('done "clicked"')]

    engine = EngineLoop(
        capture=Frames([changed(), *[quiet()] * 40]),
        decide=decide,
        execute=lambda item: Outcome(True, verified=False, sent=True),
        max_steps=10,
        max_still=2,
    )
    run = engine.run("press the button")
    assert run.told_nothing_changed, "the model was never told the screen had not changed"
    assert not run.finished, "a done after an unchanged screen was accepted"
    assert run.stopped == "done with an unchanged screen", run.stopped


# -- waiting for the app an open line started -------------------------------
def loop_with_frontmost(frontmost, *, still_wait=0.2, script=None):  # type: ignore[no-untyped-def]
    """A loop that can read the app in front, and records what it logged."""
    logged: list[str] = []
    seen: list[Frame] = []
    turns = list(script or [[decision("open notepad")], [decision('done "typed the list"')]])

    def decide(frame: Frame, task: str, said, turn: Any = None) -> list:  # type: ignore[no-untyped-def]
        seen.append(frame)
        return turns.pop(0) if turns else [decision('done "finished"')]

    def execute(item) -> Outcome:  # type: ignore[no-untyped-def]
        return Outcome(True, sent=True)

    engine = EngineLoop(
        capture=Frames([changed()] * 40),
        decide=decide,
        execute=execute,
        max_steps=6,
        still_wait=still_wait,
        frontmost=frontmost,
        log=logged.append,
    )
    return engine, logged, seen


def test_an_open_line_waits_for_the_app_it_started() -> None:
    """A window that has not appeared leaves the screen still, so the settle wait alone
    hands the next turn the screen from before the app came up."""
    front = iter(["", "", "Untitled - Notepad", "Untitled - Notepad"])
    engine, logged, seen = loop_with_frontmost(lambda: next(front, "Untitled - Notepad"))
    run = engine.run("open notepad and type the list")
    assert run.finished, run.stopped
    assert logged == [], "the app came up inside the window and the wait still complained"
    assert len(seen) >= 2, "the loop never asked a second turn"


def test_an_app_that_never_comes_up_is_logged_and_the_run_goes_on() -> None:
    engine, logged, seen = loop_with_frontmost(lambda: "Chrome")
    run = engine.run("open notepad and type the list")
    assert run.finished, run.stopped
    assert logged and "app wait expired" in logged[0] and "notepad" in logged[0]


def test_a_link_is_not_waited_for() -> None:
    """A link opens whatever is registered for it, so nothing names the app in front."""
    script = [[decision("open https://example.test")], [decision('done "opened it"')]]
    engine, logged, seen = loop_with_frontmost(lambda: "Chrome", script=script)
    run = engine.run("open the site")
    assert run.finished, run.stopped
    assert logged == []


def test_an_app_that_arrives_as_the_window_runs_out_is_not_a_complaint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The macOS runner's failure: the app was in front and the log still said expired.

    `_wait_for_app` breaks out of its loop when the app is the one in front but the
    window has run out, and the code after the loop is the expiry log - so a wait that
    succeeded exactly at the boundary was reported as a wait that failed. The clock is
    faked so the boundary is hit every time rather than one run in many: the first two
    readings are before the window, the third is after it.
    """
    readings = {"n": 0}

    def clock() -> float:
        readings["n"] += 1
        return 0.0 if readings["n"] <= 2 else 1.0

    monkeypatch.setattr("drishti.engine.loop.time.monotonic", clock)
    front = iter(["", "Untitled - Notepad", "Untitled - Notepad"])
    engine, logged, seen = loop_with_frontmost(lambda: next(front, "Untitled - Notepad"))
    run = engine.run("open notepad and type the list")
    assert run.finished, run.stopped
    assert not [line for line in logged if "app wait expired" in line], logged


# -- a press that changed nothing is not pressed again ----------------------


def test_the_same_press_twice_with_no_change_runs_once() -> None:
    """Measured on the benchmark window: six presses of Save in one 35 s attempt.

    The control did not change, the frame did not change, and nothing told the model the
    press had gone out, so it wrote the same line again. On a real form that is six
    submissions. The loop refuses the repeat and says why in the transcript.
    """
    engine, executed = loop([[decision("press #2"), decision("press #2"), decision('done "pressed Save"')]])
    run = engine.run("press Save")
    assert executed == ["press #2"], f"the same press ran {len(executed)} times"
    assert any("Not run again" in line for line in run.said), run.said
    assert any("already run in this task and nothing changed" in step.detail for step in run.steps), run.steps


def test_the_same_press_twice_with_a_change_in_between_runs_twice() -> None:
    """A person presses a stepper twice, and the screen changes in between."""
    engine, executed = loop(
        [[decision("press #2")], [decision("press #2")], [decision('done "pressed Save"')]],
        # Distinct frames, each with a changed rectangle: the screen moved between the
        # two presses, which is what a person pressing a stepper sees.
        frames=[changed(), changed(), changed(), changed(), changed()],
    )
    engine.run("press Save twice")
    assert executed == ["press #2", "press #2"], executed


def test_a_different_line_on_the_same_control_is_allowed() -> None:
    """ "press Save" then "click 640 360" is a different attempt, not a repeat."""
    engine, executed = loop([[decision("press #2")], [decision("click 640 360")], [decision('done "pressed Save"')]])
    engine.run("press Save")
    assert executed == ["press #2", "click 640 360"], executed


def test_a_press_by_name_is_the_same_press_even_if_its_box_moves() -> None:
    """The control's box is re-read for every press; a pixel of drift is not a new action.

    Measured: six identical `press #2` lines in one turn all ran, because the key carried
    the landing point and the re-read box came back a pixel different each time.
    """
    engine, executed = loop(
        [
            [decision("press #2"), decision("press #2"), decision("press #2")],
            [decision('done "pressed Save"')],
        ]
    )
    engine.run("press Save")
    assert executed == ["press #2"], executed


def press_loop(script, *, control_changes, frames=None, verify=True):  # type: ignore[no-untyped-def]
    """A loop whose presses read the control back: changed, or the same as before.

    `control_changes` is one answer per press, in order: True when the control's own state
    changed afterwards, False when it read back the same. The frames are redrawn on every
    turn, the way the client redraws its own pill, so a rule keyed on the frame would never
    fire here - which is the whole point of these tests.
    """
    turns = list(script)
    executed: list[str] = []
    answers = list(control_changes)

    def decide(frame: Frame, task: str, said, turn: Any = None) -> list:  # type: ignore[no-untyped-def]
        return turns.pop(0) if turns else [decision('done "finished"')]

    def execute(item) -> Outcome:  # type: ignore[no-untyped-def]
        executed.append(item.summary())
        changed = answers.pop(0) if answers else False
        if changed:
            return Outcome(True, verified=True, witness="the control changed afterwards")
        return Outcome(
            False,
            verified=False,
            sent=True,
            replan=True,
            detail="sent the press, and the control looks the same afterwards, so nothing here says the "
            "application received it",
        )

    engine = EngineLoop(
        capture=Frames(frames if frames is not None else [changed() for _ in range(40)]),
        decide=decide,
        execute=execute,
        max_steps=10,
        max_refusals=3,
    )
    return engine, executed


def test_a_press_in_a_later_turn_whose_control_did_not_change_is_refused() -> None:
    """The shape that beat the within-turn guard: press, say, press, say, press.

    Measured on the probe window at `ad57943a`: three presses of a control whose own pixels
    never changed, over six press turns, stopped only by the scripted model's budget. No two
    turns are identical, so the turn-level guard never fires, and the within-turn list is
    emptied every turn. The frame is redrawn on every turn here, as the client redraws its
    pill, so only the control's own state can be the evidence.
    """
    engine, executed = press_loop(
        [
            [decision("press #2")],
            [decision('say "pressed it"')],
            [decision("press #2")],
            [decision('say "pressed it again"')],
            [decision("press #2")],
            [decision('done "pressed"')],
        ],
        control_changes=[False, False, False],
    )
    run = engine.run("press Save")
    assert executed == ["press #2"], executed
    assert any("Not run again" in line for line in run.said), run.said


def test_a_press_in_a_later_turn_whose_control_changed_is_allowed() -> None:
    """A person presses a stepper, sees it move, and presses it again."""
    engine, executed = press_loop(
        [
            [decision("press #2")],
            [decision('say "it moved"')],
            [decision("press #2")],
            [decision('done "pressed twice"')],
        ],
        control_changes=[True, True],
    )
    engine.run("press Save twice")
    assert executed == ["press #2", "press #2"], executed


def test_a_different_line_on_a_control_that_did_not_change_is_allowed() -> None:
    """ "press Save" then "click 640 360" is a different attempt, not a repeat."""
    engine, executed = press_loop(
        [
            [decision("press #2")],
            [decision('say "nothing"')],
            [decision("click 640 360")],
            [decision('done "tried twice"')],
        ],
        control_changes=[False],
    )
    engine.run("press Save")
    assert executed == ["press #2", "click 640 360"], executed


def test_a_page_that_has_not_arrived_yet_is_waited_for_not_re_planned() -> None:
    """The searching frame's fault: a verifier that judges before the page has loaded.

    The planner in that frame is scripted, so "do the work again" is the same open line
    again - the line reached the sink twice. The script here is the same shape: a second
    turn that repeats the open, and a verifier that says 0.1 and then 0.9. With the wait
    the run finishes after one open; without it the open happens twice.
    """
    verdicts = iter([0.1, 0.9])
    engine, executed = guard_loop(
        [
            [decision('open "chrome https://example.com"')],
            [decision('done "opened the page in Chrome"')],
            [decision('open "chrome https://example.com"')],
            [decision('done "opened the page in Chrome"')],
        ],
        frames=[changed()] * 20,
        verify=lambda summary: next(verdicts, 0.9),
        changed=lambda: True,
    )
    run = engine.run("open chrome https://example.com")
    assert run.finished, (run.stopped, run.detail)
    assert executed == ['open "chrome https://example.com"'], executed


def test_a_page_that_loads_inside_the_window_is_a_done_and_the_line_went_once() -> None:
    """The searching frame's shape, with the page arriving during the window."""
    verdicts = iter([0.1, 0.1, 0.9])
    engine, executed = guard_loop(
        [
            [decision('open "chrome https://example.com"')],
            [decision('done "opened the page in Chrome"')],
            [decision('open "chrome https://example.com"')],
        ],
        frames=[changed()] * 20,
        verify=lambda summary: next(verdicts, 0.9),
        changed=lambda: True,
        verify_window_s=0.05,
    )
    run = engine.run("open chrome https://example.com")
    assert run.finished, (run.stopped, run.detail)
    opens = [line for line in executed if line.startswith("open")]
    assert len(opens) == 1, f"the open line was sent {len(opens)} times: {executed}"


def test_a_page_that_never_loads_ends_unverified_and_the_line_is_not_sent_again() -> None:
    """ "I pressed it but I cannot see the result yet" is accepted. Pressing it twice is not."""
    engine, executed = guard_loop(
        [
            [decision('open "chrome https://example.com"')],
            [decision('done "opened the page in Chrome"')],
            [decision('open "chrome https://example.com"')],
            [decision('done "opened the page in Chrome"')],
        ],
        frames=[changed()] * 20,
        verify=lambda summary: 0.1,
        changed=lambda: True,
        verify_window_s=0.05,
    )
    run = engine.run("open chrome https://example.com")
    assert not run.finished
    assert run.stopped == "done with an unverified screen", (run.stopped, run.detail)
    assert "does not show it yet" in run.detail, run.detail
    opens = [line for line in executed if line.startswith("open")]
    assert len(opens) == 1, f"the open line was sent {len(opens)} times: {executed}"


# -- what Return does -------------------------------------------------------


def test_a_guessed_return_is_not_pressed_where_nothing_can_be_named() -> None:
    """The field does not submit, so the press is not sent and the planner is told the route."""
    engine, executed = loop(
        [[decision("press return")], [decision("click 10 20"), decision('done "searched"')]],
        focus_role=None,
    )
    run = engine.run("find the invoice")
    assert executed == ["click 10 20"]
    assert run.finished
    assert "Return was not pressed" in run.steps[0].detail
    assert "Click the Search or Submit button" in run.said[0]


def test_a_guessed_return_is_pressed_where_the_field_owns_its_submit() -> None:
    engine, executed = loop([[decision("press return"), decision('done "searched"')]])
    run = engine.run("find the invoice")
    assert executed == ["press return"]
    assert run.finished


def test_the_users_own_words_are_honoured_and_the_trace_says_which_happened() -> None:
    logged: list[str] = []
    engine, executed = loop(
        [[decision("press return"), decision('done "searched"')]],
        focus_role=None,
        log=logged.append,
    )
    run = engine.run("press return to search")
    assert executed == ["press return"]
    assert run.finished
    assert any(line.startswith("return explicit") for line in logged)


def test_a_return_the_field_allowed_is_in_the_trace_as_allowed() -> None:
    logged: list[str] = []
    engine, _ = loop([[decision("press return"), decision('done "searched"')]], log=logged.append)
    engine.run("find the invoice")
    assert any(line.startswith("return allowed") for line in logged)
    assert not any(line.startswith("return explicit") for line in logged)


def test_a_refused_return_ends_as_nothing_sent_not_as_a_failed_step() -> None:
    """The fallback is a route, not a refusal that abandons the task."""
    engine, executed = loop([[decision("press return")], [decision('done "nothing to do"')]], focus_role=None)
    run = engine.run("find the invoice")
    assert executed == []
    assert run.stopped == "nothing sent"
    assert "Return was not pressed" in run.detail


def test_a_combo_box_is_not_a_submit_on_a_screen_that_also_shows_a_password_field() -> None:
    """The combo box counts only where the screen is not a form that signs in or pays."""
    engine, executed = loop(
        [[decision('type #1 "telugu melody songs"')], [decision("press return")], [decision('done "searched"')]],
        focus_role="AXComboBox",
        secure_field=lambda: True,
    )
    run = engine.run("search for telugu melody songs")
    assert "press return" not in executed
    assert any("a form that could sign in or pay" in step.detail for step in run.steps)


def test_the_same_combo_box_is_a_submit_where_there_is_no_credential_field() -> None:
    engine, executed = loop(
        [[decision("press return"), decision('done "searched"')]],
        focus_role="AXComboBox",
        secure_field=lambda: False,
    )
    engine.run("search for telugu melody songs")
    assert executed == ["press return"]
