"""Which screen the brain photographs, and who wins when two sources exist."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from drishti.server.session import Session


def session(*, local: bool, platform: str | None, client_frames: int = 0, capture: Any = None) -> Any:
    """A session with only the three things the rule reads set."""
    one = SimpleNamespace(local=local, platform=platform, client_frames=client_frames, capture=capture)
    one.should_capture = Session.should_capture.__get__(one)  # type: ignore[attr-defined]
    return one


def test_a_local_session_captures_its_own_desktop() -> None:
    one = session(local=True, platform=None)
    assert one.should_capture("run_task") is True


def test_a_windows_session_with_a_client_attached_captures_too() -> None:
    """His laptop: the exe connects back to a brain on the same machine."""
    one = session(local=False, platform="windows")
    assert one.should_capture("run_task") is True
    assert one.should_capture("observe") is True


def test_a_non_windows_session_with_a_client_does_not() -> None:
    """A hosted brain cannot photograph somebody else's desktop."""
    one = session(local=False, platform="macos")
    assert one.should_capture("run_task") is False


def test_a_client_frame_ends_the_brains_capture() -> None:
    """A client that sends its own frames owns the picture from then on."""
    one = session(local=False, platform="windows", client_frames=1)
    assert one.should_capture("run_task") is False


def test_only_the_acting_operations_ask_for_a_capture() -> None:
    one = session(local=True, platform="windows")
    for op in ("tasks", "status", "say", "stop"):
        assert one.should_capture(op) is False, op


def test_a_running_capture_is_not_started_twice() -> None:
    one = session(local=True, platform="windows", capture=object())
    assert one.should_capture("run_task") is False
