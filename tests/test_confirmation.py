"""A confirmation: who may answer it, and what an unanswered one means."""

from __future__ import annotations

import asyncio

import pytest

from drishti.engine.confirmation import Confirmation


# -- the invariants ------------------------------------------------------------


def test_an_unanswered_question_is_a_no() -> None:
    approved, why = Confirmation(opened_at=10.0).answer(None, now=80.0)
    assert approved is False
    assert "nobody answered" in why and "60 seconds" in why, why


def test_a_yes_is_a_yes() -> None:
    approved, why = Confirmation(opened_at=10.0).answer(
        {"approved": True, "source": "client", "answered_at": 11.0}, now=11.0
    )
    assert approved is True, why
    assert why == "you confirmed it"


def test_the_question_cannot_answer_itself() -> None:
    """Whatever the message says about itself, the asker is not the answerer."""
    approved, why = Confirmation(opened_at=10.0).answer(
        {"approved": True, "source": "brain", "answered_at": 11.0}, now=11.0
    )
    assert approved is False
    assert "cannot answer itself" in why, why


def test_a_client_with_no_screen_answers_no() -> None:
    approved, why = Confirmation(opened_at=10.0, client_has_screen=False).answer(
        {"approved": True, "source": "client", "answered_at": 11.0}, now=11.0
    )
    assert approved is False
    assert "no screen" in why, why


def test_a_key_pressed_before_the_question_opened_is_not_an_answer() -> None:
    """Type-ahead: a person finishing the last sentence must not approve this one."""
    approved, why = Confirmation(opened_at=10.0).answer(
        {"approved": True, "source": "client", "typed_at": 9.4, "answered_at": 10.1}, now=10.1
    )
    assert approved is False
    assert "pressed before I asked" in why, why


def test_a_key_pressed_after_the_question_opened_is_an_answer() -> None:
    approved, why = Confirmation(opened_at=10.0).answer(
        {"approved": True, "source": "client", "typed_at": 10.4, "answered_at": 10.5}, now=10.5
    )
    assert approved is True, why


def test_an_answer_that_arrived_after_the_bound_is_a_no() -> None:
    approved, why = Confirmation(opened_at=10.0).answer(
        {"approved": True, "source": "client", "answered_at": 71.5}, now=71.5
    )
    assert approved is False
    assert "after 60 seconds" in why, why


def test_a_stamp_nobody_can_read_is_not_evidence_of_a_person() -> None:
    approved, why = Confirmation(opened_at=10.0).answer(
        {"approved": True, "source": "client", "typed_at": "soon"}, now=11.0
    )
    assert approved is False
    assert "pressed before I asked" in why, why


def test_an_older_client_that_sends_a_bare_bool_still_works() -> None:
    assert Confirmation(opened_at=10.0).answer(True, now=11.0)[0] is True
    assert Confirmation(opened_at=10.0).answer(False, now=11.0)[0] is False


def test_the_window_is_the_number_the_pill_counts_down() -> None:
    assert Confirmation().window() == 60.0


# -- the gate that uses it -----------------------------------------------------


class Session:
    """Enough of a session for the gate's ask: a clock, a screen, and a reply."""

    def __init__(self, reply: object, *, displays: dict | None = None) -> None:
        self.cmd_id = "c_000000000001"
        self.held: set[str] = set()
        self.state: dict = {}
        self.displays = {0: {"id": 0}} if displays is None else displays
        self.display = 0 if self.displays else None
        self.mode = "drive"
        self.ws = object()
        self.platform = "windows"
        self.confirmations = True
        self.cfg = type(
            "Cfg",
            (),
            {"risk_threshold": 0.6, "risk_timeout_s": 2.5, "risk_check": "mutating", "risk_fast_path": True},
        )()
        self.labels: list[str] = []
        self.asked: dict | None = None
        self._reply = reply
        self.clock = type("Clock", (), {"now": lambda self_: 100.0})()

    async def label(self, value: str) -> None:
        self.labels.append(value)

    async def emit(self, kind: str, **data: object) -> None:
        return None

    async def request(self, key: object, kind: str, timeout: object, **data: object) -> object:
        self.asked = {"kind": kind, "timeout": timeout, **data}
        return self._reply


def gate(session: Session):
    from drishti.engine.gatewire import ClientGate

    return ClientGate(session, decider=None)


def ask(session: Session) -> bool:
    from drishti.engine.commands import parse_line
    from drishti.engine.safety import Verdict

    parsed = parse_line("press shift+forwarddelete")
    assert not isinstance(parsed, str)
    return asyncio.run(gate(session).ask(parsed, Verdict("confirm", "this deletes something")))


def test_the_gate_takes_a_real_yes() -> None:
    session = Session({"approved": True, "source": "client", "answered_at": 100.0})
    assert ask(session) is True
    assert session.asked is not None and session.asked["timeout"] == 60.0


def test_the_gate_refuses_an_answer_from_its_own_side() -> None:
    session = Session({"approved": True, "source": "brain", "answered_at": 100.0})
    assert ask(session) is False


def test_the_gate_refuses_a_yes_from_a_client_with_no_screen() -> None:
    session = Session({"approved": True, "source": "client", "answered_at": 100.0}, displays={})
    session.display = None
    assert ask(session) is False


def test_the_gate_refuses_when_nothing_came_back() -> None:
    assert ask(Session(None)) is False


# -- the client's own read of the answer ---------------------------------------


def make_client(on_confirm):  # type: ignore[no-untyped-def]
    from drishti.client.app import Client as App

    client = App("ws://127.0.0.1:1/ws", on_confirm=on_confirm, dispatcher=object())  # type: ignore[arg-type]
    return client


