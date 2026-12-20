"""A coordinate click on a control the table can name is pressed by name, and says so.

The refusal this replaces was defensible and wrong. A person who says "click the button
that counts its presses" cannot see the difference between the pixel they aimed at and
the control it landed on, so refusing spends a turn - and in a one-shot run, the whole
task - defending a distinction they never asked for. The rule that matters is that the
product does not guess at a control it can name; pressing the control it named honours
that rule, and the answer says which route ran.

Four things have to stay true, and each has a test here:

1. the substituted line is judged at the stricter of the two tiers, never the pixel's;
2. the sentence says which route ran;
3. a coordinate click on something unnamed still goes to the pixel;
4. a stale index still refuses.
"""

from __future__ import annotations

from types import SimpleNamespace

from drishti.engine.loop import Outcome
from drishti.engine.adapter import OurBrain
from drishti.engine.commands import Command
from drishti.engine.decide import Decision
from drishti.engine import tiers

BUTTON = {"title": "Press me", "role": "button", "bounds": [200, 200, 100, 30]}


def a_click() -> Decision:
    return Decision(verb="click", x=288, y=213, raw="click 288 213")


def a_brain(named, element_outcome: Outcome | None = None) -> tuple[OurBrain, dict]:
    """A brain with only the parts `_execute_traced` touches, and a record of what ran."""
    brain = object.__new__(OurBrain)
    seen: dict = {"elements": [], "pixels": []}
    brain.ring = SimpleNamespace(newest=lambda: None, latest=lambda n: [])
    brain.look = None
    brain._screen_planner = SimpleNamespace(active=False)

    class Executor:
        async def execute(self, command, frame=None):
            seen["pixels"].append(command)
            return SimpleNamespace(error=None, observed=None)

    brain.executor = Executor()
    brain._stale_line = lambda: ""
    brain._nameable_under = lambda decision: named
    brain._refused = lambda command, frame: None
    brain._outcome = lambda result, detail: Outcome(True, verified=True, detail=detail)

    def on_element(decision: Decision) -> Outcome:
        seen["elements"].append(decision)
        if element_outcome is not None:
            return element_outcome
        return Outcome(True, verified=True, detail=f"sent el_press #{decision.element}")

    brain._execute_on_element = on_element
    return brain, seen


def test_a_coordinate_click_on_a_named_control_is_pressed_by_name() -> None:
    brain, seen = a_brain((1, BUTTON))
    outcome = brain._execute_traced(a_click())

    assert outcome.ok is True, outcome
    assert seen["pixels"] == [], "the pixel click went out on a control the table named"
    assert [d.element for d in seen["elements"]] == [1], seen["elements"]
    assert seen["elements"][0].verb == "click", seen["elements"][0]
    # The line that runs carries the tier of the line it stands in for. Without this the
    # substitution would be judged as a named press, which is `local`, and an app set to
    # refuse a pixel click would get one.
    assert getattr(seen["elements"][0], "tier_floor", None) == "changing", seen["elements"][0]


def test_the_answer_says_which_route_ran() -> None:
    brain, _ = a_brain((1, BUTTON))
    outcome = brain._execute_traced(a_click())

    assert "pressed by name" in outcome.detail, outcome.detail
    assert "(288, 213)" in outcome.detail, outcome.detail
    assert "#1" in outcome.detail, outcome.detail
    assert "Press me" in outcome.detail, outcome.detail
    assert "rather than at a pixel" in outcome.detail, outcome.detail


def test_a_coordinate_click_on_something_unnamed_still_goes_to_the_pixel() -> None:
    """A canvas, a video, a drawn region: a pixel is the honest route, and it is kept."""
    brain, seen = a_brain(None)
    outcome = brain._execute_traced(a_click())

    assert outcome.ok is True, outcome
    assert seen["elements"] == [], "a pixel click was rewritten into a named press"
    assert [(c.args["x"], c.args["y"]) for c in seen["pixels"]] == [(288, 213)], seen["pixels"]


def test_a_refused_element_press_is_reported_as_refused() -> None:
    """A stale index is refused inside `_execute_on_element`; the substitution passes it on."""
    refused = Outcome(False, detail="element 1 is not in the table this turn was shown", replan=True)
    brain, seen = a_brain((1, BUTTON), element_outcome=refused)
    outcome = brain._execute_traced(a_click())

    assert outcome.refused is True or outcome.ok is False, outcome
    assert "not in the table" in outcome.detail, outcome.detail
    assert seen["pixels"] == [], "a stale index fell through to the pixel click"


def test_the_substituted_press_keeps_the_pixel_lines_tier() -> None:
    """THE TIER COMES FROM THE STRICTER OF THE TWO LINES, never the pixel's.

    A named press on an ordinary control is `local`; the pixel click it stands in for is
    `changing`. The line that runs is still the line a person's app was set to refuse, so
    the substitution may raise the bar and never lower it. Mutation: let `tiers.of` ignore
    `tier_floor` and this test goes red, which is the point of it.
    """
    press = Command(verb="el_press", args={"el": 1, "element": BUTTON, "table": "t1"}, raw="")
    assert tiers.of(press, targets=[BUTTON])[0] == "local", "an ordinary named press is not local any more"

    substituted = Command(
        verb="el_press", args={"el": 1, "element": BUTTON, "table": "t1"}, raw="", tier_floor="changing"
    )
    tier, why = tiers.of(substituted, targets=[BUTTON])
    assert tier == "changing", f"the substitution lowered the bar to {tier}"
    assert "changing" in why, why


def test_the_substitution_carries_the_tier_floor_to_the_command_that_runs() -> None:
    """The floor is on the command the client is handed, which is what `tiers.of` reads."""
    from drishti.engine.adapter import _element_command, _with_tier_floor

    marked = _with_tier_floor(Decision(verb="click", element=1, raw="click 288 213"), "changing")
    command = _element_command(marked, BUTTON, table="t1")

    assert command.verb == "el_press", command.verb
    assert command.tier_floor == "changing", command.tier_floor


def test_a_floor_can_raise_a_tier() -> None:
    """The point of the concept: a line that stands in for a costlier one is judged costlier."""
    press = Command(verb="el_press", args={"el": 1}, raw="", tier_floor="irreversible")
    assert tiers.of(press, targets=[BUTTON])[0] == "irreversible"


def test_a_floor_cannot_lower_a_tier() -> None:
    """A floor is a floor: asking for `local` on a line the rules judge `changing` changes nothing."""
    click = Command(verb="click", args={"x": 288, "y": 213}, raw="", tier_floor="local")
    assert tiers.of(click)[0] == "changing", "a floor was allowed to lower the bar"


def test_a_command_with_no_floor_is_judged_exactly_as_before() -> None:
    """The new field is invisible to every line that does not use it."""
    named = Command(verb="el_press", args={"el": 1}, raw="")
    assert tiers.of(named, targets=[BUTTON])[0] == "local"
    assert tiers.of(named, targets=[BUTTON])[0] == tiers.of(Command(verb="el_press", args={"el": 1}, raw="", tier_floor=None), targets=[BUTTON])[0]
    unnamed = Command(verb="click", args={"x": 1, "y": 2}, raw="")
    assert tiers.of(unnamed)[0] == "changing"
