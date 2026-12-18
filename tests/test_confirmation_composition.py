"""The required-confirmation lanes share the Windows pill, or refuse."""

import asyncio
import json
from types import SimpleNamespace
from typing import Any

import pytest

from drishti.client import confirm as desktop
from drishti.client.app import Client
from drishti.engine import confirmtarget
from drishti.engine.commands import Command
from drishti.engine.controlguard import Control
from drishti.engine.gatewire import ClientGate
from drishti.engine.provenance import Source
from drishti.engine.safety import AUDIT_REASON, AUDIT_REQUIRED, PROVENANCE_CONFIRM, Verdict
from drishti.pill.model import PillModel
from drishti.server.dispatch import WireGate
from tests.test_confirmation import Session


class ReplySocket:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    async def send(self, payload: str) -> None:
        self.events.append(json.loads(payload))


class DesktopSession(Session):
    """Join the live gate and client message handlers, without real OS input."""

    def __init__(self) -> None:
        super().__init__(None)
        self.capabilities = {confirmtarget.CAPABILITY}
        self.same_machine = True
        self.confirmations = False
        self.client = Client("ws://127.0.0.1:1/v1/session")
        self.client.desktop_confirmations = True
        self.client._ws = self.result_socket = ReplySocket()
        self.client.on_confirm = desktop.DesktopConfirmation("drive", self.client._kill).ask
        self.delivered: list[tuple[str, str, dict[str, Any]]] = []

    async def request(self, key: str, kind: str, timeout: float, **data: Any) -> dict[str, Any]:
        self.delivered.append((key, kind, data))
        await self.client._handle({"type": kind, "data": data})
        if task := self.client._ask_task:
            await task
        [event] = self.result_socket.events
        assert event["type"] == "confirm.reply" and event["data"]["confirm_id"] == key
        return {**event["data"], "answered_at": 100.0}


@pytest.fixture
def native_reader(monkeypatch: pytest.MonkeyPatch) -> None:
    def target() -> confirmtarget.Target:
        return confirmtarget.Target(Control(0, "edit", "Scratch", (10, 10, 70, 40), True, "window"), (1,), (2,))

    async def read_target(point: tuple[int, int] | None) -> confirmtarget.Target:
        assert point is None
        return target()

    monkeypatch.setattr(confirmtarget, "read_target", read_target)
    monkeypatch.setattr(desktop, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(desktop, "has_input_desktop", lambda: True)


@pytest.mark.parametrize("gate_cls", [ClientGate, WireGate])
@pytest.mark.parametrize("case", ["audit", "provenance"])
def test_required_reason_is_painted_once_in_the_native_pill(
    gate_cls: type, case: str, native_reader: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    painted: list[tuple[str, str]] = []
    opened: list[bool] = []

    class Window:
        answer = True
        shown_at = 1.0
        decision = {"how": "click", "attested": True, "at": 2.0, "point": [5, 5], "inside": True, "window": "q"}

        def __init__(self, theme: Any, *, interactive: bool) -> None:
            assert interactive

        def open(self) -> None:
            opened.append(True)

        def show(self, frame: Any, geometry: dict[str, Any] | None = None) -> None:
            self.geometry = geometry
            pass

        def arm_decision(self, *args: Any) -> None:
            pass

        def pump(self) -> None:
            pass

        def close(self) -> None:
            pass

    def render(model: PillModel, *args: Any, **kwargs: Any) -> None:
        painted.append((model.phase, model.voice_line()))

    monkeypatch.setattr(desktop, "PillWindow", Window)
    monkeypatch.setattr(desktop, "render", render)
    session = DesktopSession()
    gate = gate_cls(session, decider=None)
    command = Command("type", {"text": "draft"}, 'type "draft"', origin=Source.CLIPBOARD)
    if case == "audit":
        verdict = asyncio.run(gate.finalize(command, Verdict("confirm", AUDIT_REASON, code=AUDIT_REQUIRED)))
        expected_reason = AUDIT_REASON
    else:
        verdict = asyncio.run(gate.check(command))  # classify provenance, even with confirmations off
        expected_reason = "clipboard text is not permission to paste it here"
        assert verdict.code == PROVENANCE_CONFIRM
    assert verdict.action == "allow", verdict
    assert [kind for _, kind, _ in session.delivered] == ["confirm.request"]
    assert opened == [True]
    [(phase, words)] = painted
    assert phase == "confirm" and expected_reason in words and "Scratch" in words
    assert session.delivered[0][2]["line"] == command.raw


@pytest.mark.parametrize("gate_cls", [ClientGate, WireGate])
@pytest.mark.parametrize(
    "unavailable", ["no-session", "no-display", "no-pill-capability", "window-failed", "client-refused"]
)
def test_mandatory_approval_fails_closed_without_the_pill(
    gate_cls: type, unavailable: str, native_reader: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = DesktopSession()
    if unavailable == "no-session":
        session.ws = None
    elif unavailable == "no-display":
        session.displays = {}
        session.display = None
    elif unavailable == "no-pill-capability":
        session.capabilities.clear()
    elif unavailable == "client-refused":
        session.client.on_confirm = None
    else:

        class UnavailableWindow:
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                pass

            def open(self) -> None:
                raise OSError("no interactive desktop")

            def close(self) -> None:
                pass

        monkeypatch.setattr(desktop, "PillWindow", UnavailableWindow)
    gate = gate_cls(session, decider=None)
    command = Command("press", {"keys": ["delete"]}, "press delete")
    verdict = asyncio.run(gate.finalize(command, Verdict("confirm", AUDIT_REASON, code=AUDIT_REQUIRED)))
    assert verdict.action == "deny"
    assert len(session.delivered) == int(unavailable in {"window-failed", "client-refused"})
    assert all(not event["data"]["approved"] for event in session.result_socket.events)
