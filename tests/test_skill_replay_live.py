"""A saved skill replays in the live path, and the planner is the fallback.

`drishti do` could always replay a recording. A task started from the pill matched the
same skill and handed its written steps to the model as prompt text, so the same job cost
a model call and could come out differently every time. These tests are the live half:
the recording runs its own steps through the dispatcher (so the gate and the freshness
check apply), the planner is asked only when a step no longer matches the screen, and the
person is told when that happened.

No screen is read and no input is sent: the frame, the element table and the dispatcher
are fakes, and what is asserted is the line each recorded step turned into.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from drishti.brain.loop import RunResult
from drishti.config import Config
from drishti.elements import ElementTable
from drishti.record import Recording, Selector, Step
from drishti.server import skillreplay
from drishti.server.session import Session


class Frame:
    def __init__(self, seq: int = 1, width: int = 800, height: int = 600) -> None:
        self.seq = seq
        self.width = width
        self.height = height
        self.t = 10.0


class Ring:
    def __init__(self, frame: Frame, *, moves: bool = True) -> None:
        self.frame = frame
        self.moves = moves
        self.waits = 0

    async def wait_first(self) -> bool:
        return True

    def newest(self) -> Frame:
        return self.frame

    async def wait_for(self, predicate: Any, timeout: float) -> bool:
        self.waits += 1
        if not self.moves:
            # A client that stopped sending: the same frame, forever.
            return bool(predicate(self.frame))
        # A new frame after every action, as a live client sends.
        self.frame = Frame(self.frame.seq + 1, self.frame.width, self.frame.height)
        return bool(predicate(self.frame))


class Store:
    def __init__(self, table: ElementTable | None) -> None:
        self.table = table

    async def wait_for(self, seq: int, width: int, height: int) -> ElementTable | None:
        if self.table is None:
            return None
        # A live client reads the table out of the frame it is looking at, so the table
        # carries that frame's sequence. Handing back the older table is the stale case
        # the replay is supposed to refuse.
        if self.table.frame_seq == seq:
            return self.table
        return ElementTable(
            table=self.table.table,
            frame_seq=seq,
            width=self.table.width,
            height=self.table.height,
            elements=dict(self.table.elements),
        )


class KillSwitch:
    stopped = False


class Session_:
    """What the replay asks of the session: is it stopped, and which mode."""

    def __init__(self) -> None:
        self.stopping = False
        self.mode = "background"

    def guard_tripped(self) -> bool:
        return False


class Executor:
    def __init__(self) -> None:
        self.s = Session_()


class Clock:
    def now(self) -> float:
        return 20.0


class Config_:
    dry_run = False
    app_response_timeout_s = 2.0


class Brain:
    """The narrow surface a replay uses, with the dispatcher recording its lines."""

    def __init__(self, table: ElementTable | None, *, verdict: str = "allow", error: str = "") -> None:
        self.ring = Ring(Frame())
        self.elements = Store(table)
        self.killswitch = KillSwitch()
        self.interrupted = asyncio.Event()
        self.executor = Executor()
        self.clock = Clock()
        self.cfg = Config_()
        self.timings: list[Any] = []
        self.table = None
        self.task = ""
        self.lines: list[str] = []
        self._verdict = verdict
        self._error = error

    async def _dispatch(self, cmd: Any, timing: Any, frame: Any) -> None:
        self.lines.append(cmd.raw)
        timing.extra["verdict"] = self._verdict
        if self._error:
            timing.extra["error"] = self._error
        self.timings.append(timing)

    def _log(self, *args: Any, **fields: Any) -> None:
        return None


def table_with(role: str, name: str, number: int = 3) -> ElementTable:
    return ElementTable(
        table="t1",
        frame_seq=1,
        width=800,
        height=600,
        elements={number: {"role": role, "title": name, "x": 10, "y": 10, "w": 40, "h": 20}},
    )


def click(selector: str) -> Recording:
    return Recording(name="save-note", steps=[Step(kind="click", selector=Selector(uia=selector))])


# -- the selector a recording carries -------------------------------------------


def test_a_selector_reads_role_and_name_in_either_order() -> None:
    assert skillreplay.selector_parts("role=button name=Save") == ("button", "Save")
    assert skillreplay.selector_parts("name=Save role=button") == ("button", "Save")


def test_a_name_with_spaces_survives_the_read() -> None:
    assert skillreplay.selector_parts("role=button name=Save and close") == ("button", "Save and close")


def test_a_selector_with_no_role_or_no_name_names_nothing() -> None:
    assert skillreplay.selector_parts("role=button") is None
    assert skillreplay.selector_parts("") is None


# -- replaying -----------------------------------------------------------------


def test_a_recorded_click_replays_through_the_dispatcher() -> None:
    brain = Brain(table_with("AXButton", "Save"))
    attempt = asyncio.run(skillreplay.replay(brain, "save-note", click("role=button name=Save")))
    assert attempt.result is not None and attempt.result.status == "done"
    assert brain.lines == ["press #3"], "the recorded control is named by its number, not a pixel"


def test_the_role_must_match_too() -> None:
    """A checkbox called Save is not the button that was recorded."""
    brain = Brain(table_with("AXCheckBox", "Save"))
    attempt = asyncio.run(skillreplay.replay(brain, "save-note", click("role=button name=Save")))
    assert attempt.result is None and attempt.done == 0


def test_a_control_that_is_gone_hands_the_task_to_the_planner() -> None:
    brain = Brain(ElementTable(table="t1", frame_seq=1, width=800, height=600, elements={}))
    attempt = asyncio.run(skillreplay.replay(brain, "save-note", click("role=button name=Save")))
    assert attempt.result is None
    assert attempt.done == 0 and attempt.step is not None and attempt.step.kind == "click"
    assert brain.lines == []


def test_a_disabled_control_is_not_pressed() -> None:
    table = table_with("AXButton", "Save")
    table.elements[3]["enabled"] = False
    attempt = asyncio.run(skillreplay.replay(Brain(table), "save-note", click("role=button name=Save")))
    assert attempt.result is None


def test_a_typed_step_names_the_field_and_quotes_the_text() -> None:
    recording = Recording(
        name="s", steps=[Step(kind="type", selector=Selector(uia="role=textfield name=Search"), value="drishti")]
    )
    brain = Brain(table_with("AXTextField", "Search", number=7))
    attempt = asyncio.run(skillreplay.replay(brain, "s", recording))
    assert attempt.result is not None and attempt.result.status == "done"
    assert brain.lines == ['type #7 "drishti"']


def test_a_dom_step_is_left_to_the_planner_because_no_table_can_confirm_it() -> None:
    recording = Recording(name="s", steps=[Step(kind="click", selector=Selector(dom="#save"))])
    attempt = asyncio.run(skillreplay.replay(Brain(table_with("AXButton", "Save")), "s", recording))
    assert attempt.result is None


def test_a_recorded_point_clicks_that_point() -> None:
    recording = Recording(name="s", steps=[Step(kind="click", selector=Selector(point=(120, 240)))])
    brain = Brain(table_with("AXButton", "Save"))
    attempt = asyncio.run(skillreplay.replay(brain, "s", recording))
    assert attempt.result is not None
    assert brain.lines == ["click 120 240"]


def test_a_point_outside_the_frame_is_not_clicked() -> None:
    recording = Recording(name="s", steps=[Step(kind="click", selector=Selector(point=(900, 240)))])
    attempt = asyncio.run(skillreplay.replay(Brain(table_with("AXButton", "Save")), "s", recording))
    assert attempt.result is None


def test_a_key_step_presses_the_key() -> None:
    recording = Recording(name="s", steps=[Step(kind="key", value="ctrl+s")])
    brain = Brain(table_with("AXButton", "Save"))
    attempt = asyncio.run(skillreplay.replay(brain, "s", recording))
    assert attempt.result is not None
    assert brain.lines == ["press ctrl+s"]


def test_a_refused_step_stops_the_run_instead_of_planning_around_it() -> None:
    brain = Brain(table_with("AXButton", "Save"), verdict="deny")
    attempt = asyncio.run(skillreplay.replay(brain, "save-note", click("role=button name=Save")))
    assert attempt.result is not None and attempt.result.status == "stopped"


def test_a_failed_step_stops_the_run_and_names_it() -> None:
    brain = Brain(table_with("AXButton", "Save"), error="target vanished")
    attempt = asyncio.run(skillreplay.replay(brain, "save-note", click("role=button name=Save")))
    assert attempt.result is not None and attempt.result.status == "stopped"


def test_a_stale_target_hands_the_task_to_the_planner() -> None:
    brain = Brain(table_with("AXButton", "Save"), error="stale_target: the list moved")
    attempt = asyncio.run(skillreplay.replay(brain, "save-note", click("role=button name=Save")))
    assert attempt.result is None


def test_the_fallback_sentence_names_the_skill_and_the_step() -> None:
    step = Step(kind="click", selector=Selector(uia="role=button name=Save"))
    said = skillreplay.fell_back("save-note", 1, step)
    assert "save-note" in said and "Save" in said and "1 step" in said


# -- what the live path offers a recording -------------------------------------


def a_skill(folder: Path, name: str = "save-note", when: str = "save my note") -> Path:
    skill = folder / name
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        f"---\nname: {name}\nwhen: {when}\nsteps:\n  - press the Save button\n---\n",
        encoding="utf-8",
    )
    Recording(name=name, steps=[Step(kind="click", selector=Selector(uia="role=button name=Save"))]).save(skill)
    return skill


@pytest.fixture()
def session(tmp_path: Path) -> Session:
    a_skill(tmp_path / "skills")
    cfg = Config(provider="fake:demo", decider="fake", data_dir=str(tmp_path))
    made = Session(cfg, ws=None)
    # A session starts in dry-run; a person's task runs in a mode that carries lines.
    made.mode = "background"
    return made


def test_the_live_path_offers_the_recording_that_matches_the_request(session: Session) -> None:
    saved = session.recorded_skill("save my note")
    assert saved is not None
    skill, recording = saved
    assert skill.name == "save-note" and len(recording.steps) == 1


def test_a_request_the_skill_does_not_cover_is_not_given_its_steps(session: Session) -> None:
    assert session.recorded_skill("what is the weather") is None


def test_a_dry_run_never_replays(session: Session) -> None:
    session.mode = "dry-run"
    assert session.recorded_skill("save my note") is None


def test_a_guide_session_never_replays(session: Session) -> None:
    session.mode = "guide"
    assert session.recorded_skill("save my note") is None


def test_a_skill_without_a_recording_is_the_prompts_business(tmp_path: Path) -> None:
    skill = tmp_path / "skills" / "read-a-form"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        "---\nname: read-a-form\nwhen: read this form\nsteps:\n  - read the form\n---\n", encoding="utf-8"
    )
    session = Session(Config(provider="fake:demo", decider="fake", data_dir=str(tmp_path)), ws=None)
    session.mode = "background"
    assert session.recorded_skill("read this form") is None


# -- the wiring: plan() tries the recording before the planner ------------------


class Pill:
    def started(self, *a: Any) -> None:
        return None

    def titled(self, *a: Any) -> None:
        return None

    def finished(self, **k: Any) -> None:
        return None

    def unverified(self, *a: Any) -> None:
        return None

    def failed(self, *a: Any) -> None:
        return None

    def plan(self, *a: Any) -> None:
        return None

    def plan_shown(self, *a: Any) -> None:
        return None


class PlannerBrain(Brain):
    """The brain plan() builds for the model half: it must not be asked."""

    def __init__(self, *a: Any, **k: Any) -> None:
        super().__init__(None)
        self.said: list[str] = []
        self.cfg = Config_()
        self.cfg.guide = False  # type: ignore[attr-defined]
        self.confirmed: list[str] = []
        self.hints: list[str] = []
        self.private_hints: list[str] = []
        self.asked = 0

    async def run(self, request: str) -> RunResult:
        self.asked += 1
        return RunResult("done", "planned it")


def wire(
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
    brain: Brain,
    table: ElementTable | None = None,
    approve: bool = True,
) -> dict[str, Any]:
    """Everything plan() touches besides the run itself, and a record of the says."""
    said: list[str] = []
    seen: dict[str, Any] = {"preview": 0, "says": said, "shown": [], "approve": approve}

    async def show_plan(t: Any, steps: list[str], binding: Any) -> bool:
        seen["shown"].append(list(steps))
        return bool(seen["approve"])

    async def fresh() -> None:
        return None

    async def publish(*a: Any, **k: Any) -> None:
        return None

    async def label(value: Any) -> None:
        return None

    async def emit(kind: Any, **data: Any) -> None:
        if kind == "say":
            said.append(str(data.get("text", "")))

    async def preview(b: Any, t: Any) -> Any:
        seen["preview"] += 1
        return await b.run(t.title)

    monkeypatch.setattr(session, "fresh", fresh)
    monkeypatch.setattr(session, "publish_tasks", publish)
    monkeypatch.setattr(session, "label", label)
    monkeypatch.setattr(session, "emit", emit)
    monkeypatch.setattr(session, "paint", lambda: None)
    monkeypatch.setattr(session, "start_capture", lambda *a, **k: None)
    monkeypatch.setattr(session, "refresh_elements", lambda *a, **k: None)
    monkeypatch.setattr(session, "_preview_then_run", preview)
    monkeypatch.setattr(session, "_show_plan", show_plan)
    monkeypatch.setattr(session, "brain", lambda *a, **k: brain)
    monkeypatch.setattr(session, "pill", Pill())
    monkeypatch.setattr(session, "ring", Ring(Frame()))
    monkeypatch.setattr(session, "elements", Store(table if table is not None else table_with("AXButton", "Save")))
    brain.elements = Store(table if table is not None else table_with("AXButton", "Save"))
    brain.ring = Ring(Frame())
    return seen


def test_plan_replays_the_recording_and_does_not_ask_the_planner(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    brain = PlannerBrain()
    seen = wire(session, monkeypatch, brain)
    task = session.tasks.add("save my note")
    asyncio.run(session.plan(brain, task))
    assert brain.lines == ["press #3"], "the saved step ran"
    assert seen["preview"] == 0, "the planner was never asked"
    assert session.tasks.get(task.id).status == "done"


def test_plan_says_so_and_plans_when_the_saved_step_no_longer_matches(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    brain = PlannerBrain()
    seen = wire(session, monkeypatch, brain, ElementTable("t1", 1, 800, 600, {}))
    task = session.tasks.add("save my note")
    asyncio.run(session.plan(brain, task))
    assert seen["preview"] == 1, "the planner took over"
    assert any("no longer match" in line for line in seen["says"]), seen["says"]
    assert json.dumps(seen["says"])  # the sentence reached the client


# -- the steps are shown before a saved skill runs -----------------------------


def test_the_recorded_steps_are_shown_before_the_first_run(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    """A recording is a transcript, so it is shown before the action - once."""
    brain = PlannerBrain()
    seen = wire(session, monkeypatch, brain)
    task = session.tasks.add("save my note")
    asyncio.run(session.plan(brain, task))
    assert seen["shown"], "the saved steps were shown before anything ran"
    steps = seen["shown"][0]
    assert len(steps) == 1, steps
    assert "Save" in steps[0] or "save" in steps[0], steps
    assert brain.lines == ["press #3"], "and then the recording ran"


def test_a_skill_shown_once_is_not_shown_again_in_the_same_session(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    brain = PlannerBrain()
    seen = wire(session, monkeypatch, brain)
    for _ in range(2):
        asyncio.run(session.plan(brain, session.tasks.add("save my note")))
    assert len(seen["shown"]) == 1, "shown once per session, not per run"


def test_a_person_who_does_not_approve_runs_nothing(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    brain = PlannerBrain()
    seen = wire(session, monkeypatch, brain, approve=False)
    task = session.tasks.add("save my note")
    asyncio.run(session.plan(brain, task))
    assert seen["shown"], "the steps were shown"
    assert brain.lines == [], "and nothing ran"
    assert session.tasks.get(task.id).status == "stopped"


# -- the frame each step acts on ------------------------------------------------
#
# A saved skill's second step was recorded against the screen the first one produced.
# Both shipped replay paths (this one and server/routines.py) wait for a frame captured
# after each action. What they do when none arrives is hand the screen to the planner
# rather than stop: stopping would leave the person with nothing, while the planner can
# look again. These two tests are what keeps that property from being inferred.


def two_buttons() -> ElementTable:
    """Save and Close on one screen, which is what a two-step recording needs."""
    return ElementTable(
        table="t1",
        frame_seq=1,
        width=800,
        height=600,
        elements={
            3: {"role": "AXButton", "title": "Save", "x": 10, "y": 10, "w": 40, "h": 20},
            4: {"role": "AXButton", "title": "Close", "x": 60, "y": 10, "w": 40, "h": 20},
        },
    )


def two_clicks() -> Recording:
    return Recording(
        name="save-and-close",
        steps=[
            Step(kind="click", selector=Selector(uia="role=button name=Save")),
            Step(kind="click", selector=Selector(uia="role=button name=Close")),
        ],
    )


def test_every_step_but_the_last_waits_for_a_frame_captured_after_it() -> None:
    brain = Brain(two_buttons())
    attempt = asyncio.run(skillreplay.replay(brain, "save-and-close", two_clicks()))
    assert attempt.result is not None and attempt.result.status == "done", attempt
    assert brain.ring.waits == 1, "one gap between two steps is one wait"
    assert len(brain.lines) == 2, brain.lines


def test_a_screen_that_stops_moving_hands_the_task_to_the_planner_not_to_a_second_click() -> None:
    brain = Brain(table_with("AXButton", "Save"))
    brain.ring.moves = False
    attempt = asyncio.run(skillreplay.replay(brain, "save-and-close", two_clicks()))
    assert attempt.result is None, "a stopped screen is the planner's, not a stop"
    assert len(brain.lines) == 1, f"the second step acted on the same picture: {brain.lines}"
    assert attempt.step is not None, "the planner is handed the step the replay was on"
