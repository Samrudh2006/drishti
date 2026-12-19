"""The element table as an MCP read, and what an outside agent may not do with it.

A coding agent driving Drishti's eyes needs the same rows the planner is shown - number,
role, name, box - so it can name a control instead of guessing a pixel. That read presses
nothing, so it is free: no mode change, no confirmation. The action that follows is not
free: `drishti_act` goes through the session's dispatcher and safety gate exactly as the
model's own lines do, and an MCP client cannot raise the mode to drive on its own.

These tests are the wire and the session op; the safety of a line is the gate's own
suite's business, and what is asserted here is that this path reaches it.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from drishti.config import Config
from drishti.mcp import build
from drishti.server.session import Session


class Recorder:
    def __init__(self, value: Any = None) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.value = value

    async def call(self, op: str, **args: Any) -> Any:
        self.calls.append((op, args))
        return self.value if self.value is not None else {}

    async def close(self) -> None:
        return None


def test_the_elements_tool_forwards_the_read_and_answers_with_the_table() -> None:
    payload = {"read": True, "count": 1, "elements": [{"n": 4, "role": "button", "name": "Save"}]}
    bridge = Recorder(payload)
    out = asyncio.run(build(bridge)._tool_manager._tools["drishti_elements"].run({}))
    assert out == payload
    assert bridge.calls == [("elements", {})], "a read forwards no arguments and changes nothing"


class Frame:
    seq = 9
    width = 800
    height = 600


class Ring:
    async def wait_first(self) -> bool:
        return True

    def newest(self) -> Frame:
        return Frame()


@pytest.fixture()
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Session:
    made = Session(Config(provider="fake:demo", decider="fake", data_dir=str(tmp_path)), ws=None)
    made.mode = "background"
    monkeypatch.setattr(made, "ring", Ring())
    monkeypatch.setattr(made, "start_capture", lambda *a, **k: None)
    monkeypatch.setattr(made, "refresh_elements", lambda *a, **k: None)
    made.elements.receive(
        {
            "table": "t1",
            "frame_seq": 9,
            "frame": [800, 600],
            "elements": [
                {"n": 4, "role": "AXButton", "title": "Save", "x": 10, "y": 20, "w": 40, "h": 20},
                {
                    "n": 5,
                    "role": "AXTextField",
                    "title": "Search",
                    "x": 60,
                    "y": 20,
                    "w": 200,
                    "h": 20,
                    "enabled": False,
                },
            ],
        }
    )
    return made


def test_the_session_answers_the_elements_op_with_the_rows_the_model_is_shown(session: Session) -> None:
    answer = asyncio.run(session.call("elements"))
    assert answer["read"] is True and answer["count"] == 2
    assert answer["elements"][0] == {
        "n": 4,
        "role": "button",
        "name": "Save",
        "x": 10,
        "y": 20,
        "w": 40,
        "h": 20,
        "enabled": True,
    }
    assert answer["elements"][1]["enabled"] is False, "a greyed-out control says so"


def test_a_screen_that_could_not_be_read_is_an_honest_empty_answer(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(session, "elements", type("Empty", (), {"for_frame": lambda self, w, h: None})())
    answer = asyncio.run(session.call("elements"))
    assert answer["read"] is False and answer["elements"] == []
    assert "could not be read" in answer["note"]


def test_the_read_changes_no_mode(session: Session) -> None:
    asyncio.run(session.call("elements"))
    assert session.mode == "background"


def test_an_mcp_client_cannot_raise_the_mode_to_drive(session: Session) -> None:
    """Drive needs the app's own consent, and no tool call stands in for it."""
    with pytest.raises(ValueError):
        asyncio.run(session.call("set_mode", mode="drive"))
