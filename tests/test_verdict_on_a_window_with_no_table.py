"""A window with no element table can still be verified, when the model tier is on.

The shipped loop installed its done verifier only when the session had an element table:
`verify=self._done_verdict(task) if (live and self._rows()) else None`. The reason was
sound - a verifier that can only answer None turns every done into "no verdict", and a
table-less client could then never finish anything. What the test left out was the other
tier: `_done_verdict` falls through to a model call when `done_model_verdict` is on, and
that needs no table. So a canvas, a game, an app that publishes no UIA names, or a window
whose walk failed had NO verifier at all, however the config was set, and a done whose
pixels had moved landed `done with no verdict`.

Two halves are pinned here: the wiring decides per tier (and is unchanged when neither
tier can answer), and the loop really does turn a verifier's answer into done or below
the threshold on such a session.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from drishti.engine.adapter import OurBrain
from drishti.engine.decide import parse
from drishti.engine.gate import Frame
from drishti.engine.loop import EngineLoop, Outcome


def a_brain(rows: Any, model_tier: bool, decider: Any = None) -> OurBrain:
    brain = OurBrain(provider=None, decider=decider, ring=None, executor=None, gate=None, clock=None)
    brain.config = SimpleNamespace(done_model_verdict=model_tier)
    brain._rows = lambda: rows
    return brain


class A_Decider:
    """Only its presence matters to the wiring: a model to ask, or none."""


TABLE = {1: ("button", "Press me")}


def test_a_table_alone_is_enough() -> None:
    assert a_brain(TABLE, False)._verdict_available() is True


def test_the_model_tier_alone_is_enough_and_that_is_the_fix() -> None:
    """No table, a model to ask: a verifier can be asked, so one is installed."""
    assert a_brain(None, True, decider=A_Decider())._verdict_available() is True


def test_the_model_tier_is_the_fallback_when_there_is_no_table() -> None:
    """THE DEFAULT NO LONGER DECIDES IT. With no table, the model tier is on whatever the
    config says, because it is the only verifier that can exist on that window."""
    assert a_brain(None, False, decider=A_Decider())._verdict_available() is True


def test_no_table_and_no_model_to_ask_leaves_no_verifier() -> None:
    """The reason the guard existed, kept: a verifier that can only answer None is not one.

    No table and no model to ask means every done would become "no verdict", which is
    unverified - so a client with no table could never finish anything at all.
    """
    assert a_brain(None, False)._verdict_available() is False


class Frames:
    def __init__(self, frames: list[Frame]) -> None:
        self.frames = frames

    def newest(self) -> Frame | None:
        return self.frames[0] if self.frames else None


def a_frame() -> Frame:
    return Frame(width=1000, height=800, meta={"windows": 1, "changed_rect": [0, 0, 900, 700]})


def run_with_verdict(p: float | None) -> Any:
    """A table-less session: no tree, a screen that moved, and a verifier that answers."""

    turns = {"n": 0}

    def decide(frame: Frame, task: str, said: Any, turn: Any = None) -> list[Any]:
        turns["n"] += 1
        line = "click 10 20" if turns["n"] == 1 else 'done "pressed it"'
        parsed = parse(line)
        assert parsed is not None
        return [parsed]

    def execute(item: Any) -> Outcome:
        return Outcome(True, sent=True, detail="sent click 10 20")

    loop = EngineLoop(
        capture=Frames([a_frame()]),
        decide=decide,
        execute=execute,
        max_steps=4,
        changed=lambda: True,
        verify=lambda summary: p,
        done_threshold=0.5,
    )
    return loop.run("press the button")


def test_a_verifier_that_agrees_lands_done_on_a_table_less_session() -> None:
    run = run_with_verdict(1.0)
    assert run.stopped == "done", f"a verified done on a table-less session did not land done: {run.stopped}"


def test_a_verifier_that_disagrees_lands_below_the_threshold() -> None:
    """A rejected done is never a done, and it says which rejection it was.

    The stop reason changed when a line the run had already sent stopped being sent
    again: a claim whose effect the screen does not show now ends "done with an
    unverified screen" instead of going back to the planner, because a planner told to
    redo the work redoes it - the duplicate open in the searching frame. The assertion
    that matters is unchanged: a done the verifier rejected is not accepted.
    """
    run = run_with_verdict(0.0)
    assert run.stopped != "done", "a done the verifier rejected was accepted"
    assert run.stopped in ("done below the verifier's threshold", "done with an unverified screen"), run.stopped
