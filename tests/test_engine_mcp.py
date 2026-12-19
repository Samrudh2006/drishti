"""What the MCP server exposes, and what it refuses.

The MCP tools are the outside world's way into a running session: another app or
an assistant calls them over stdio or loopback HTTP. Two things matter and both
are testable without a network: what is exposed (names, arguments, what each one
forwards) and what is refused (a weak token, a non-loopback host, an endpoint
file that is stale or malformed).

The vendored copy of this module could not import any more - its `..server` was
ported out from under it - so there was nothing to pin first. These tests were
written against the ported module and checked line by line against the vendored
source, which differs from it in the import line, the server name and the tool
names only.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from drishti.mcp import Bridge, Decision, LocalHTTP, build, run


class Recorder:
    """A stand-in for the session: records what each tool forwards."""

    def __init__(self, value: Any = None) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.value = value
        self.closed = 0

    async def call(self, op: str, **args: Any) -> Any:
        self.calls.append((op, args))
        return self.value if self.value is not None else {}

    async def close(self) -> None:
        self.closed += 1


def tools(**kwargs: Any) -> dict[str, Any]:
    return build(**kwargs)._tool_manager._tools


# ---------------------------------------------------------------- what is exposed


def test_the_tools_are_exposed_under_our_name() -> None:
    assert sorted(tools()) == [
        "drishti_act",
        "drishti_decide",
        "drishti_elements",
        "drishti_observe",
        "drishti_point",
        "drishti_run_task",
        "drishti_set_mode",
        "drishti_stop",
        "drishti_task_status",
        "drishti_tasks",
        "drishti_wait_task",
    ]


def test_every_tool_says_what_it_does() -> None:
    for name, tool in tools().items():
        assert (tool.description or "").strip(), name


def test_the_server_is_named_after_the_product() -> None:
    assert build().name == "drishti"


def test_observe_forwards_nothing_and_answers_with_a_text_and_an_image() -> None:
    import asyncio

    bridge = Recorder({"jpeg": "QUJD", "mode": "dry-run", "frame_seq": 4})
    built = build(bridge)
    content = asyncio.run(built._tool_manager._tools["drishti_observe"].run({}))
    assert bridge.calls == [("observe", {})]
    assert content[0].type == "text"
    assert json.loads(content[0].text) == {"mode": "dry-run", "frame_seq": 4}, "the image is not in the text"
    assert content[1].type == "image" and content[1].mimeType == "image/jpeg"


def test_run_task_forwards_the_mode_and_the_models() -> None:
    import asyncio

    bridge = Recorder({"id": 7})
    built = build(bridge)
    out = asyncio.run(
        built._tool_manager._tools["drishti_run_task"].run(
            {"text": "open the browser", "mode": "guide", "provider": "p:1", "decider": "local"}
        )
    )
    assert out == {"id": 7}
    assert bridge.calls == [
        ("run_task", {"text": "open the browser", "mode": "guide", "provider": "p:1", "decider": "local"})
    ]


def test_act_forwards_the_lines_in_order() -> None:
    import asyncio

    bridge = Recorder(["ok", "ok"])
    built = build(bridge)
    asyncio.run(built._tool_manager._tools["drishti_act"].run({"lines": ["click 1 1", "say hi"]}))
    assert bridge.calls == [("act", {"lines": ["click 1 1", "say hi"]})]


def test_point_turns_one_instruction_into_a_point_line_with_its_quotes_escaped() -> None:
    import asyncio

    bridge = Recorder([])
    built = build(bridge)
    asyncio.run(built._tool_manager._tools["drishti_point"].run({"instruction": 'Click the "Apply" button'}))
    assert bridge.calls == [("act", {"lines": ['point "Click the \\"Apply\\" button"']})]


def test_point_escapes_a_backslash_too() -> None:
    import asyncio

    bridge = Recorder([])
    built = build(bridge)
    asyncio.run(built._tool_manager._tools["drishti_point"].run({"instruction": "open C:\\Users"}))
    assert bridge.calls == [("act", {"lines": ['point "open C:\\\\Users"']})]


def test_decide_forwards_each_question_as_plain_data() -> None:
    import asyncio

    bridge = Recorder([])
    built = build(bridge)
    asyncio.run(
        built._tool_manager._tools["drishti_decide"].run(
            {"questions": [Decision(name="risk", kind="score", instructions="how risky?", levels=5)]}
        )
    )
    op, args = bridge.calls[0]
    assert op == "decide"
    assert args["questions"][0]["name"] == "risk"
    assert args["questions"][0]["levels"] == 5
    assert isinstance(args["questions"][0], dict), "a pydantic model is not handed to the session"


@pytest.mark.parametrize(
    "op, tool, args",
    [
        ("task_status", "drishti_task_status", {"id": 3}),
        ("tasks", "drishti_tasks", {}),
        ("stop", "drishti_stop", {}),
        ("set_mode", "drishti_set_mode", {"mode": "background"}),
    ],
)
def test_the_small_tools_forward_their_arguments(op: str, tool: str, args: dict[str, Any]) -> None:
    import asyncio

    bridge = Recorder({"ok": True})
    asyncio.run(build(bridge)._tool_manager._tools[tool].run(args))
    assert bridge.calls == [(op, args)]


# ------------------------------------------------------------------ what is refused


def test_a_decision_question_keeps_two_to_ten_levels() -> None:
    Decision(name="risk", kind="score", instructions="?", levels=2)
    Decision(name="risk", kind="score", instructions="?", levels=10)
    for bad in (1, 11):
        with pytest.raises(ValueError):
            Decision(name="risk", kind="score", instructions="?", levels=bad)


def test_a_decision_question_must_be_one_of_the_three_kinds() -> None:
    with pytest.raises(ValueError):
        Decision(name="x", kind="essay", instructions="?")


def test_http_without_a_token_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DRISHTI_MCP_TOKEN", raising=False)
    with pytest.raises(ValueError) as caught:
        LocalHTTP("drishti").streamable_http_app()
    assert "DRISHTI_MCP_TOKEN" in str(caught.value)


@pytest.mark.parametrize("token", ["short", "x" * 31, "x" * 32 + " with a space", "é" * 40])
def test_a_weak_token_is_refused(monkeypatch: pytest.MonkeyPatch, token: str) -> None:
    monkeypatch.setenv("DRISHTI_MCP_TOKEN", token)
    with pytest.raises(ValueError):
        LocalHTTP("drishti").streamable_http_app()


def test_a_long_printable_token_is_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DRISHTI_MCP_TOKEN", "a" * 32)
    assert LocalHTTP("drishti").streamable_http_app() is not None


@pytest.mark.parametrize("address", ["0.0.0.0:8766", "192.168.1.4:8766", "example.com:8766"])
def test_http_only_listens_on_loopback(address: str) -> None:
    with pytest.raises(ValueError):
        run(address)


def test_a_missing_endpoint_file_is_no_brain(tmp_path: Path) -> None:
    import asyncio

    assert asyncio.run(Bridge._open_windows(tmp_path / "absent.json")) is None


@pytest.mark.parametrize(
    "content",
    ["not json", json.dumps({"port": "x", "token": "t"}), json.dumps({"port": 1}), json.dumps({"port": 1, "token": 5})],
)
def test_a_malformed_endpoint_file_is_no_brain(tmp_path: Path, content: str) -> None:
    import asyncio

    path = tmp_path / "endpoint.json"
    path.write_text(content, encoding="utf-8")
    assert asyncio.run(Bridge._open_windows(path)) is None


def test_an_endpoint_with_nothing_listening_is_no_brain(tmp_path: Path) -> None:
    """A stale file from a run that has ended: the port is closed."""
    import asyncio

    path = tmp_path / "endpoint.json"
    path.write_text(json.dumps({"port": 1, "token": "t"}), encoding="utf-8")
    assert asyncio.run(Bridge._open_windows(path)) is None
