"""What the change check says happened, and that it does not diagnose the screen.

A done is refused for one of several different reasons, and they used to share one
sentence: "done with an unreadable screen", with a detail saying nothing could tell
whether the screen changed. What actually happened is narrower and measurable - no
frame captured after the task's own frame arrived within the wait, or a frame arrived
and could not be read, or a frame arrived and the screen had not changed. The pill
shows this sentence to a person, so it says what was measured and over what window
instead of claiming the screen could not be read.
"""

from __future__ import annotations

from typing import Any

from drishti.engine.adapter import _our_frame, done_window_s
from drishti.engine.decide import parse
from drishti.engine.gate import ChangeCheck, Frame
from drishti.engine.loop import EngineLoop, Outcome

from tests.test_change_baseline import Raw, Ring, brain_with


def test_no_newer_frame_says_no_newer_frame_not_an_unreadable_screen() -> None:
    """The client sent nothing after the task started. That is not a broken screen."""
    ring = Ring([Raw(seq=1, changed=[])])
    brain = brain_with(ring)
    start = _our_frame(ring.newest())
    assert start is not None
    check = brain._changed_since(start)()
    assert check.verdict is None
    assert check.state == "no-newer-frame", check.state
    # The sentence names the window it waited, and the window is the configured one
    # raised to the done gate's floor - the floor itself is proved in
    # tests/test_done_on_control_witness.py. This assertion used to be the literal
    # "0.3s" from the fixture's config, which went stale the hour `6c26849f` raised the
    # floor to two capture intervals and left these two tests red on every job.
    window = f"{done_window_s(brain.config.app_response_timeout_s):.1f}s"
    assert window in check.detail, check.detail
    assert "unreadable" not in check.detail.lower(), check.detail
    # The pill's line: the user's words, not our diagnostic one.
    assert check.human == "I did not see the screen change, so I cannot say it worked", check.human


def test_a_frame_the_ring_cannot_build_is_the_ring_failing_and_says_so() -> None:
    """A frame with no usable size is the ring handing back something unusable.

    That is one fact with one sentence: the check could not read the ring. It used to
    have its own story - "a frame arrived and could not be read" - for a case no client
    can produce, because the session decodes the picture and stamps its real size before
    the frame reaches the ring. A fake ring can still build one, so what it says now is
    what the ring failing says, and it still ends unverified rather than a pass.
    """
    broken = Raw(seq=2, changed=[0, 0, 900, 700], t=11.0)
    broken.width = 0  # _our_frame refuses it: no usable picture
    ring = Ring([Raw(seq=1, changed=[], t=10.0), broken])
    brain = brain_with(ring)
    start = _our_frame(ring.newest())
    assert start is not None
    check = brain._changed_since(start)()
    assert check.verdict is None
    assert check.state == "unreadable", check.state
    assert "could not read the ring" in check.detail, check.detail
    assert check.human == "I could not read the screen, so I cannot say it worked", check.human


def test_frames_captured_before_the_task_are_named_as_such() -> None:
    """Stale frames arrived and nothing newer did: say that, not "no frames"."""
    ring = Ring([Raw(seq=1, changed=[], t=10.0), Raw(seq=2, changed=[0, 0, 900, 700], t=9.0)])
    brain = brain_with(ring)
    start = _our_frame(ring.newest())
    assert start is not None
    check = brain._changed_since(start)()
    assert check.verdict is None
    assert check.state == "no-newer-frame", check.state
    assert "before this task" in check.detail, check.detail
    assert check.human == "I did not see the screen change, so I cannot say it worked", check.human


def test_an_unchanged_screen_names_the_window_it_waited() -> None:
    ring = Ring([Raw(seq=1, changed=[], t=10.0), Raw(seq=2, changed=[], t=11.0)])
    brain = brain_with(ring)
    start = _our_frame(ring.newest())
    assert start is not None
    check = brain._changed_since(start)()
    assert check.verdict is False
    assert check.state == "unchanged", check.state
    window = f"{done_window_s(brain.config.app_response_timeout_s):.1f}s"
    assert window in check.detail, check.detail
    assert check.human == "the screen did not change, so I cannot say it worked", check.human


def loop_with(changed: Any) -> tuple[EngineLoop, list[str]]:
    script = [[parse("click 10 20")], [parse('done "opened it"')]]
    executed: list[str] = []

    def decide(frame: Any, task: str, said: Any, turn: Any = None) -> list[Any]:
        return script.pop(0) if script else [parse('done "opened it"')]

    def execute(item: Any) -> Outcome:
        executed.append(item.summary())
        return Outcome(True, verified=True)

    from tests.test_done_needs_a_change import Frames, frame

    return (
        EngineLoop(
            capture=Frames([frame()] * 40),
            decide=decide,
            execute=execute,
            max_steps=10,
            changed=changed,
        ),
        executed,
    )


def test_the_stop_reason_separates_no_newer_frame_from_an_unreadable_one() -> None:
    """Two states, two sentences, and the pill is shown the measured one."""
    no_frame = ChangeCheck(None, "no-newer-frame", "no frame arrived within 1.5s, so nothing could be checked")
    unreadable = ChangeCheck(None, "unreadable", "a frame arrived and could not be read, within 1.5s")

    engine, _ = loop_with(lambda: no_frame)
    run = engine.run("open it")
    assert not run.finished
    assert run.stopped == "done with no newer frame", run.stopped
    assert run.detail == no_frame.detail, run.detail

    engine, _ = loop_with(lambda: unreadable)
    run = engine.run("open it")
    assert not run.finished
    assert run.stopped == "done with an unreadable screen", run.stopped
    assert run.detail == unreadable.detail, run.detail


def test_an_unchanged_screen_keeps_its_own_sentence() -> None:
    unchanged = ChangeCheck(False, "unchanged", "a frame arrived within 1.5s and the screen did not change")
    engine, _ = loop_with(lambda: unchanged)
    run = engine.run("open it")
    assert not run.finished
    assert run.stopped == "done with an unchanged screen", run.stopped
    assert "did not change" in run.detail, run.detail


def test_a_plain_none_from_an_older_caller_still_reads_as_unreadable() -> None:
    """The bare-answer contract is unchanged: None means nothing could tell."""
    engine, _ = loop_with(lambda: None)
    run = engine.run("open it")
    assert not run.finished
    assert run.stopped == "done with an unreadable screen", run.stopped


def test_a_screen_that_never_changes_ends_unverified_not_max_turns() -> None:
    """A still client must not turn into a turn budget with no reason.

    Every turn after the first is skipped because nothing moved, so the model is never
    asked again and the loop runs out of turns. That ending said "max_turns" and
    nothing else, which tells a person nothing about what happened: the screen did not
    change, and that is what it should say.
    """
    from drishti.engine.loop import EngineLoop, Outcome
    from drishti.engine.decide import parse

    still = Frame(width=1000, height=800, meta={"windows": 3, "changed_rect": []})

    class One:
        def newest(self) -> Any:
            return still

    script = [[parse("click 10 20")], [parse('done "opened it"')]]

    def decide(frame: Any, task: str, said: Any, turn: Any = None) -> list[Any]:
        return script.pop(0) if script else [parse('done "opened it"')]

    engine = EngineLoop(
        capture=One(),
        decide=decide,
        execute=lambda item: Outcome(True, verified=True),
        max_steps=6,
        changed=None,
    )
    run = engine.run("open it")
    assert not run.finished
    assert run.stopped != "budget", "a screen that never changed ended as a bare turn budget"
    assert "did not change" in run.detail, run.detail
