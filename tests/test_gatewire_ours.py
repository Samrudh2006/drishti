"""Parity: our gate against the vendored one, on the keys a client reports.

The interesting cases are the ones where a key is down in one place and not the
other: that is where `press delete` becomes a confirmation instead of an action.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from drishti.engine.gatewire import ClientGate, reported_keys
from drishti.engine.commands import Command
from drishti.engine.safety import MODIFIER_KEYS, SafetyGate, Verdict
from drishti.server.dispatch import WireGate


class FakeSession:
    def __init__(self, *, state: dict[str, Any] | None = None, mode: str = "background") -> None:
        self.cfg = SimpleNamespace(risk_threshold=0.6, risk_timeout_s=2.5, risk_check="off", risk_fast_path=True)
        self.state = state if state is not None else {}
        self.mode = mode
        self.held: set[str] = set()
        self.cmd_id = "c_000000000021"
        self.platform = "windows"
        self.confirmations = True
        self.emitted: list[tuple[str, dict[str, Any]]] = []
        self.labels: list[str] = []
        self.requests: list[tuple[str, str, int, dict[str, Any]]] = []
        self.reply: Any = True

    async def emit(self, kind: str, **data: Any) -> None:
        self.emitted.append((kind, data))

    async def label(self, text: str) -> None:
        self.labels.append(text)

    async def request(self, key: str, kind: str, timeout: int, **payload: Any) -> Any:
        self.requests.append((key, kind, timeout, payload))
        return self.reply


def build(both: bool, session: FakeSession) -> tuple[Any, FakeSession]:
    cls = ClientGate if both else WireGate
    return cls(session, None), session


STATES = [
    {},
    {"held": []},
    {"held": ["cmd"]},
    {"held": ["mouse_left"]},
    {"held": ["cmd", "shift"]},
    {"held": "cmd"},  # not a list: unreadable
    {"held": [1, 2]},  # not names: unreadable
    {"held": None},
]


@pytest.mark.parametrize("state", STATES)
def test_the_reported_keys_match(state: dict[str, Any]) -> None:
    ours = reported_keys(state)
    theirs = build(False, FakeSession(state=state))[0].reported_held()
    assert ours == theirs


@pytest.mark.parametrize("state", STATES)
def test_held_keys_and_the_mouse_agree(state: dict[str, Any]) -> None:
    for extra in (set(), {"control"}, {"mouse"}, {"control", "mouse"}):
        our_gate, _ = build(True, FakeSession(state=state))
        their_gate, _ = build(False, FakeSession(state=state))
        our_gate.held = set(extra)
        their_gate.held = set(extra)
        assert our_gate.held_keys() == their_gate.held_keys()
        assert our_gate.held_keys({"shift"}) == their_gate.held_keys({"shift"})
        assert our_gate.mouse_held() == their_gate.mouse_held()
        assert our_gate.mouse_held({"mouse"}) == their_gate.mouse_held({"mouse"})


def test_an_unreadable_report_counts_as_every_modifier_held() -> None:
    gate, _ = build(True, FakeSession(state={"held": "cmd"}))
    assert gate.held_keys() == MODIFIER_KEYS


def test_the_confirmation_round_trip_matches() -> None:
    cmd = Command(verb="click", args={"x": 10, "y": 20}, raw="click 10 20")
    verdict = Verdict("confirm", 'target is button "Delete"', risk=0.8)
    for approved in (True, False):
        ours, our_session = build(True, FakeSession())
        theirs, their_session = build(False, FakeSession())
        our_session.reply = approved
        their_session.reply = approved
        our_answer = asyncio.run(ours.ask(cmd, verdict))
        their_answer = asyncio.run(theirs.ask(cmd, verdict))
        assert our_answer == their_answer
        assert our_session.labels == their_session.labels
        # The confirm id is a fresh uuid on each side; everything else is compared.
        shape = [(kind, t, {a: b for a, b in p.items() if a != "confirm_id"}) for _, kind, t, p in our_session.requests]
        theirs_shape = [
            (kind, t, {a: b for a, b in p.items() if a != "confirm_id"}) for _, kind, t, p in their_session.requests
        ]
        assert shape == theirs_shape


def test_a_held_key_is_named_in_the_question() -> None:
    cmd = Command(verb="press", args={"keys": ["delete"]}, raw="press delete")
    verdict = Verdict("confirm", "deletes: cmd+delete", risk=0.9)
    ours, our_session = build(True, FakeSession())
    ours.held = {"cmd"}
    asyncio.run(ours.ask(cmd, verdict))
    assert "(held: cmd)" in our_session.requests[0][3]["summary"]


def test_the_finished_event_matches() -> None:
    cmd = Command(verb="click", args={"x": 1, "y": 2}, raw="click 1 2")
    for verdict in (Verdict("allow", "nothing risky", risk=0.1), Verdict("deny", "deletes: cmd+delete", risk=0.9)):
        ours, our_session = build(True, FakeSession())
        theirs, their_session = build(False, FakeSession())
        asyncio.run(ours.finalize(cmd, verdict))
        asyncio.run(theirs.finalize(cmd, verdict))
        assert our_session.emitted == their_session.emitted


def test_our_gate_is_a_safety_gate() -> None:
    gate, _ = build(True, FakeSession())
    assert isinstance(gate, SafetyGate)


def test_the_session_builds_our_gate_by_default_and_the_vendored_one_when_named(monkeypatch: pytest.MonkeyPatch) -> None:
    from drishti.engine.select import gate_class
    from drishti.server.dispatch import WireGate as VendoredGate

    monkeypatch.delenv("DRISHTI_ENGINE", raising=False)
    assert gate_class() is ClientGate, "the default is ours now"
    assert gate_class("vendored") is VendoredGate
    assert gate_class("ours") is ClientGate
    assert gate_class("nonsense") is VendoredGate