def test_a_prompt_nobody_answers_returns_no_inside_its_own_bound() -> None:
    """The bound is on the read itself, not only on the wait above it."""
    from drishti.client.app import Client as App

    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def never(asked):  # type: ignore[no-untyped-def]
        started.set()
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return True

    client = App("ws://127.0.0.1:1/ws", on_confirm=never, dispatcher=object())  # type: ignore[arg-type]

    async def run() -> bool:
        return await client._answered({"countdown_s": 0.05})

    assert asyncio.run(run()) is False
    assert started.is_set()
    # The pending read was cancelled rather than left holding the next question's keys.
    assert cancelled.is_set()


def test_a_synchronous_prompt_still_answers() -> None:
    from drishti.client.app import Client as App

    client = App("ws://127.0.0.1:1/ws", on_confirm=lambda asked: True, dispatcher=object())  # type: ignore[arg-type]
    assert asyncio.run(client._answered({"countdown_s": 5})) is True


def test_no_prompt_means_no() -> None:
    from drishti.client.app import Client as App

    client = App("ws://127.0.0.1:1/ws", on_confirm=None, dispatcher=object())  # type: ignore[arg-type]
    assert asyncio.run(client._answered({"countdown_s": 5})) is False


@pytest.mark.parametrize("window", [None, "", "soon", 0, -1])
def test_a_question_without_a_usable_countdown_uses_the_floor(window: object) -> None:
    from drishti.client.app import CONFIRM_ANSWER_S, Client as App

    seen: list[dict] = []

    def asked(question: dict) -> bool:
        seen.append(question)
        return True

    client = App("ws://127.0.0.1:1/ws", on_confirm=asked, dispatcher=object())  # type: ignore[arg-type]
    assert asyncio.run(client._answered({"countdown_s": window})) is True
    assert CONFIRM_ANSWER_S == 60.0


def test_live_gate_cannot_skip_a_required_pill_when_confirmations_are_off() -> None:
    from drishti.engine.commands import Command
    from drishti.engine.safety import Verdict

    # Exercise the final decision, without sending input or using a real desktop.
    session = Session(False)
    session.confirmations = False
    command = Command("click", {"x": 1, "y": 1}, "click 1 1")
    result = asyncio.run(gate(session).finalize(command, Verdict("confirm", "required by policy")))
    assert session.asked is not None and session.asked["kind"] == "confirm.request"
    assert result.action == "deny"


def test_live_gate_records_an_eligible_preference_approval(tmp_path) -> None:
    from drishti.engine.commands import Command
    from drishti.decide.base import Answer
    from drishti.engine.tasks import TaskStore

    session = Session(False)
    session.confirmations = False
    path = tmp_path / "task-history.json"
    session.tasks = TaskStore(path)
    command = Command("el_press", {"el": 3, "element": {"role": "AXTextField", "title": "Search"}}, "press #3")
    class MediumRisk:
        async def decide(self, questions, *, text, images):
            return [Answer("risk", "score", score=2)]  # 2 of 4, or 0.5

    built = gate(session)
    built.fast_path = False  # make the otherwise safe focus path go through the score
    built.threshold = 0.3
    built.decider = MediumRisk()
    result = asyncio.run(built.check(command))
    assert result.action == "allow" and session.asked is None
    assert TaskStore(path).history == [
        ("auto_approval", "confirmation skipped by the local confirmations-off preference", None)
    ]
    assert result.fast  # do not fall back to raw click


def test_a_session_without_a_socket_never_waits_for_a_confirmation() -> None:
    session = Session(True)
    session.ws = None
    assert not ask(session)
    assert session.asked is None


@pytest.mark.parametrize("change", ["same", "moved", "renamed", "disabled", "focus", "replacement", "gone"])
def test_wire_yes_rechecks_the_named_control(change: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from dataclasses import replace

    from drishti.engine import confirmtarget
    from drishti.engine.controlguard import Control

    target = confirmtarget.Target(Control(0, "edit", "Scratch pad", (1, 2, 3, 4), True, "window"), (1,), (5,))
    after = {
        "same": target,
        "moved": replace(target, control=replace(target.control, bounds=(5, 6, 3, 4))),
        "renamed": replace(target, control=replace(target.control, name="Another edit")),
        "disabled": replace(target, control=replace(target.control, enabled=False)),
        "focus": replace(target, focus_id=(10,)),
        "replacement": replace(target, runtime_id=(99,)),
        "gone": None,
    }[change]
    reads = iter([target, after])

    async def read(point: tuple[int, int] | None) -> confirmtarget.Target | None:
        assert point is None
        return next(reads)

    monkeypatch.setattr(confirmtarget, "read_target", read)
    # A bound client answers with the reading of the input that produced the yes; a
    # bare "approved" is a prompt that was shown, which is not an answer (`answered`).
    session = Session(
        {
            "approved": True,
            "source": "client",
            "answered_at": 100.0,
            "evidence": {
                "how": "click",
                "attested": True,
                "at": 100.0,
                "shown_at": 99.0,
                "point": [5, 5],
                "inside": True,
                "window": "q",
            },
        }
    )
    session.capabilities = {confirmtarget.CAPABILITY}
    session.same_machine = True
    assert ask(session) is (change == "same")
    assert session.asked is not None
    assert session.asked["line"] == "press shift+forwarddelete"
    assert session.asked["binding"] == target.binding(None)
    assert "Scratch pad" in session.asked["summary"]
