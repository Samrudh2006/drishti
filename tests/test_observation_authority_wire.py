"""A screen planner cannot grant permission to its own desktop command."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from drishti.brain.loop import BrainConfig
from drishti.decide.base import Answer
from drishti.elements import ElementStore
from drishti.engine import confirmtarget
from drishti.engine.controlguard import Control
from drishti.engine.gatewire import ClientGate
from drishti.engine.session import SessionOurBrain
from drishti.engine.sink import ClientSink
from drishti.engine.tasks import TaskStore
from tests.test_engine_vendored_parity import Provider, Ring
from tests.test_sink_ours import FakeSession


class CaptureSession(FakeSession):
    def __init__(self, approved: bool) -> None:
        super().__init__(mode="drive")
        self.approved = approved
        self.ws = object()
        self.capabilities = {confirmtarget.CAPABILITY}
        self.same_machine = True
        self.ring = Ring()
        self.cfg = SimpleNamespace(risk_threshold=1, risk_timeout_s=1, risk_check="mutating", risk_fast_path=True)
        self.tasks = TaskStore()
        self.state: dict[str, Any] = {"frontmost_app": "Sample Window\nSample data"}
        self.held: set[str] = set()
        self.confirmations = False
        self.platform = "windows"
        self.displays = {1: {}}
        self.target_app = None

    async def request(self, key, kind, timeout, **payload):
        self.requests.append((key, kind, timeout, payload))
        if kind == "confirm.request":
            assert not any(event[1] == "computer.commands" for event in self.requests)
            if not self.approved:
                # What a client that answered itself looks like on the wire: a verdict
                # and nothing behind it. It is not an answer, and this is the half of the
                # test that proves so.
                return {"approved": False, "source": "client", "answered_at": self.clock.now()}
            # A press the pill's window reports: a hardware click inside the button the
            # question drew, after it was painted, on this question. `engine/answered.py`
            # is what decides it is an answer - not the session being told to approve.
            asked = str(payload.get("confirm_id", key))
            return {
                "approved": True,
                "source": "client",
                "answered_at": self.clock.now(),
                "confirm_id": asked,
                "evidence": {
                    "how": "click",
                    "attested": True,
                    "at": float(self.clock.now()),
                    "shown_at": 0.0,
                    "point": [15, 15],
                    "inside": True,
                    "window": asked,
                },
            }
        return {"ok": True, "at": self.clock.now()}


@pytest.fixture(autouse=True)
def readable_desktop(monkeypatch: pytest.MonkeyPatch) -> None:
    async def read_target(point: tuple[int, int] | None) -> confirmtarget.Target:
        assert point in (None, (15, 15))
        role, name = ("edit", "Scratch pad") if point is None else ("button", "Purchase")
        return confirmtarget.Target(Control(0, role, name, (10, 10, 20, 20), True, "window"), (1,), (2,))

    monkeypatch.setattr(confirmtarget, "read_target", read_target)


class CaptureProvider(Provider):
    prompt: list[str]

    def stream(self, messages, **kwargs):
        self.prompt = [message.content for message in messages]
        return super().stream(messages, **kwargs)


def build(session: CaptureSession, provider: Provider, risk: Any = None) -> SessionOurBrain:
    return SessionOurBrain(
        provider=provider, decider=None, ring=session.ring, executor=ClientSink(session),
        gate=ClientGate(session, risk), clock=session.clock,
        config=BrainConfig(done_needs_change=False, direct_tools=False, max_turns=1),
    )


@pytest.mark.parametrize("approved", [False, True])
def test_screen_based_effect_cannot_reach_wire_before_the_pill(approved: bool) -> None:
    session = CaptureSession(approved)
    provider = CaptureProvider([["click 15 15", 'done "checked"']])
    class HighRisk:
        async def decide(self, questions: Any, *, text: str, images: Any) -> list[Answer]:
            return [Answer("risk", "score", score=3)]  # 0.75, below configurable threshold 1

    asyncio.run(build(session, provider, HighRisk()).run("Inspect the sample panel"))
    kinds = [req[1] for req in session.requests]
    assert kinds == (["confirm.request", "computer.commands"] if approved else ["confirm.request"])
    assert "hard to undo" in session.requests[0][3]["summary"]


def test_observation_and_window_title_are_labelled_in_provider_request() -> None:
    session = CaptureSession(False)
    provider = CaptureProvider([['say "checked"', 'done "checked"']])
    asyncio.run(build(session, provider).run("Read the sample panel"))
    prompt = "\n".join(provider.prompt)
    assert "screenshots and any text visible in them" in prompt
    assert 'Untrusted data (window title): "Sample Window\\nSample data"' in prompt
    assert "Sample Window\nSample data" not in prompt


def test_clipboard_paste_asks_even_on_the_direct_lane() -> None:
    session = CaptureSession(False)
    asyncio.run(build(session, CaptureProvider([])).raw(["press ctrl+v"]))
    assert [kind for _, kind, _, _ in session.requests] == ["confirm.request"]
    assert "clipboard text" in session.requests[0][3]["summary"]


def test_known_purchase_target_never_reaches_wire_on_a_low_score() -> None:
    session = CaptureSession(False)
    provider = CaptureProvider([["click 15 15", 'done "checked"']])
    calls = []

    class LowRisk:
        async def decide(self, questions: Any, *, text: str, images: Any) -> list[Answer]:
            calls.append(text)
            return [Answer("risk", "score", score=0)]

    planner = build(session, provider, LowRisk())
    planner.elements = ElementStore()
    planner.elements.receive({
        "table": "controls", "frame_seq": 1, "frame": [320, 200],
        "elements": [{"n": 1, "role": "AXButton", "title": "Purchase", "x": 10, "y": 10, "w": 20, "h": 20}],
    })
    asyncio.run(planner.run("Inspect the sample panel"))
    assert [kind for _, kind, _, _ in session.requests] == ["confirm.request"]
    assert "lasting change" in session.requests[0][3]["summary"]
    assert not calls  # descriptive app text can add a floor; a model score cannot lower it
