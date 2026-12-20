"""Our engine with a session's hooks: the app in front, the target, and the stop."""

from __future__ import annotations

import asyncio
from typing import Any


from drishti.engine.session import SessionOurBrain

from drishti.engine.safety import SafetyGate  # noqa: E402
from drishti.killswitch import KillSwitch  # noqa: E402
from drishti.engine.tasks import TaskStore  # noqa: E402

from tests.test_engine_vendored_parity import Provider, Ring, Sink  # noqa: E402
from drishti.clock import SessionClock  # noqa: E402


class FakeSession:
    """The bits of a live session the hooks read."""

    def __init__(self, *, frontmost: str | None = "Notepad", target: str | None = None, stopped: bool = False) -> None:
        self.state: dict[str, object] = {}
        if frontmost is not None:
            self.state["frontmost_app"] = frontmost
        self.target_app = target
        self.stopped = stopped
        self.cmd_id = ""
        self.serial = 0


class WireSinkLike(Sink):
    """A sink that belongs to a session, like the real one."""

    def __init__(self, session: FakeSession) -> None:
        super().__init__()
        self.s = session
        self.stopping = lambda: session.stopped


def published_control() -> Any:
    """The control table a client publishes for the 320x200 frames this fixture builds.

    A coordinate click is only an unnamed click when nothing is published under the point;
    with a table that covers the point the gate has something to answer for, so `click 10
    20` lands on a named control and the line posts. Six tests below are about command ids,
    retries and overlay aiming, and they need a click that is not a blind one to test those
    at all - the blind-click rule has its own test, `test_a_click_with_nothing_published_asks
    _exactly_once`, so that the rule stays visible in this file instead of being stepped
    around by the fixture.
    """
    from drishti.elements import ElementStore, parse_table

    store = ElementStore()
    store.put(
        parse_table(
            {
                "table": "t1",
                "frame_seq": 3,
                "frame": [320, 200],
                "elements": [
                    {"n": 1, "role": "AXButton", "name": "OK", "x": 0, "y": 0, "w": 40, "h": 40},
                ],
            }
        )
    )
    return store


def brain(
    turns: list[list[str]],
    session: FakeSession | None = None,
    *,
    control: bool = True,
    gate: SafetyGate | None = None,
) -> tuple[SessionOurBrain, WireSinkLike]:
    session = session or FakeSession()
    sink = WireSinkLike(session)
    built = SessionOurBrain(
        provider=Provider(turns),
        decider=None,
        ring=Ring(),
        executor=sink,
        gate=gate if gate is not None else SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        config=type(
            "Config",
            (),
            {
                "max_turns": 3,
                "replan_min_area": 0.004,
                "dry_run": False,
                # the two model-call bounds, as the real Config declares them
                "model_call_timeout_s": 30.0,
                "model_first_token_s": 20.0,
            },
        )(),
        printer=lambda message: None,
    )
    if control:
        built.elements = published_control()
    return built, sink


def run(built: SessionOurBrain, task: str = "do it") -> object:
    return asyncio.run(built.run(task))


# -- the hooks --------------------------------------------------------------


def test_the_app_in_front_comes_from_the_clients_report() -> None:
    built, _ = brain([], FakeSession(frontmost="Chrome"))
    assert built.frontmost_app() == "Chrome"


def test_no_report_means_no_app_rather_than_a_guess() -> None:
    built, _ = brain([], FakeSession(frontmost=None))
    assert built.frontmost_app() is None


def test_the_target_app_wins_over_the_app_in_front() -> None:
    built, _ = brain([], FakeSession(frontmost="Chrome", target="Excel"))
    assert built.notes_app() == "Excel"
    built, _ = brain([], FakeSession(frontmost="Chrome", target=None))
    assert built.notes_app() == "Chrome"


def test_a_stop_stops_the_next_line() -> None:
    session = FakeSession()
    built, sink = brain([["click 10 20", "click 30 40"]], session)
    session.stopped = True
    result = run(built)
    assert sink.seen == []
    assert result.status in ("stuck", "stopped", "max_turns")


