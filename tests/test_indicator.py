"""The listening indicator follows the engine's state, window or no window."""

from __future__ import annotations

from drishti.indicator import Indicator, IndicatorState, build


def test_it_starts_idle() -> None:
    indicator = Indicator()
    assert indicator.state.state == "idle"
    assert indicator.state.label == "ready"


def test_engine_events_map_to_states() -> None:
    indicator = Indicator()
    assert indicator.feed("client.state", state="listening").state == "listening"
    assert indicator.feed("input.audio.end", text="open chrome").state == "thinking"
    assert indicator.feed("computer.commands").state == "acting"
    assert indicator.feed("task.updated", status="done").state == "idle"
    assert indicator.feed("error", text="model down").state == "error"


def test_an_unknown_event_changes_nothing() -> None:
    indicator = Indicator()
    indicator.feed("client.state", state="listening")
    assert indicator.feed("something.else").state == "listening"


def test_an_unrecognised_client_state_falls_back_to_idle() -> None:
    indicator = Indicator()
    assert indicator.feed("client.state", state="banana").state == "idle"


def test_a_bad_internal_state_is_reported_as_an_error_not_crashed() -> None:
    indicator = Indicator()
    state = indicator._set("banana")
    assert state.state == "error"
    assert "banana" in state.detail


def test_detail_is_shown_and_truncated() -> None:
    indicator = Indicator()
    state = indicator.feed("input.audio.end", text="x" * 200)
    assert state.detail.endswith("x")
    assert len(state.detail) <= 60


def test_a_change_notifies_once() -> None:
    seen: list[IndicatorState] = []
    indicator = Indicator(on_change=seen.append)
    indicator.feed("client.state", state="listening")
    indicator.feed("client.state", state="listening")
    assert len(seen) == 1
    indicator.feed("client.state", state="thinking")
    assert len(seen) == 2


def test_history_keeps_what_it_showed() -> None:
    indicator = Indicator()
    indicator.feed("client.state", state="listening")
    indicator.feed("client.state", state="thinking")
    assert indicator.history[0] == ("idle", "")
    assert indicator.state.history is indicator.history


def test_headless_build_does_not_raise(capsys) -> None:
    indicator = build(gui=False)
    indicator.feed("client.state", state="listening")
    assert indicator.state.state == "listening"


def test_the_face_line_is_asked_for_and_not_printed_by_default(capsys) -> None:
    """An installed client has no console, so a face line lands in the middle of the
    trouble sentence a person reads. It is worth one only when the run has a log file."""
    quiet = build(gui=False)
    quiet.feed("client.state", state="listening")
    assert capsys.readouterr().err == ""

    asked = build(gui=False, notes=True)
    asked.feed("client.state", state="listening")
    assert "listening" in capsys.readouterr().err
