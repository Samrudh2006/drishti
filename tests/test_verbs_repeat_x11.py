"""Test the production repeat guard with a real fixture effect, not a mock call count."""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace
from typing import Any

import pytest

from drishti.client.dispatch import Dispatcher
from drishti.engine.adapter import OurBrain
from drishti.engine.decide import Decision, parse
from drishti.engine.gate import Frame
from drishti.engine.loop import EngineLoop, Outcome, repeat_key
# `probe` is a fixture, imported so pytest registers it for this module; the tests take it
# as a parameter of the same name, which is what makes it look unused and redefined here.
from tests.test_verbs_on_a_real_window import Probe, probe  # noqa: F401

pytestmark = pytest.mark.linux


@pytest.mark.parametrize("form,button,press_count,double_count", [
    ("double {x} {y}", 1, 2, 1),
    ("click {x} {y} x2", 1, 2, 1),
    ("click {x} {y} right", 3, 1, 0),
])
def test_one_gesture_survives_the_control_repeat_guard(
    probe: Probe,  # noqa: F811
    form: str, button: int, press_count: int, double_count: int
) -> None:
    x, y = probe.point("area", 0.5, 0.5)
    first = parse(form.format(x=x, y=y))
    assert isinstance(first, Decision)
    again = Decision(verb="el_press", element=1, raw="el_press #1")
    # A supplied table resolves the point to one named control. The repeat-key
    # callback is the actual adapter's. Frame/provider transport is not in scope.
    brain = OurBrain(None, None, None, None, None, None)
    brain.elements = SimpleNamespace(table="verb-fixture", elements={
        1: {"title": "Gesture area", "role": "button", "x": x - 10, "y": y - 10, "w": 20, "h": 20},
    })
    assert repeat_key(first, None, brain._control_key(first)) == "control #1"
    dispatcher = Dispatcher(actor=probe.actor, mode="drive", beat_ms=0)
    probe.focus()
    before = len(probe.records())

    def execute(item: Decision) -> Outcome:
        # If the guard leaked the repeat, deliberately apply the left click to the
        # same point; GTK, not the call list, would show the extra press.
        line = f"click {x} {y}" if item is again else item.raw
        sent = asyncio.run(dispatcher.run({"line": line}))
        assert sent.ok, sent.error
        return Outcome(True, verified=True, sent=True)

    frame = Frame(width=1024, height=768, meta={"windows": 1, "changed_rect": [0, 0, 1024, 768]})
    turns = iter([[first, again, Decision(verb="done", text="gesture tested", raw='done "gesture tested"')]])
    run = EngineLoop(capture=SimpleNamespace(newest=lambda: frame), decide=lambda *_: next(turns, []),
                     execute=execute, control_of=brain._control_key).run("exercise one gesture")
    assert any("was already done in this task" in note for note in run.said), run.said
    if button == 3:
        probe.until(lambda rs: [r for r in rs if r["event"] == "menu"], since=before)
    else:
        probe.until(lambda rs: len([r for r in rs if r["event"] == "release"]) >= press_count, since=before)
    # Flush X input before counting; an extra ordinary click is a test failure.
    time.sleep(0.10)
    events: list[dict[str, Any]] = probe.records()[before:]
    assert [r["button"] for r in events if r["event"] == "press"] == [button] * press_count
    assert len([r for r in events if r["event"] == "double"]) == double_count
