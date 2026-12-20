"""Protected targets are refused before any outgoing desktop command."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from drishti import codetool
from drishti.elements import ElementStore
from drishti.engine.gatewire import ClientGate
from drishti.engine.session import SessionOurBrain
from drishti.engine.sink import ClientSink
from tests.test_engine_vendored_parity import Ring
from tests.test_sink_ours import FakeSession


def request(
    line: str, *, app: str = "notepad", focus: dict[str, Any] | None = None, row: dict[str, Any] | None = None
) -> tuple[Any, Any]:
    session: Any = FakeSession(mode="drive")
    session.ring = Ring()
    session.cfg = SimpleNamespace(risk_threshold=1, risk_timeout_s=1, risk_check="mutating", risk_fast_path=True)
    session.state = {"frontmost_app": app}
    if focus is not None:
        session.state["ax_focus"] = focus
    session.held = set()
    session.confirmations = False
    session.platform = "windows"
    session.displays = {1: {}}
    session.elements = ElementStore()
    if row is not None:
        session.elements.receive(
            {
                "table": "controls",
                "frame_seq": 1,
                "frame": [320, 200],
                "elements": [{"n": 3, "x": 2, "y": 2, "w": 20, "h": 20, **row}],
            }
        )
    brain = SessionOurBrain(
        provider=None,
        decider=None,
        ring=session.ring,
        executor=ClientSink(session),
        gate=ClientGate(session, None),
        clock=session.clock,
        elements=session.elements,
        config=SimpleNamespace(done_needs_change=False),
    )
    asyncio.run(brain.raw([line]))
    return session, brain


@pytest.mark.parametrize(
    "app, reason",
    [
        ("WindowsTerminal.exe", "terminal"),
        ("consent.exe", "admin"),
        ("DrishtiSetup.exe", "installer"),
        ("unins000.exe", "uninstaller"),
    ],
)
def test_protected_process_gets_neither_a_pill_nor_a_desktop_command(app: str, reason: str) -> None:
    session, brain = request('type "example"', app=app)
    assert not session.requests
    assert brain.timings[-1].verdict == "deny"
    assert reason in brain.timings[-1].detail


def test_focused_password_flag_blocks_actual_type_command() -> None:
    session, brain = request('type "example"', focus={"role": "edit", "is_password": True})
    assert not session.requests
    assert "credential" in brain.timings[-1].detail


def test_coordinate_click_on_credential_field_does_not_reach_the_client() -> None:
    session, brain = request("click 10 10", row={"role": "edit", "title": "API key"})
    assert not session.requests
    assert "credential" in brain.timings[-1].detail


def test_plain_edit_in_ordinary_app_still_reaches_the_client() -> None:
    session, _ = request('type "example"', focus={"role": "edit", "title": "Search"})
    assert [kind for _, kind, _, _ in session.requests] == ["computer.commands"]


def test_protected_config_alias_cannot_reach_the_file_writer(tmp_path) -> None:
    private = tmp_path / ".drishti"
    private.mkdir()
    config = private / "settings.txt"
    config.write_text("original", encoding="utf-8")
    name = tmp_path / "ordinary.txt"
    try:
        name.symlink_to(config)
    except OSError:
        pytest.skip("this environment cannot create symlinks")
    with pytest.raises(codetool.EditRefused, match="configuration"):
        codetool.apply(codetool.EditRequest(path=name, old="original", new="changed"))
    assert config.read_text(encoding="utf-8") == "original"
