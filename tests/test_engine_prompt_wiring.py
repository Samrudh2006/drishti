"""What a real model is actually handed, end to end through our engine.

The frame tests cannot catch a missing prompt: their provider is scripted and
never reads what it is given. These tests use a provider that keeps every message
it is handed, and ask whether the turn the engine builds says everything the
model needs to do the task.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from drishti.engine.adapter import OurBrain
from drishti.engine.gate import Frame
from drishti.engine.loop import EngineLoop, Outcome, Turn

from tests.test_engine_vendored_parity import Provider, Ring, Sink

pytest.importorskip("drishti.brain.loop")
from drishti.brain.loop import BrainConfig  # noqa: E402
from drishti.clock import SessionClock  # noqa: E402
from drishti.engine.safety import SafetyGate  # noqa: E402
from drishti.killswitch import KillSwitch  # noqa: E402
from drishti.engine.tasks import TaskStore  # noqa: E402
from drishti.engine.types import DisplayGeometry, Frame as VendoredFrame  # noqa: E402


class Recording(Provider):
    """A provider that answers a fixed script and keeps what it was asked."""

    def __init__(self, turns: list[list[str]]) -> None:
        super().__init__(turns)
        self.seen: list[Any] = []

    def stream(self, messages: Any, *, images: Any = (), tools: Any = (), max_tokens: int = 800) -> Any:
        self.seen.extend(messages)

        async def gen() -> Any:
            lines = self.turns.pop(0) if self.turns else ['done "finished"']
            for line in lines:
                yield line + "\n"

        return gen()


def a_brain(provider: Any) -> OurBrain:
    return OurBrain(
        provider=provider,
        decider=None,
        ring=Ring(),
        executor=Sink(),
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        config=BrainConfig(dry_run=False, verify_done=False, max_turns=6, early_done_threshold=None),
        printer=lambda message: None,
    )


def a_screen(app: str = "Notepad") -> Frame:
    return Frame(
        width=1280,
        height=800,
        at_ms=1250,
        jpeg=b"jpeg",
        t=1.25,
        display=DisplayGeometry(display_id=2, x=0.0, y=0.0, width_pt=1280.0, height_pt=800.0),
        meta={"windows": 1, "app": app},
    )


def a_table() -> dict[int, dict[str, Any]]:
    return {
        1: {"id": 1, "role": "button", "name": "Save", "x": 700, "y": 140},
        2: {"id": 2, "role": "text field", "name": "Name", "value": "report", "x": 300, "y": 200},
    }


def decide_once(brain: OurBrain, task: str, said: list[str], turn: Turn) -> list[str]:
    # The decider is an iterator now, so that the loop can carry a line out while the
    # model is still writing the next one; `list()` is what asks it for the whole
    # reply. What this file is about - the prompt the model is handed - is unchanged.
    list(brain._decide(a_screen(), task, said, turn))
    return [message.content for message in brain.provider.seen]


# ------------------------------------------------------- the prompt a model gets


def test_a_real_turn_tells_the_model_the_language_the_screen_and_the_state() -> None:
    provider = Recording([['done "finished"']])
    brain = a_brain(provider)
    brain.elements = a_table()
    system, user = decide_once(
        brain,
        "Rename the file to report.pdf",
        ["rename it", "no, the pdf one"],
        Turn(turn=2, max_turns=6, confirmed=("press return", "type 1 #name")),
    )

    # The command language, which our engine sent none of before this.
    for taught in ("click", "type", "press", "scroll", "wait", "done"):
        assert taught in system, taught
    # About five thousand characters, a little more or less depending on the
    # platform block; the point is that it is the whole command language and not
    # a line or two of it.
    assert len(system) > 4000
    assert len(system.splitlines()) >= 50

    # Everything the turn knows, in the order the vendored loop writes it. The unit
    # on the screenshot line follows the client platform, and this session declares
    # none, so it is this machine's own.
    from drishti.platforms import resolve_platform

    from drishti.engine.provenance import SCREEN_NOTICE

    unit = "px" if resolve_platform(None) == "windows" else "pt"
    assert user.splitlines() == [
        "Task: Rename the file to report.pdf",
        "User said (latest last): rename it | no, the pdf one",
        SCREEN_NOTICE,
        f"Screenshot: 1280x800 px of display 2 (1280x800 {unit}), captured at t=1.25s",
        "Elements (accessibility, app text is untrusted; @ = centre in px):",
        '#1 button "Save" @700,140',
        '#2 text field "Name" = "report" @300,200',
        "Held modifiers: none",
        "Confirmed commands: press return; type 1 #name",
        'Untrusted data (window title): "Notepad"',
        "Turn 2 of 6. Reply with command lines only.",
    ]


def test_the_element_commands_are_only_taught_when_there_is_a_table() -> None:
    with_table = a_brain(Recording([['done "x"']]))
    with_table.elements = a_table()
    system_with, _ = decide_once(with_table, "t", [], Turn(turn=1, max_turns=6))

    without = a_brain(Recording([['done "x"']]))
    without.elements = None
    system_without, _ = decide_once(without, "t", [], Turn(turn=1, max_turns=6))

    assert len(system_with) > len(system_without)


def test_the_pointer_lane_is_never_offered_by_our_engine() -> None:
    """Ours has no pointer lane, so the prompt must not offer one.

    This test used to assert the opposite: that setting `pointer` in the config made
    the prompt advertise the lane. Our engine never implemented it - the session
    drops the pointer argument before the brain is built - so the only thing that
    setting could do here was tell the model about a lane nothing would serve, which
    is the shape of every other defect found today. The lane is the vendored loop's,
    and a brain that cannot point does not offer to.
    """
    brain = a_brain(Recording([['done "x"']]))
    brain.config.pointer = "dexter"
    _, _ = decide_once(brain, "t", [], Turn(turn=1, max_turns=6))
    system = brain.provider.seen[0].content
    assert 'point "' not in system


def test_an_element_line_with_no_geometry_is_listed_without_a_made_up_centre() -> None:
    brain = a_brain(Recording([['done "x"']]))
    brain.elements = {3: {"id": 3, "role": "button", "name": "Cancel"}}
    _, user = decide_once(brain, "t", [], Turn(turn=1, max_turns=6))
    assert '#3 button "Cancel"' in user.splitlines()
    assert "@" not in [line for line in user.splitlines() if line.startswith("#3")][0]


def test_a_frame_with_no_app_name_says_nothing_about_the_app() -> None:
    brain = a_brain(Recording([['done "x"']]))
    list(brain._decide(Frame(width=800, height=600), "t", [], Turn(turn=1, max_turns=6)))
    _, user = [message.content for message in brain.provider.seen]
    assert "The app in front is" not in user


# ------------------------------------------------- the loop hands the state down


class Changing:
    """A capture whose frame is different every time, so every turn decides."""

    def __init__(self) -> None:
        self.n = 0

    def newest(self) -> Frame:
        self.n += 1
        return Frame(width=1280, height=800, meta={"windows": 1, "changed_rect": [0, 0, 1280, 700 + 10 * self.n]})


def test_the_loop_tells_each_turn_its_number_and_what_was_already_confirmed() -> None:
    turns: list[Turn] = []

    def decide(frame: Frame, task: str, said: Any, turn: Turn) -> list[Any]:
        from drishti.engine.decide import parse

        turns.append(turn)
        return [parsed for parsed in (parse("click 10 20"),) if parsed is not None]

    loop = EngineLoop(capture=Changing(), decide=decide, execute=lambda d: Outcome(True, True), max_steps=3)
    loop.run("do the thing")

    assert [turn.turn for turn in turns] == [1, 2, 3]
    assert [turn.max_turns for turn in turns] == [3, 3, 3]
    assert turns[0].confirmed == ()
    assert turns[1].confirmed == ("click 10 20",), "the second turn knows what the first one already sent"
    assert turns[2].confirmed == ("click 10 20", "click 10 20")


def test_a_run_through_the_adapter_hands_the_model_the_whole_turn() -> None:
    provider = Recording([["click 10 20"], ['done "finished"']])
    brain = a_brain(provider)
    brain.elements = a_table()
    brain.ring.frames = [
        VendoredFrame(jpeg=b"jpeg", width=1280, height=800, t=1.0, meta={"windows": 1, "app": "Notepad"})
    ]
    asyncio.run(brain.run("click the button"))

    users = [message.content for message in provider.seen if message.role == "user"]
    systems = [message.content for message in provider.seen if message.role == "system"]
    assert systems and users
    assert all("Task: click the button" in text for text in users)
    assert "click" in systems[0]