def test_a_stop_set_during_the_run_stops_it() -> None:
    built, sink = brain([["click 10 20"], ["click 30 40"]])
    built.stop("the user pressed stop")
    run(built)
    assert sink.seen == []
    assert built.stopping()


# -- the wire ---------------------------------------------------------------


def test_every_line_posted_carries_a_command_id_on_the_session() -> None:
    session = FakeSession()
    built, sink = brain([["click 10 20", 'done "ok"']], session)
    run(built)
    assert sink.seen == ["click 10 20"]
    assert session.cmd_id == "c_000000000001"


def test_ids_increase_across_the_turn() -> None:
    session = FakeSession()
    built, _ = brain([["click 10 20", "press ctrl+s", 'done "ok"']], session)
    run(built)
    assert session.cmd_id == "c_000000000002"


def test_a_refused_line_is_not_posted_and_the_reason_survives() -> None:
    session = FakeSession()
    built, sink = brain([["click #99", 'done "ok"']], session)
    built.elements = {12: {"id": 12, "role": "button", "name": "Send"}}
    result = run(built)
    assert sink.seen == [], "an element the turn was not shown is never sent"
    # Nothing was sent and so nothing was checked, which is its own ending now:
    # a run whose lines all went out unverified ends "unverified" rather than
    # being counted as done or reported as a failure the client never made.
    assert result.status in ("unverified", "stuck", "done", "max_turns", "error")


def test_the_recording_field_exists_for_a_session_that_keeps_one() -> None:
    built, _ = brain([])
    assert built.recording is None
    built.recording = ["step"]
    assert built.recording == ["step"]


# -- the two client-visible refusals ---------------------------------------


def test_guide_mode_refuses_an_acting_line_before_the_client_sees_it() -> None:
    session = FakeSession()
    session.mode = "guide"  # type: ignore[attr-defined]
    built, sink = brain([["click 10 20", 'done "shown"']], session)
    result = run(built)
    assert sink.seen == []
    assert result.status in ("stuck", "done")


def test_a_click_with_nothing_published_asks_exactly_once(capsys: Any) -> None:
    """The blind-click rule, in the file the fixture above would otherwise hide it from.

    With no table published, `click 10 20` presses a control nobody has read, so the gate
    asks - once, and the line does not post. The fixture publishes a control for the six
    tests that need a click to post; this test is the evidence that publishing it was a
    choice rather than a property of the setup.
    """
    built, sink = brain([["click 10 20", 'done "ok"']], control=False)
    run(built)
    out = capsys.readouterr().out
    refused = [
        line
        for line in out.splitlines()
        if "sink returned for 'click 10 20'" in line and "nothing here says what is under that point" in line
    ]
    assert len(refused) == 1, out
    assert sink.seen == []


def test_a_normal_session_sends_the_same_line() -> None:
    session = FakeSession()
    session.mode = "act"  # type: ignore[attr-defined]
    built, sink = brain([["click 10 20", 'done "ok"']], session)
    run(built)
    assert sink.seen == ["click 10 20"]


def test_a_drawing_past_the_limit_is_refused_and_the_turn_stops() -> None:
    session = FakeSession()
    session.mode = "act"  # type: ignore[attr-defined]
    built, sink = brain([[f"drag {n} 2 3 4" for n in range(20)]], session)
    built.strokes = __import__("drishti.engine.policy", fromlist=["StrokeBudget"]).StrokeBudget(max_strokes=2)
    run(built)
    assert len(sink.seen) == 2, sink.seen


# -- per-line stop and recover ---------------------------------------------


class RefusingSink(WireSinkLike):
    """A client that refuses the first attempt at a line, and can say why."""

    def __init__(self, session: FakeSession, error: str) -> None:
        super().__init__(session)
        self.error = error
        self.attempts = 0

    async def execute(self, cmd, frame=None):  # type: ignore[no-untyped-def]
        from drishti.act.executor import ExecResult

        self.attempts += 1
        if self.attempts == 1:
            return ExecResult(cmd, error=self.error)
        return ExecResult(cmd)


