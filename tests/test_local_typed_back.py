"""A line typed by this process is read back off the screen, like a client's is.

Local input is posted by the brain itself, so no client ever reports what the field
holds. Nothing read it, which left every locally typed line sent-and-unverified: honest
but empty. This is the probe that fills it - the focused control's value through UI
Automation - and the rule that a field which cannot be read is silence, not a failure.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from drishti.engine import sink as sink_module
from drishti.structure import uia_win


class Control:
    def __init__(self, value: str | None = None, *, raises: bool = False) -> None:
        self._value = value
        self._raises = raises

    def GetValuePattern(self) -> Any:
        if self._raises:
            raise RuntimeError("no value pattern")
        return SimpleNamespace(Value=self._value)


class Auto:
    def __init__(self, control: Any) -> None:
        self.control = control

    def GetFocusedControl(self) -> Any:
        return self.control


# -- the probe ----------------------------------------------------------------


def test_the_focused_controls_value_is_read() -> None:
    assert uia_win.focused_value(Auto(Control("the code 4471"))) == "the code 4471"


def test_no_focused_control_is_silence_not_an_empty_field() -> None:
    assert uia_win.focused_value(Auto(None)) is None


def test_a_control_with_no_value_pattern_is_silence() -> None:
    assert uia_win.focused_value(Auto(Control(raises=True))) is None


def test_a_machine_with_no_uia_is_silence(monkeypatch: pytest.MonkeyPatch) -> None:
    def unavailable(self: Any) -> Any:
        raise uia_win.UiaUnavailable("uiautomation is not available here")

    monkeypatch.setattr(uia_win.UiaReader, "auto", unavailable)
    assert uia_win.focused_value() is None


# -- the bounded wait ---------------------------------------------------------


def test_the_read_waits_for_the_field_to_catch_up(monkeypatch: pytest.MonkeyPatch) -> None:
    """One read straight after posting returns the old contents and would fail a good line."""
    monkeypatch.setattr(sink_module, "TYPED_BACK_WAIT_S", 0.5)
    seen = iter(["", "", "the code 4471"])
    monkeypatch.setattr(uia_win, "focused_value", lambda auto=None: next(seen, "the code 4471"))
    assert asyncio.run(sink_module._read_typed_back("the code 4471")) == "the code 4471"


def test_a_field_that_never_shows_the_text_answers_with_what_it_does_hold(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sink_module, "TYPED_BACK_WAIT_S", 0.12)
    monkeypatch.setattr(uia_win, "focused_value", lambda auto=None: "the code 447")
    assert asyncio.run(sink_module._read_typed_back("the code 4471")) == "the code 447"


def test_a_field_that_could_not_be_read_at_all_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sink_module, "TYPED_BACK_WAIT_S", 0.12)
    monkeypatch.setattr(uia_win, "focused_value", lambda auto=None: None)
    assert asyncio.run(sink_module._read_typed_back("the code 4471")) is None


# -- the lane -----------------------------------------------------------------


def test_a_locally_typed_line_carries_the_field_back(monkeypatch: pytest.MonkeyPatch) -> None:
    """The sink reads the field after posting, so the adapter can judge the line."""
    from drishti.act.executor import ExecResult
    from drishti.engine.commands import parse_line

    async def posted(self: Any, cmd: Any, frame: Any = None) -> Any:
        return ExecResult(command=cmd)

    monkeypatch.setattr("drishti.act.executor.Executor.execute", posted)
    monkeypatch.setattr(sink_module, "TYPED_BACK_WAIT_S", 0.12)
    monkeypatch.setattr(uia_win, "focused_value", lambda auto=None: "the code 4471")
    from drishti.clock import SessionClock

    session = SimpleNamespace(
        mode="drive", local=True, cmd_id=1, sent_cmd_id=None, last_scroll=None, clock=SessionClock()
    )
    cmd = parse_line('type "the code 4471"')
    assert not isinstance(cmd, str), cmd
    result = asyncio.run(sink_module.ClientSink(session).execute(cmd, None))
    assert result.shown == "the code 4471", "a local typing line reached the engine with nothing read back"
