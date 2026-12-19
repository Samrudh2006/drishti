"""Which path a person's task takes, and whether that path starts capture.

A task the user starts goes Session.start -> plan -> the brain's loop. A request
from an MCP client or the CLI goes Session.call. Only one of those two started the
capture loop, and the brain's first act in a run is to wait for a frame, so the
other one could never get a picture - and said so in a sentence about a permission
from a different platform.

These tests are about who starts capture, not about pixels: the backend is a fake
and no screen is read.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from drishti.config import Config
from drishti.server.session import Session


class FakeBackend:
    name = "fake"

    def grab(self, display: Any, max_edge: int) -> Image.Image:
        return Image.new("RGB", (32, 24), (10, 200, 10))


class FakeWs:
    """A client is attached: this is not a local session."""

    async def send(self, payload: str) -> None:
        return None


@pytest.fixture()
def session(tmp_path: Path) -> Session:
    cfg = Config(provider="fake:demo", decider="fake", data_dir=str(tmp_path))
    s = Session(cfg, ws=FakeWs())
    s.platform = "windows"
    return s


@pytest.fixture()
def fake_capture(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Capture that never touches a screen, and records that it was started."""
    started: list[str] = []
    backends = pytest.importorskip("drishti.capture.backends")
    displays = pytest.importorskip("drishti.capture.displays")

    def make_backend(*args: Any, **kwargs: Any) -> Any:
        started.append("backend")
        return FakeBackend()

    monkeypatch.setattr(backends, "make_backend", make_backend)
    monkeypatch.setattr(displays, "pick_display", lambda *a, **k: type("D", (), {"display_id": 1})())
    return started


def test_a_windows_session_with_a_client_has_to_capture_itself(session: Session) -> None:
    """The rule this file is about: with a client attached and no client frames,
    the brain is the only thing that can photograph the desktop."""
    assert session.local is False
    assert session.client_frames == 0
    assert session.should_capture("run_task") is True


def test_a_task_the_user_starts_starts_capture(
    session: Session, fake_capture: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The fix: start() starts capture before the plan runs.

    The plan is stubbed out, so this test is only about the path into it.
    """

    planned: list[str] = []

    async def plan(b: Any, t: Any, routine: Any = None) -> Any:
        planned.append(t.title)
        return None

    monkeypatch.setattr(session, "plan", plan)

    async def go() -> None:
        # Not an instant command and not a routine: this text goes to the model.
        await session.start("check the report and then click the Save button")
        await asyncio.sleep(0)
        if session.job is not None:
            await asyncio.gather(session.job, return_exceptions=True)

    asyncio.run(go())
    assert planned, "the task reached the plan, so this is the task path and not an instant command"
    assert session.capture is not None, "a task has to be able to see the screen"
    # The capture thread is this test's own: the session fixture never closes a session,
    # so a capture started here would outlive the test and the thread audit would count
    # it. Stopping it is what the session does when it is finished with the screen.
    session.capture.stop()
    assert fake_capture == ["backend"]
