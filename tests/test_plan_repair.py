"""A plan that lost a step gets another look at the screen, not the end of the task.

Every line after a failed one was written on it having worked, so the loop cannot
carry on with the rest of that plan. Before this existed the run simply ended: the
person was left with a half-done job and a reason they could not act on, and the only
way forward was to say the whole thing again.

What these tests hold: that a failure the screen produced buys one more turn with the
reason in words; that the rest of that plan is dropped rather than run; that a refusal
from our own rules, a wire failure and an unnamed failure keep the ending they had;
and that the budget is a budget, because a model that fails its way through a task
must end the way it always did.
"""

from __future__ import annotations

from typing import Any

from drishti.engine.decide import parse
from drishti.engine.gate import Frame
from drishti.engine.loop import EngineLoop, Outcome
from drishti.engine.repair import Repairs, code_of, reason_of

DISABLED = "element_disabled: that element is disabled right now. Look at the screenshot for what must happen first."
REFUSED = "guide_mode: Guide mode shows and does not act, so the line was not sent"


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


def moved() -> Frame:
    """A screen that reacted: a big changed region is a decision worth making."""
    return Frame(width=1000, height=800, meta={"windows": 3, "changed_rect": [0, 0, 900, 700]})


def run(
    script: list[list[Any]],
    frames: list[Frame],
    *,
    fail: dict[str, str] | None = None,
    safety: frozenset[str] = frozenset(),
    max_steps: int = 8,
    max_repairs: int = 2,
) -> tuple[Any, list[str], list[list[str]]]:
    """A run whose executor fails the named lines, and which records what was said."""
    turns = list(script)
    executed: list[str] = []
    seen: list[list[str]] = []
    broken = dict(fail or {})

    def decide(frame: Frame, task: str, said: Any, turn: Any = None) -> list[Any]:
        seen.append(list(said))
        return turns.pop(0) if turns else [parse('done "finished"')]

    def execute(item: Any) -> Outcome:
        line = item.summary()
        executed.append(line)
        if line in broken:
            return Outcome(False, detail=broken[line], safety=line in safety)
        return Outcome(True, verified=True)

    engine = EngineLoop(
        capture=Frames(frames),
        decide=decide,
        execute=execute,
        max_steps=max_steps,
        max_repairs=max_repairs,
    )
    return engine.run("send the form"), executed, seen


def told(seen: list[list[str]], word: str) -> str:
    """The sentence the model was given that says `word`."""
    return next(line for turn in seen for line in turn if word in line)


def test_a_failed_step_gets_another_look_instead_of_the_end_of_the_task() -> None:
    """The run used to end on the first failed line with the plan half done."""
    result, executed, seen = run(
        [[parse("click 10 20")], [parse("click 500 400")], [parse('done "saved it"')]],
        [moved()] * 4,
        fail={"click 10 20": DISABLED},
    )
    assert result.finished, result.stopped
    assert result.repairs == 1
    assert executed == ["click 10 20", "click 500 400"], executed
    sentence = told(seen, "did not work")
    assert "click 10 20" in sentence
    assert "that element is disabled right now" in sentence
    assert "another route" in sentence
    assert "Do not repeat click 10 20" in sentence


def test_the_rest_of_that_plan_is_dropped_not_run() -> None:
    """The second line was written on the first having worked, so it must not go out."""
    result, executed, _ = run(
        [
            [parse("click 10 20"), parse("click 900 700")],
            [parse("click 500 400")],
            [parse('done "saved it"')],
        ],
        [moved()] * 5,
        fail={"click 10 20": DISABLED},
    )
    assert result.repairs == 1
    assert executed == ["click 10 20", "click 500 400"], executed
    assert result.finished, result.stopped


def test_a_refusal_from_our_own_rules_ends_the_run_as_before() -> None:
    result, executed, _ = run(
        [[parse("click 10 20")], [parse('done "saved it"')]],
        [moved()] * 4,
        fail={"click 10 20": REFUSED},
        safety=frozenset({"click 10 20"}),
    )
    assert result.stopped == "step failed", result.stopped
    assert result.repairs == 0
    assert executed == ["click 10 20"]


