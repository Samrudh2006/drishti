"""The default engine must carry AX-only gate decisions to the actual wire."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from drishti.decide.base import Answer
from drishti.elements import ElementStore
from drishti.engine.gatewire import ClientGate
from drishti.engine.session import SessionOurBrain
from drishti.engine.sink import ClientSink
from drishti.engine.tasks import TaskStore
from tests.test_engine_vendored_parity import Ring
from tests.test_sink_ours import FakeSession


def test_preference_approval_reaches_the_client_as_ax_only(tmp_path: Path) -> None:
    class MediumRisk:
        async def decide(self, questions: Any, *, text: str, images: Any) -> list[Answer]:
            return [Answer("risk", "score", score=2)]

    session: Any = FakeSession(mode="drive")
    session.ring = Ring()
    session.cfg = SimpleNamespace(risk_threshold=0.3, risk_timeout_s=1, risk_check="mutating", risk_fast_path=False)
    history_path = tmp_path / "audit.json"
    session.tasks = TaskStore(history_path)
    session.state = {}
    session.held = set()
    session.confirmations = False
    session.platform = "windows"
    session.elements = ElementStore()
    session.elements.receive({
        "table": "controls", "frame_seq": 1, "frame": [320, 200],
        "elements": [{"n": 3, "role": "AXTextField", "title": "Search", "x": 2, "y": 2, "w": 20, "h": 20}],
    })
    gate = ClientGate(session, MediumRisk())
    brain = SessionOurBrain(
        provider=None, decider=None, ring=session.ring, executor=ClientSink(session),
        gate=gate, clock=session.clock, elements=session.elements,
    )
    asyncio.run(brain.raw(["press #3"]))
    sent = [data["cmds"][0] for _, kind, _, data in session.requests if kind == "computer.commands"]
    assert len(sent) == 1
    assert sent[0]["element"] == {"role": "AXTextField", "title": "Search", "x": 2, "y": 2, "w": 20, "h": 20, "table": "controls", "n": 3}
    assert sent[0].get("ax_only") is True  # prohibit a coordinate fallback in the client
    assert sent[0]["line"] == "focus #3"  # older peers that ignore the flag still only focus
    assert [kind for _, kind, _, _ in session.requests] == ["computer.commands"]
    assert TaskStore(history_path).history[-1][0] == "auto_approval"


@pytest.mark.parametrize("audit_store", ["missing", "memory"])
def test_nonpersistent_audit_cannot_skip_the_pill(monkeypatch: pytest.MonkeyPatch, audit_store: str) -> None:
    from drishti.engine import confirmtarget
    from drishti.engine.controlguard import Control

    async def read_target(point: tuple[int, int] | None) -> confirmtarget.Target:
        assert point == (12, 12)
        return confirmtarget.Target(Control(0, "textfield", "Search", (2, 2, 20, 20), True, "win"), (1,), (2,))

    monkeypatch.setattr(confirmtarget, "read_target", read_target)

    class MediumRisk:
        async def decide(self, questions: Any, *, text: str, images: Any) -> list[Answer]:
            return [Answer("risk", "score", score=2)]

    class CheckWire(FakeSession):
        async def request(self, key: str, kind: str, timeout: int, **payload: Any) -> Any:
            self.requests.append((key, kind, timeout, payload))
            return False

    session: Any = CheckWire(mode="drive")
    session.ws = object()
    session.same_machine = True
    session.capabilities = {confirmtarget.CAPABILITY}
    session.ring = Ring()
    session.cfg = SimpleNamespace(risk_threshold=0.3, risk_timeout_s=1, risk_check="mutating", risk_fast_path=False)
    if audit_store == "memory":
        session.tasks = TaskStore(":memory:")
    session.state = {}
    session.held = set()
    session.confirmations = False
    session.platform = "windows"
    session.displays = {1: {}}
    session.elements = ElementStore()
    session.elements.receive({
        "table": "controls", "frame_seq": 1, "frame": [320, 200],
        "elements": [{"n": 3, "role": "AXTextField", "title": "Search", "x": 2, "y": 2, "w": 20, "h": 20}],
    })
    brain = SessionOurBrain(
        provider=None, decider=None, ring=session.ring, executor=ClientSink(session),
        gate=ClientGate(session, MediumRisk()), clock=session.clock, elements=session.elements,
    )
    asyncio.run(brain.raw(["press #3"]))
    assert [kind for _, kind, _, _ in session.requests] == ["confirm.request"]
    assert "could not save an audit record" in session.requests[0][3]["summary"]
    assert audit_store == "missing" or not session.tasks.history
