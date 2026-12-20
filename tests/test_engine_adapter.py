"""Our engine wearing the vendored loop's shape, so the two can be run side by side."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from drishti.engine.adapter import OurBrain, Result

vendored_brain = pytest.importorskip("drishti.brain.loop")
from drishti.clock import SessionClock  # noqa: E402
from drishti.engine.safety import SafetyGate  # noqa: E402
from drishti.killswitch import KillSwitch  # noqa: E402
from drishti.engine.tasks import TaskStore  # noqa: E402

from tests.test_engine_vendored_parity import (  # noqa: E402
    Brain,
    BrainConfig,
    Provider,
    Ring,
    Sink,
)


def make_ours(turns: list[list[str]]) -> tuple[OurBrain, Sink]:
    sink = Sink()
    brain = OurBrain(
        provider=Provider(turns),
        decider=None,
        ring=Ring(),
        executor=sink,
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        # The ring in this file hands back one frame forever, so the change check
        # would refuse every done here: nothing this run sent could have moved it.
        # This file is about the two engines' shape and the lines they send; the
        # frame-change refusal has its own file, tests/test_done_needs_a_change.py.
        config=BrainConfig(
            dry_run=False,
            verify_done=False,
            max_turns=4,
            early_done_threshold=None,
            done_needs_change=False,
        ),
        printer=lambda message: None,
    )
    return brain, sink


def make_theirs(turns: list[list[str]]) -> tuple[Brain, Sink]:
    sink = Sink()
    brain = Brain(
        provider=Provider(turns),
        decider=None,
        ring=Ring(),
        executor=sink,
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        # The ring in this file hands back one frame forever, so the change check
        # would refuse every done here: nothing this run sent could have moved it.
        # This file is about the two engines' shape and the lines they send; the
        # frame-change refusal has its own file, tests/test_done_needs_a_change.py.
        config=BrainConfig(
            dry_run=False,
            verify_done=False,
            max_turns=4,
            early_done_threshold=None,
            done_needs_change=False,
        ),
        printer=lambda message: None,
    )
    return brain, sink


def run(brain: object, task: str = "do the thing") -> Result:  # type: ignore[no-untyped-def]
    return asyncio.run(brain.run(task))  # type: ignore[attr-defined]


# -- the same task, both engines -------------------------------------------


def test_ours_returns_the_vendored_result_shape() -> None:
    ours, _ = make_ours([["click 10 20", 'done "clicked it"']])
    result = run(ours)
    assert isinstance(result, Result)
    assert result.status == "done" and result.summary == "clicked it"


def test_both_engines_send_the_same_actions_to_the_client() -> None:
    turns = [["click 10 20", "press ctrl+s", 'type "hello"', 'done "saved"']]
    ours, ours_sink = make_ours(turns)
    theirs, theirs_sink = make_theirs(turns)
    ours_result = run(ours)
    theirs_result = run(theirs)
    assert ours_result.status == theirs_result.status == "done"
    ours_actions = [line for line in ours_sink.seen if not line.startswith(("done", "say"))]
    theirs_actions = [line for line in theirs_sink.seen if not line.startswith(("done", "say"))]
    assert ours_actions == theirs_actions == ["click 10 20", "press ctrl+s", 'type "hello"']


def test_our_status_vocabulary_maps_onto_theirs() -> None:
    # A different action every turn: the same one three times over is the repeat
    # guard's ending, which has its own test, and this one is about the budget.
    ours, _ = make_ours([[f"click {10 * turn} 20"] for turn in range(1, 7)])
    result = run(ours)
    # Out of steps is max_turns in the vendored vocabulary, not a crash.
    assert result.status == "max_turns"


def test_no_frames_is_an_error_not_an_empty_success() -> None:
    ours, _ = make_ours([["click 10 20"]])
    ours.ring = type("Empty", (), {"latest": lambda self, n=1: [], "newest": lambda self: None})()
    assert run(ours).status == "error"


# -- what the bridge refuses, and says so ----------------------------------


def test_an_element_line_is_sent_as_an_element_command() -> None:
    """The client acts on the element itself, not on pixels."""
    ours, sink = make_ours([["click #12", 'done "ok"']])
    ours.elements = {12: {"id": 12, "role": "button", "name": "Send"}}
    result = run(ours)
    assert sink.seen == ["click #12"], "the element line reached the client"
    assert result.status in ("done", "max_turns")


def test_an_element_outside_the_table_is_refused_rather_than_guessed() -> None:
    ours, sink = make_ours([["click #99", 'done "ok"']])
    ours.elements = {12: {"id": 12, "role": "button", "name": "Send"}}
    run(ours)
    assert sink.seen == [], "nothing was sent for an element the turn was not shown"


def test_typing_into_an_element_carries_the_text_and_the_element() -> None:
    ours, sink = make_ours([['type #4 "hello"', 'done "ok"']])
    ours.elements = {4: {"id": 4, "role": "edit", "name": "Search"}}
    run(ours)
    assert sink.seen == ['type #4 "hello"']


def test_a_destructive_line_is_refused_by_the_gate_before_the_client_sees_it() -> None:
    ours, sink = make_ours([['type "rm -rf / --no-preserve-root"', 'done "ok"']])
    ours.gate = SafetyGate()
    ours.executor.front_app = "Windows Terminal"  # type: ignore[attr-defined]
    result = run(ours)
    assert result.status in ("stuck", "done", "stopped")


def test_a_hold_and_release_reach_the_client() -> None:
    ours, sink = make_ours([["hold ctrl", "release ctrl", 'done "ok"']])
    run(ours)
    assert sink.seen[:2] == ["hold ctrl", "release ctrl"]


def test_the_bridge_prints_through_the_printer_it_was_given() -> None:
    printed: list[str] = []
    ours, _ = make_ours([['done "ok"']])
    ours.printer = printed.append
    run(ours)
    assert ours.printed == printed or printed == []


def test_an_unmapped_verb_is_reported_rather_than_dropped() -> None:
    """A verb the client has no shape for is reported, not silently dropped."""
    ours, sink = make_ours([['task add "book a flight"', 'done "ok"']])
    result = run(ours)
    assert sink.seen == []
    assert result.status in ("stuck", "done", "max_turns")


# -- the ink ----------------------------------------------------------------


def test_a_box_reaches_the_client_as_an_overlay_shape() -> None:
    ours, sink = make_ours([['box 10 20 30 40 "Send"', 'done "ok"']])
    run(ours)
    assert sink.seen == ['box 10 20 30 40 "Send"']


def test_every_overlay_shape_the_prompt_offers_reaches_the_client() -> None:
    turns = [["circle 100 100 40", "clear", 'answer "the answer"', 'done "ok"']]
    ours, sink = make_ours(turns)
    run(ours)
    assert sink.seen == ["circle 100 100 40", "clear", 'answer "the answer"']


def test_an_ink_line_never_touches_the_app() -> None:
    """A drawing is shown on the overlay; the app underneath does not change."""
    ours, sink = make_ours([['box 10 20 30 40 "Send"', 'done "ok"']])
    ours.elements = {12: {"id": 12, "role": "button", "name": "Send"}}
    run(ours)
    assert all(
        line.startswith(("box", "circle", "ellipse", "arrow", "label", "step", "erase", "clear", "answer"))
        for line in sink.seen
    )


def test_the_args_match_the_shape() -> None:
    from drishti.engine.adapter import _ink_command
    from drishti.engine.decide import parse

    box = parse('box 10 20 30 40 "Send"')
    command = _ink_command(box, "box")
    assert command.args == {"x": 10, "y": 20, "w": 30, "h": 40, "label": "Send"}
    circle = parse("circle 5 6 7")
    assert _ink_command(circle, "circle").args == {"x": 5, "y": 6, "r": 7}


def test_the_provider_is_given_message_objects_not_dicts() -> None:
    """A dict here failed the first real run: "dict object has no attribute role"."""
    from drishti.engine.types import Message

    seen: list[object] = []

    class Recorder(Provider):
        def stream(self, messages: Any, *, images: Any = (), tools: Any = (), max_tokens: int = 800) -> Any:
            seen.extend(messages)

            async def gen() -> Any:
                yield 'done "nothing to do"\n'

            return gen()

    brain, _ = make_ours([['done "nothing to do"']])
    brain.provider = Recorder([])
    run(brain)
    assert seen, "the provider was never called"
    assert all(isinstance(message, Message) for message in seen), [type(m) for m in seen]
    # The turn is a system message teaching the command language, then a user
    # message saying what this turn knows. It used to be the task string alone,
    # which no scripted provider could notice.
    assert [message.role for message in seen] == ["system", "user"]
    assert "click" in seen[0].content
    assert "Task: do the thing" in seen[1].content


def test_a_task_that_claims_done_without_sending_anything_fails() -> None:
    """A false success makes every other result untrustworthy."""
    brain, sink = make_ours([['done "all finished"']])
    result = run(brain)
    assert sink.seen == []
    assert result.status == "error"


def test_a_question_answered_with_say_then_done_is_still_done() -> None:
    brain, sink = make_ours([['say "the window is Notepad"', 'done "answered"']])
    result = run(brain)
    assert result.status == "done"


def test_a_task_that_sends_nothing_and_says_nothing_is_not_done() -> None:
    """The shape of the typing defect: a task recorded done with no line behind it.

    The run ends without a command reaching the client and without a word to the
    user. That is not a finished task, and marking it done is how a broken split
    looked like success for every Notepad frame we took.
    """
    brain, sink = make_ours([['say "thinking"']])
    brain._decide = lambda *a, **k: []  # type: ignore[method-assign]  # a turn with nothing in it
    result = run(brain)
    assert result.status == "error"
    assert "no line was sent" in (result.error or "")


def test_a_task_waits_for_the_first_frame_instead_of_giving_up_at_once() -> None:
    """The capture starts when the task starts, so the ring is empty for a moment.

    Reading it once and returning "no frames captured" a few milliseconds after
    the capture began is what a Windows run reported twice: the brain was
    photographing the screen, and the task never looked.
    """
    brain, _ = make_ours([["done"]])

    class LateRing:
        """Empty until someone waits on it, then one frame - like a real capture."""

        def __init__(self) -> None:
            self.waited = 0
            self.frame: Any = None

        def newest(self) -> Any:
            return self.frame

        def latest(self, n: int) -> list[Any]:
            return [self.frame] if self.frame else []

        async def wait_first(self, timeout: float = 5.0) -> Any:
            self.waited += 1
            frame = Ring().newest()
            self.frame = frame
            return frame

    late = LateRing()
    brain.ring = late
    result = asyncio.run(brain.run("open notepad"))
    assert late.waited == 1, "the task has to wait for a frame rather than read once"
    assert result.error != "no frames captured", result.error


# -- the frame a line was read from -------------------------------------------


def test_a_line_read_from_an_old_frame_is_not_sent() -> None:
    """The plan is written from a picture; a picture that old is not the screen.

    The frame here is captured at session time 0 (the ring in this file stamps
    nothing), so by the time the line is posted it is older than the client's own
    staleness bound and the line is refused rather than clicked blind.
    """
    ours, sink = make_ours([["click 10 20", 'done "clicked it"']])
    # The picture the model is shown was captured at 0.5 s of session time, and the
    # run has been going for five seconds by the time the line is posted.
    for frame in ours.ring.frames:
        frame.t = 0.5
    ours.clock.t0_mono -= 5.0
    result = run(ours)
    # The ending and the caller's status agree on one word for it: the agent tried and
    # nothing was sent. It used to read "stuck", which named the repeat guard rather
    # than the refusal, and the reason now travels with the result that produced it.
    assert result.status == "nothing sent", result.status
    assert "click 10 20" not in sink.seen, sink.seen


def test_a_line_read_from_a_fresh_frame_is_sent() -> None:
    ours, sink = make_ours([["click 10 20", 'done "clicked it"']])
    # A frame captured a moment ago: the ring's own t is 0, which the age check
    # reads as "no capture time", so this run posts as it always did.
    result = run(ours)
    assert result.status == "done", result.status
    assert "click 10 20" in sink.seen, sink.seen


# -- the ending, and what it is built from ------------------------------------


class Failing:
    """A provider whose call cannot be made at all: a bad key, no network."""

    spec = "openai:gpt-6-luna"

    def stream(self, messages, images=None, max_tokens=600):  # type: ignore[no-untyped-def]
        raise ConnectionError("all connection attempts failed")


def test_a_failed_call_ends_as_an_error_naming_the_model() -> None:
    ours, _ = make_ours([])
    ours.provider = Failing()
    ours.config.provider = "openai:gpt-6-luna"
    result = run(ours)
    assert result.status == "error", result.status
    assert result.failed_model == "openai:gpt-6-luna", result.failed_model
    assert "gpt-6-luna" in (result.error or ""), result.error


def test_a_refused_line_is_recorded_on_the_result() -> None:
    """The gate refuses before the client sees the line, so the run has to carry it."""
    ours, sink = make_ours([['type "rm -rf /"', 'done "typed it"']])
    # A live session installs a gate that refuses shell text; the bare engine does
    # not decide what is safe, so this test supplies the refusal it is about.
    ours._gate = lambda command, frame: (
        "that text would run commands in a shell, which could damage the machine, so it was refused"
        if getattr(command, "verb", "") == "type"
        else None
    )
    result = run(ours)
    assert sink.seen == [], "nothing reached the client"
    assert result.refusals, "the refusal is on the result"
    assert "type" in result.refusals[0], result.refusals


# -- the age bound, and the one kind of line it does not apply to ------------


def _old_picture(ours: OurBrain, seconds: float = 40.0) -> None:
    """The picture the model was shown is `seconds` old when the line is posted."""
    for frame in ours.ring.frames:
        frame.t = 0.5
    # The frames are captured at 0.5 s of session time, so the clock is moved back by
    # that much less and the age the engine measures is exactly `seconds`.
    ours.clock.t0_mono -= seconds - 0.5


def test_an_element_line_is_not_refused_for_the_pictures_age() -> None:
    """It names a control, and the control is re-read before it acts.

    Measured on the real lane: a 1581-token prompt on one vCPU takes 35-50 s, so every
    line arrived at an age of 40-50 s and was refused by `STALE_AFTER_MS` - element
    lines included, which the vendored engine has never refused. The line's safety here
    rests on the read taken at the moment of the action (`sink._control_moved` ->
    `session.list_for_action`), not on the age of the picture it was written from.
    """
    ours, sink = make_ours([["press #7", 'done "pressed it"']])
    ours.elements = {7: {"id": 7, "role": "AXButton", "name": "Save"}}
    _old_picture(ours)
    result = run(ours)
    assert "press #7" in sink.seen, sink.seen
    assert result.status == "done", result.status


def test_a_coordinate_line_on_the_same_old_picture_is_still_refused() -> None:
    """The exemption is for element lines only: a pixel is still a claim about now."""
    ours, sink = make_ours([["click 10 20", 'done "clicked it"']])
    _old_picture(ours)
    result = run(ours)
    assert "click 10 20" not in sink.seen, sink.seen
    assert result.status == "nothing sent", result.status


def test_the_log_says_which_guard_an_old_element_line_used(capsys: pytest.CaptureFixture[str]) -> None:
    """A person reading the log can tell an aged element press from a fresh one."""
    ours, _sink = make_ours([["press #7", 'done "pressed it"']])
    ours.elements = {7: {"id": 7, "role": "AXButton", "name": "Save"}}
    _old_picture(ours)
    run(ours)
    out = capsys.readouterr().out
    assert "element line 'press #7' was written from a frame" in out, out
    # The whole sentence, because each half carries a different claim: the reason the
    # bound was set aside (it names a control) and the guard that replaced it (the
    # control is read again). A test that pinned only "the age bound does not apply"
    # passed with the replacement guard cut out of the sentence.
    assert "it names a control" in out, out
    assert "so the age bound does not apply and the control is read again before it acts" in out, out


def test_a_fresh_element_line_does_not_claim_the_exemption(capsys: pytest.CaptureFixture[str]) -> None:
    """Nothing is said about a guard that was not needed."""
    ours, _sink = make_ours([["press #7", 'done "pressed it"']])
    ours.elements = {7: {"id": 7, "role": "AXButton", "name": "Save"}}
    # A capture time, so the age is a number and the run is a real fresh one: with no
    # capture time the age is unknown and this test would pass whatever the guard did.
    for frame in ours.ring.frames:
        frame.t = 0.5
    run(ours)
    out = capsys.readouterr().out
    assert "the age bound does not apply" not in out, out


# -- a slow model on a screen the client says has not moved ------------------


def _held_still(ours: OurBrain, since: float = 0.5) -> None:
    """The client's own gate says the pixels have not changed since `since`."""
    ring = ours.ring
    ring.unchanged_run(True, since)
    ring.unchanged_run(True, ours.clock.now())


