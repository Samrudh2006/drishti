"""The scripted checker and live focus use different authorization paths."""

from __future__ import annotations

import argparse
import asyncio
from typing import Any

import pytest

from drishti.cli import _scripted_no_confirm
from drishti.client.app import Client
from drishti.client.dispatch import Dispatcher
from drishti.config import Config
from drishti.engine import confirmtarget
from drishti.engine.commands import Command
from drishti.engine.controlguard import Control
from drishti.engine.gatewire import ClientGate
from drishti.engine.safety import Verdict
from drishti.server.dispatch import WireGate
from drishti.server.session import Session
from tests.test_confirmation_composition import ReplySocket
from tests.test_server_session_protocol import Ws


def type_line() -> Command:
    return Command("type", {"text": "drishti click check"}, 'type "drishti click check"')


@pytest.mark.parametrize("engine", ["ours", "vendored"])
def test_no_confirm_is_only_for_the_fixed_background_planner(engine: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DRISHTI_ENGINE", engine)
    args = argparse.Namespace(no_confirm=True, host="127.0.0.1")
    cfg = Config(provider="fake:", decider="local")
    ws = Ws()
    ws.remote_address = ("127.0.0.1", 10001)
    session = Session(cfg, ws=ws, scripted_no_confirm=_scripted_no_confirm(args, cfg))
    session.target_app = "Notepad"
    session.cmd_id = "c_000000000042"
    session.mode = "background"
    session.platform = "windows"
    session.capabilities = {confirmtarget.UNAVAILABLE}
    session.displays = {1: {}}

    async def check() -> None:
        # The checker starts a fixed planner and uses this scope in both Windows jobs.
        planned = session.brain(planning=True).gate
        expected = await planned.check(type_line())
        assert expected.action == "allow" and "fixed local script" in expected.reason
        denial = await planned.finalize(type_line(), Verdict("deny", "hard policy denial"))
        assert denial.action == "deny"
        direct = session.brain(planning=False).gate
        denied = await direct.check(type_line())
        assert denied.action == "deny" and "no interactive confirmation window" in denied.reason
        session.same_machine = False
        assert not session.brain(planning=True).gate.scripted_no_confirm
        assert not ws.of_kind("confirm.request")
        await session.close()

    asyncio.run(check())
    with pytest.raises(ValueError, match="fixed fake:"):
        _scripted_no_confirm(args, Config(provider="openrouter:live"))


@pytest.mark.parametrize("gate_cls", [ClientGate, WireGate])
@pytest.mark.parametrize("condition", ["no-display", "unattended"])
def test_unknown_focus_no_responder_fails_in_one_step(
    gate_cls: type, condition: str, capsys: pytest.CaptureFixture[str]
) -> None:
    from tests.test_confirmation import Session as GateSession

    headless = GateSession(None)
    if condition == "no-display":
        headless.displays = {}
        headless.display = None
    else:
        headless.capabilities = {confirmtarget.UNAVAILABLE}
    gate = gate_cls(headless, decider=None)

    async def refused_without_wait() -> Any:
        return await asyncio.wait_for(gate.check(type_line()), 0.25)

    denied = asyncio.run(refused_without_wait())
    assert denied.action == "deny" and headless.asked is None
    issue = (
        "The client has no display to show the confirmation."
        if condition == "no-display"
        else "The client has no interactive confirmation window."
    )
    assert denied.reason == f"The focused element is unknown. {issue} Nothing was done."
    assert f"confirmation not shown: {issue}" in capsys.readouterr().err


@pytest.mark.parametrize("replacement", [False, True])
def test_reported_windows_edit_allows_unprompted_type_only_while_it_still_matches(
    replacement: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dataclasses import replace

    from drishti.client import win_input
    from tests.test_confirmation import Session as GateSession

    actor_items: list[dict[str, Any]] = []

    class Actor:
        def run(self, item: dict[str, Any]) -> dict[str, str]:
            actor_items.append(item)
            return {"did": "typed"}

    target = confirmtarget.Target(Control(0, "edit", "Scratch", (10, 10, 70, 40), True, "w"), (1,), (2,), editable=True)
    live = target

    async def read_target(point: tuple[int, int] | None) -> confirmtarget.Target:
        assert point is None
        return live

    monkeypatch.setattr(win_input, "foreground_app", lambda: "notepad")
    monkeypatch.setattr(confirmtarget, "read_target", read_target)
    client = Client("ws://127.0.0.1:1/v1/session", mode="drive", dispatcher=Dispatcher(actor=Actor(), mode="drive"))
    client.report_windows_focus = True
    client._ws = socket = ReplySocket()
    session = GateSession(None)

    async def scenario() -> None:
        nonlocal live
        await client.state(force=True)
        quoted = socket.events[0]
        assert quoted["type"] == "client.state" and quoted["data"]["frontmost_app"] == "notepad"
        focus = quoted["data"]["ax_focus"]
        assert focus["role"] == "edit" and focus["title"] == "Scratch" and "value" not in focus
        cmd = type_line()
        verdict = await ClientGate(session, decider=None).check(cmd, targets=[focus])
        assert verdict.action == "allow" and session.asked is None
        assert cmd.args["_native_focus_id"] == focus["native_focus_id"]
        if replacement:
            live = replace(target, runtime_id=(9,))
        await client._carry({"cmd_id": "c_000000000001", "line": cmd.raw, "native_focus_id": focus["native_focus_id"]})
        result = socket.events[-1]["data"]["results"][0]
        assert result["ok"] is (not replacement)
        if replacement:
            assert "focused text field changed" in result["error"]
        else:
            assert actor_items == [{"line": cmd.raw, "mode": "drive", "preserve_focus": True}]

    asyncio.run(scenario())