def test_a_wire_failure_is_not_repaired() -> None:
    """No acknowledgement is not a route problem, and the line may already have landed."""
    result, _, _ = run(
        [[parse("click 10 20")], [parse('done "saved it"')]],
        [moved()] * 4,
        fail={"click 10 20": "no_ack: the client never said it ran it"},
    )
    assert result.stopped == "step failed", result.stopped
    assert result.repairs == 0


def test_an_unnamed_failure_keeps_the_ending_it_had() -> None:
    result, _, _ = run(
        [[parse("click 10 20")], [parse('done "saved it"')]],
        [moved()] * 4,
        fail={"click 10 20": "something_nobody_classified: no idea"},
    )
    assert result.stopped == "step failed", result.stopped
    assert result.repairs == 0


def test_the_budget_is_a_budget() -> None:
    """Two different failures with a budget of one: the second ends the run."""
    result, executed, _ = run(
        [
            [parse("click 10 20")],
            [parse("click 500 400")],
            [parse("click 700 600")],
            [parse('done "saved it"')],
        ],
        [moved()] * 6,
        fail={"click 10 20": DISABLED, "click 500 400": "control_changed (moved): #7 button 'Send' moved"},
        max_repairs=1,
    )
    assert result.repairs == 1
    assert result.stopped == "step failed", result.stopped
    assert executed == ["click 10 20", "click 500 400"], executed


def test_the_same_line_failing_the_same_way_is_not_repaired_twice() -> None:
    """The route did not change, so a second telling is the same dead control again."""
    result, executed, seen = run(
        [[parse("click 500 400")], [parse("click 10 20")], [parse("click 10 20")], [parse('done "saved it"')]],
        [moved()] * 6,
        fail={"click 10 20": DISABLED},
    )
    assert result.repairs == 1
    assert executed == ["click 500 400", "click 10 20", "click 10 20"], executed
    # The second failure of the same line in the same way got the repeat sentence the
    # loop already had, not a second repair.
    assert any("did not work this time" in line for turn in seen for line in turn)


def test_a_still_screen_after_a_refused_line_is_not_blamed_on_the_screen() -> None:
    """The line never went out, so the screen cannot have failed to react to it."""
    still = Frame(width=1000, height=800, meta={"windows": 3, "changed_rect": []})
    result, _, seen = run(
        [[parse("click 10 20")], [parse("click 500 400")], [parse('done "saved it"')]],
        [moved(), still, still, still],
        fail={"click 10 20": DISABLED},
    )
    assert told(seen, "did not work")
    # The sentence about a still screen names the line that went out, and never the
    # line the screen refused.
    assert not any("Nothing visibly changed after click 10 20" in line for turn in seen for line in turn)
    assert any("Nothing visibly changed after click 500 400" in line for turn in seen for line in turn)


def test_the_sentence_withholds_what_was_typed() -> None:
    """This sentence is kept in the trace and shown in the pill, so a password typed
    into a field that then failed must not come back in it."""
    result, _, seen = run(
        [[parse('type "hunter2"')], [parse('done "typed it"')]],
        [moved()] * 4,
        fail={'type "hunter2"': "off_target_element: that element is not in the app you are working in."},
    )
    sentence = told(seen, "did not work")
    assert "hunter2" not in sentence
    assert "[text withheld]" in sentence
    assert result.repairs == 1


def test_the_trace_says_how_many_repairs_a_run_took() -> None:
    result, _, _ = run(
        [[parse("click 10 20")], [parse('done "saved it"')]],
        [moved()] * 4,
        fail={"click 10 20": DISABLED},
    )
    assert "after 1 repair" in result.render()


def test_the_code_and_the_reason_are_read_from_a_failure() -> None:
    assert code_of(DISABLED) == "element_disabled"
    assert code_of("control_changed (moved): #7 button 'Send' moved on screen") == "control_changed"
    assert code_of("stale_target") == "stale_target"
    assert code_of("") == ""
    assert reason_of(DISABLED).startswith("that element is disabled")
    assert reason_of("no code here") == "no code here"


def test_the_book_refuses_a_repair_it_has_no_budget_for() -> None:
    book = Repairs(budget=0)
    assert book.consider("click 10 20", DISABLED) is None
    assert book.taken == 0
