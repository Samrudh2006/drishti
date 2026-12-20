"""One physical press has one key, and two different controls have two.

The failure this is written against was measured, not imagined. In the packaged exe
against a real Notepad on 20 December 2026, step 12 printed `the click landed 3 times
for 3 click lines`, and its own log said why:

    line handed to the sink: verb=click line='click 640 360'
    ok=True ... sent click
    That line was already done earlier in this task ... (sent el_press #1 ...)

`click 640 360` went out, the adapter resolved it to the button the table numbers and
pressed `el_press #1`, and the answer said it landed - so the model, told it landed,
wrote `el_press #1` next. The guard held `click 640 360 @640,360` and was shown
`el_press #1`: one control, two keys, and both presses went out.

Three things have to hold, and each has a test here:

1. a coordinate click and the named press it becomes are ONE key, so the second line is
   refused rather than pressed again;
2. two different controls are TWO keys, so a press on the second one goes out - the rule
   is not "press once per task", which would be worse than the bug;
3. a line that acts on no named control keeps the landing point, exactly, with no
   tolerance around it.
"""

from __future__ import annotations

from drishti.engine import loop as loop_module
from drishti.engine.adapter import OurBrain
from drishti.engine.decide import Decision
from drishti.engine.gate import Frame
from drishti.engine.loop import Outcome, repeat_key

BUTTON = {"title": "Press me", "role": "button", "bounds": [200, 200, 100, 30]}


def a_click() -> Decision:
    return Decision(verb="click", x=288, y=213, raw="click 288 213")


# -- the key itself --------------------------------------------------------------


def test_a_coordinate_click_and_the_press_it_becomes_share_one_key() -> None:
    """The line the model wrote and the line the adapter sent are one action."""
    brain = object.__new__(OurBrain)
    brain._nameable_under = lambda decision: (1, BUTTON)  # type: ignore[method-assign]

    click = repeat_key(a_click(), None, brain._control_key(a_click()))
    press = repeat_key(Decision(verb="el_press", element=1, raw="el_press #1"), None, "#1")
    assert click == press, f"one control, two keys: {click!r} and {press!r}"


def test_two_controls_are_two_keys() -> None:
    """A press on a different control is a different action, so it is not a repeat."""
    brain = object.__new__(OurBrain)
    brain._nameable_under = lambda decision: (1, BUTTON)  # type: ignore[method-assign]

    first = repeat_key(Decision(verb="el_press", element=1, raw="el_press #1"), None, "#1")
    second = repeat_key(Decision(verb="el_press", element=2, raw="el_press #2"), None, "#2")
    assert first != second, f"two controls, one key: {first!r}"


def test_a_click_on_something_unnamed_keeps_its_landing_point_exactly() -> None:
    """A canvas has no name to key on, and two points in it are two places to draw."""
    brain = object.__new__(OurBrain)
    brain._nameable_under = lambda decision: None  # type: ignore[method-assign]

    here = repeat_key(a_click(), None, brain._control_key(a_click()))
    a_pixel_away = repeat_key(Decision(verb="click", x=289, y=213, raw="click 289 213"), None, None)
    assert here == "click 288 213 @288,213", here
    assert here != a_pixel_away, "a tolerance around the point would refuse a second drawing action"


def test_without_the_lookup_the_guard_keys_on_the_line_as_before() -> None:
    """Every loop that does not wire `control_of` keeps the behaviour it had."""
    assert repeat_key(a_click(), None, None) == "click 288 213 @288,213"
    element = Decision(verb="el_press", element=1, raw="el_press #1")
    assert repeat_key(element, None, None) == "el_press #1"


def test_the_adapter_answers_with_the_number_the_client_resolves() -> None:
    """The key is the `#N` in the line the client carries out, not a private name."""
    brain = object.__new__(OurBrain)
    brain._nameable_under = lambda decision: (4, BUTTON)  # type: ignore[method-assign]
    assert brain._control_key(a_click()) == "#4"
    assert brain._control_key(Decision(verb="el_press", element=4, raw="el_press #4")) == "#4"


# -- and the guard, end to end through the loop ----------------------------------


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


def guard_loop(script, control_of):  # type: ignore[no-untyped-def]
    """A loop whose every line is recorded, with the control lookup under the test's hand."""
    turns = list(script)
    executed: list[str] = []

    def decide(frame, task, said, turn=None):  # type: ignore[no-untyped-def]
        return turns.pop(0) if turns else [Decision(verb="done", text="finished", raw='done "finished"')]

    def execute(item):  # type: ignore[no-untyped-def]
        executed.append(item.raw or item.summary())
        # `sent` is what the guard remembers: a line the client never accepted is not a
        # press that happened, and only a press that went out can be repeated.
        return Outcome(True, verified=True, sent=True)

    engine = loop_module.EngineLoop(
        capture=Frames([changed()] * 20),
        decide=decide,
        execute=execute,
        control_of=control_of,
    )
    return engine, executed


def test_a_click_then_the_press_it_became_is_refused_not_pressed_twice() -> None:
    """Step 12's failure, at the level the guard decides: one control, one press."""
    control = {(288, 213): "#1"}

    def control_of(decision: Decision) -> str | None:
        if decision.on_element:
            return f"#{decision.element}"
        return control.get((int(decision.x), int(decision.y)))

    # Both lines in one turn, which is the shape step 12 failed on: the model writes the
    # click, the answer says it landed, and the same turn goes on to press it by name.
    engine, executed = guard_loop(
        [
            [
                Decision(verb="click", x=288, y=213, raw="click 288 213"),
                Decision(verb="el_press", element=1, raw="el_press #1"),
            ],
        ],
        control_of,
    )
    run = engine.run("press the button")

    assert executed == ["click 288 213"], f"the same control was pressed twice: {executed}"
    assert any("was already done in this task" in line for line in run.said), run.said


def test_a_press_on_a_second_control_still_goes_out() -> None:
    """The rule is identity, not "press once per task"."""

    def control_of(decision: Decision) -> str | None:
        return f"#{decision.element}"

    engine, executed = guard_loop(
        [
            [Decision(verb="el_press", element=1, raw="el_press #1")],
            [Decision(verb="el_press", element=2, raw="el_press #2")],
        ],
        control_of,
    )
    run = engine.run("press both buttons")

    assert executed == ["el_press #1", "el_press #2"], executed
    assert run.stopped == "done", run.stopped
