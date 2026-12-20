"""One command per line: reject pipe-joined commands, keep pipes inside quotes."""

from __future__ import annotations

from drishti.brain import prompt as prompt_mod
from drishti.engine.commands import Command, Rejected, parse_line


def test_compact_prompt_uses_concrete_press_example_and_forbids_pipes() -> None:
    p = prompt_mod.compact_system_prompt(platform="windows")
    assert "press KEY" not in p
    assert "press enter" in p
    assert "pipe" in p.lower()


def test_parse_line_rejects_pipe_joined_commands() -> None:
    res = parse_line('click 509 470 | type "hello"')
    assert isinstance(res, Rejected), f"expected Rejected for pipe-joined line, got {res!r}"


def test_parse_line_allows_pipe_inside_quoted_text() -> None:
    res = parse_line('type "a | b"')
    assert isinstance(res, Command), f"pipe inside quotes should parse as Command, got {res!r}"
    assert res.verb == "type"