def brain_with_sink(turns: list[list[str]], sink: WireSinkLike) -> SessionOurBrain:
    from drishti.clock import SessionClock
    from drishti.engine.safety import SafetyGate
    from drishti.killswitch import KillSwitch
    from drishti.engine.tasks import TaskStore

    from tests.test_engine_vendored_parity import BrainConfig, Provider, Ring

    built = SessionOurBrain(
        provider=Provider(turns),
        decider=None,
        ring=Ring(),
        executor=sink,
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        # A still screen: the change check would refuse the done this test needs.
        config=BrainConfig(
            dry_run=False, max_turns=2, early_done_threshold=None, done_needs_change=False
        ),
        printer=lambda message: None,
    )
    built.elements = published_control()
    return built


def test_a_stale_target_is_retried_once_and_then_succeeds() -> None:
    session = FakeSession()
    sink = RefusingSink(session, "stale_target")
    built = brain_with_sink([["click 10 20", 'done "ok"']], sink)
    result = run(built)
    assert sink.attempts == 2, "the line was retried exactly once"
    assert result.status in ("done", "max_turns", "stuck")


def test_an_error_that_cannot_land_again_stops_with_the_clients_words() -> None:
    session = FakeSession()
    sink = RefusingSink(session, "refused_by_gate")
    built = brain_with_sink([["click 10 20", 'done "ok"']], sink)
    result = run(built)
    assert sink.attempts == 1, "no retry for a refusal that cannot land"
    assert result.status != "done"


# -- aiming before acting ---------------------------------------------------


def test_the_overlay_is_aimed_at_the_target_before_the_line_runs() -> None:
    from drishti.engine.flight import Flight
    from drishti.structure.elements import Rect

    session = FakeSession()
    built, sink = brain([["click 10 20", 'done "ok"']], session)
    aimed: list[tuple[Rect, int]] = []
    built.flight = Flight(aim=lambda rect, ms: aimed.append((rect, ms)))
    run(built)
    assert aimed, "the marker was sent"
    assert sink.seen == ["click 10 20"]


def test_an_element_line_is_aimed_at_its_rectangle_and_then_sent() -> None:
    """The element is both pointed at and acted on, and the two agree on which one."""
    from drishti.engine.flight import Flight
    from drishti.structure.elements import Element, Rect

    session = FakeSession()
    built, sink = brain([["click #12", 'done "ok"']], session)
    built.elements = {12: Element(eid="12", role="button", name="Send", rect=Rect(10, 20, 30, 40))}
    aimed: list[tuple[Rect, int]] = []
    built.flight = Flight(aim=lambda rect, ms: aimed.append((rect, ms)))
    run(built)
    assert aimed and aimed[0][0] == Rect(10, 20, 30, 40)
    assert sink.seen == ["click #12"]


def test_the_safety_gate_is_asked_before_a_line_is_posted() -> None:
    """Our engine must never post a line without the gate having been asked."""

    class Denying:
        def __init__(self) -> None:
            self.asked: list[str] = []

        async def check(self, command, frame, **evidence):  # type: ignore[no-untyped-def]
            from drishti.engine.safety import Verdict

            self.asked.append(command.raw)
            return Verdict("deny", "deletes: cmd+delete", risk=0.9)

    session = FakeSession()
    built, sink = brain([["press cmd+delete"]], session)
    denying = Denying()
    built.gate = denying
    result = run(built)
    assert denying.asked == ["press cmd+delete"], "the gate was never asked"
    assert sink.seen == [], "a denied line was posted"
    assert result.status in ("stuck", "error")


def test_a_gate_that_allows_lets_the_line_through() -> None:
    class Allowing:
        async def check(self, command, frame, **evidence):  # type: ignore[no-untyped-def]
            from drishti.engine.safety import Verdict

            return Verdict("allow", "nothing risky", risk=0.1)

    built, sink = brain([["click 10 20"]], FakeSession())
    built.gate = Allowing()
    run(built)
    assert sink.seen, "an allowed line was not posted"