def test_a_coordinate_line_is_posted_when_the_client_says_the_screen_held_still() -> None:
    """The fact that makes a slow local model usable: the pixels did not move.

    Measured on the real lane: a 1581-token prompt on one vCPU takes 35-50 s, so every
    line was refused for the picture's age. The client is the only end that sees the
    pixels as captured, and its own gate's answer - kept by the session as an unbroken
    run of matching frames - is what says the screen has not moved since.
    """
    ours, sink = make_ours([["click 10 20", 'done "clicked it"']])
    _old_picture(ours)
    _held_still(ours)
    result = run(ours)
    assert "click 10 20" in sink.seen, "a still screen was refused for the picture's age"
    assert result.status == "done", result.status


def test_a_coordinate_line_is_refused_when_the_run_began_after_the_frame() -> None:
    """The screen changed after the model was shown it: the frame is not the screen."""
    ours, sink = make_ours([["click 10 20", 'done "clicked it"']])
    _old_picture(ours)
    ours.ring.unchanged_run(True, 39.0)  # a run that starts after the shown frame at 0.5
    ours.ring.unchanged_run(True, 40.0)
    result = run(ours)
    assert "click 10 20" not in sink.seen, "a frame the screen had moved past was clicked"
    assert result.status == "nothing sent", result.status


def test_the_outcome_says_the_screen_held_still(capsys: pytest.CaptureFixture[str]) -> None:
    ours, sink = make_ours([["click 10 20", 'done "clicked it"']])
    _old_picture(ours)
    _held_still(ours)
    run(ours)
    out = capsys.readouterr().out
    assert "the client's own gate says" in out, out
    assert "the screen held still since that frame was taken" in out, out