def test_a_window_in_front_keeps_a_document_shaped_request_on_the_screen(monkeypatch) -> None:
    """The chain tonight was about: the client's report decides the lane.

    With a window in front, "type release notes" is something the person is looking
    at, not a file to write. Without one, it is a file. This is the seam between the
    field the client sends and the verb that chooses, and it is what the frontmost
    report is for.
    """
    built, _sink = brain([["say done"]], FakeSession(frontmost="notepad"))
    assert built.frontmost_app() == "notepad"
    assert asyncio.run(built.direct_artifact("type release notes, first draft")) is None


def test_with_no_window_reported_a_type_request_never_reaches_the_file_builder(monkeypatch) -> None:
    """The verb decides the lane, window or no window.

    "type release notes, first draft" reads like a document to write, but its verb is
    `type`, which goes to the screen. With nothing in front there is no window to type
    into, and the person is told exactly that - the file builder is never asked to
    turn it into a document instead. An earlier version of this test asserted the
    opposite, from before the verb decided the lane.
    """
    from drishti import deliver

    asked: list[str] = []

    def route(task: str) -> str:
        asked.append(task)
        return "artifact"

    monkeypatch.setattr(deliver, "route", route)
    built, _sink = brain([["say done"]], FakeSession(frontmost=None))
    assert built.frontmost_app() is None
    assert asyncio.run(built.direct_artifact("type release notes, first draft")) is None
    assert asked == []


def test_a_making_request_with_no_window_still_builds() -> None:
    """The verb rule does not mean nothing document-shaped reaches the builder.

    A request whose verb is `write`/`make`/`create` is a document, window or no
    window, and the router still sends it to the artifact lane.
    """
    from drishti import deliver

    for instruction in (
        "write a report about the quarter",
        "make a deck about our roadmap",
        "create a document summarising the meeting",
    ):
        assert deliver.route(instruction) == "artifact", instruction


def test_a_typing_request_has_no_document_capability() -> None:
    """The verb rule lives in one place: capability() reads it too.

    A document noun in a typing request ("type release notes, first draft") used to
    win and give the line an "md" capability, which is how a typing request could
    still end up as a file.
    """
    from drishti import deliver

    assert deliver.capability("type release notes, first draft") is None


def test_the_focused_element_the_client_reported_reaches_the_gate() -> None:
    """A `type` that names no element goes where the focus is, so the gate needs it.

    Without this the gate has no evidence about a plain `type` and asks the user to
    confirm safe typing into the box he is already looking at.
    """
    built, _sink = brain([["say done"]], FakeSession(frontmost="notepad"))
    built.executor.s.state["ax_focus"] = {"role": "textfield", "title": "Search"}
    focus = built.client_focus()
    assert focus == {"role": "textfield", "title": "Search"}


def test_no_report_means_no_focus_rather_than_a_guess() -> None:
    built, _sink = brain([["say done"]], FakeSession(frontmost=None))
    assert built.client_focus() is None
    built.executor.s.state["ax_focus"] = {"role": "", "title": "Search"}
    assert built.client_focus() is None  # a role is the minimum a report must carry


def test_safe_typing_into_the_reported_field_does_not_ask() -> None:
    """The whole point: the gate consumes the focus evidence instead of asking."""
    from drishti.engine.commands import Command

    built, _sink = brain([["say done"]], FakeSession(frontmost="notepad"))
    built.executor.s.state["ax_focus"] = {"role": "textfield", "title": "Search"}
    line = Command(verb="type", args={"text": "jev"}, raw='type "jev"')
    frame = built.ring.newest()
    assert built._gate(line, frame) is None
    # The evidence is what changes the question: the decider now sees what the line
    # types into. Before this it saw a bare `type "jev"` and had no way to tell a
    # search box from a Delete button, which is why it asked.
    seen: list[str] = []

    class Recorder:
        name = "recorder"
        text_only = False

        async def decide(self, questions: list, text: str = "", images: list | None = None) -> list:
            seen.append(text)
            return [type("A", (), {"name": questions[0].name, "score": 0})()]

    built.gate.decider = Recorder()
    built.gate.levels = 5
    asyncio.run(built.gate.check(line, frame, targets=[{"role": "textfield", "title": "Search"}]))
    assert seen and "Search" in seen[-1]
    asyncio.run(built.gate.check(line, frame, targets=[]))
    assert "Search" not in seen[-1]
