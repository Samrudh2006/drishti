"""The harness actor: what it carries out, and what it refuses to pretend."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from drishti.actor import DesktopActor, Unsupported
from drishti.client.dispatch import desktop_actor


class Recorder(DesktopActor):
    """A Windows actor whose OS calls are recorded instead of made."""

    def __init__(self) -> None:
        super().__init__(platform="win32")
        self.calls: list[tuple[str, Any]] = []

    def _open(self, target: str) -> None:
        self.calls.append(("open", target))

    def _type(self, text: str) -> int:
        self.calls.append(("type", text))
        return len(text)

    def _point(self, x: int, y: int) -> None:
        self.calls.append(("point", (x, y)))

    def _click(self) -> None:
        self.calls.append(("click", None))


def test_it_opens_an_app() -> None:
    actor = Recorder()
    done = actor.run({"line": 'open "Notepad"'})
    assert actor.calls == [("open", "Notepad")]
    assert "open Notepad" in str(done)


def test_it_types_the_text() -> None:
    actor = Recorder()
    done = actor.run({"line": 'type "hello"'})
    assert actor.calls == [("type", "hello")]
    assert "typed 5 chars" in str(done)


def test_it_moves_and_clicks() -> None:
    actor = Recorder()
    actor.run({"line": "move 320 200"})
    actor.run({"line": "click 320 200"})
    assert actor.calls == [("point", (320, 200)), ("point", (320, 200)), ("click", None)]


@pytest.mark.parametrize("line", ["scroll 0 0 0 100", "press cmd+a", "say hello", 'done "x"'])
def test_it_refuses_what_it_does_not_carry_out(line: str) -> None:
    actor = Recorder()
    with pytest.raises(Unsupported):
        actor.run({"line": line})
    assert actor.calls == []


def test_a_point_it_cannot_read_is_refused() -> None:
    actor = Recorder()
    with pytest.raises(Unsupported, match="needs a point"):
        actor.run({"line": "click nowhere"})


def test_it_does_not_exist_off_windows() -> None:
    assert desktop_actor("linux") is None
    with pytest.raises(RuntimeError, match="real Windows desktop"):
        DesktopActor(platform="linux")


def test_the_harness_reports_a_refusal_instead_of_success() -> None:
    """A command the actor will not carry out must come back as a refusal."""
    from drishti.harness import Harness

    sent: list[dict[str, Any]] = []

    class Capture(Recorder):
        pass

    harness = Harness("ws://127.0.0.1:1/v1/session", mode="background", actor=Capture())

    async def capture(kind: str, data: dict[str, Any]) -> None:
        sent.append({"type": kind, "data": data})

    harness.send = capture  # type: ignore[method-assign]
    asyncio.run(harness._answer({"cmd_id": "c_1", "line": "scroll 0 0 0 100", "mode": "background"}))
    assert sent[0]["data"]["results"][0]["ok"] is False
    assert "Unsupported" in sent[0]["data"]["results"][0]["observed"]["error"]

    sent.clear()
    asyncio.run(harness._answer({"cmd_id": "c_2", "line": 'type "hi"', "mode": "background"}))
    assert sent[0]["data"]["results"][0]["ok"] is True
    assert sent[0]["data"]["results"][0]["observed"]["did"].startswith("typed 2 chars")


def test_a_dry_run_command_is_never_carried_out() -> None:
    from drishti.harness import Harness

    actor = Recorder()
    sent: list[dict[str, Any]] = []
    harness = Harness("ws://127.0.0.1:1/v1/session", mode="dry-run", actor=actor)

    async def capture(kind: str, data: dict[str, Any]) -> None:
        sent.append({"type": kind, "data": data})

    harness.send = capture  # type: ignore[method-assign]
    asyncio.run(harness._answer({"cmd_id": "c_3", "line": 'type "hi"', "mode": "dry-run"}))
    assert actor.calls == []
    assert sent[0]["data"]["results"][0]["ok"] is True


def test_the_plan_file_is_the_script_the_brain_reads(tmp_path: Path) -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "windows_engine_session", Path(__file__).resolve().parents[1] / "scripts" / "ci" / "windows_engine_session.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for scenario in ("typing", "searching", "drafting", "failure"):
        path = module.write_plan(tmp_path, scenario)
        text = path.read_text(encoding="utf-8")
        assert "open" in text
        assert "done" in text
        assert text == module.SCENARIOS[scenario]["plan"]


def test_the_input_struct_is_the_size_windows_checks() -> None:
    """SendInput drops every event when cbSize is not exactly sizeof(INPUT).

    A struct without the union is 32 bytes on a 64-bit build; Windows wants 40.
    That mismatch is silent, which is how a run can open a window and type
    nothing at all.
    """
    import ctypes

    from drishti.actor import INPUT

    expected = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
    assert ctypes.sizeof(INPUT) == expected


def test_typing_that_did_not_land_is_a_refusal() -> None:
    """An empty box is a failure, and it is caught here rather than in a picture."""

    class Deaf(Recorder):
        def read_text(self) -> str | None:
            return ""

    from drishti.actor import WindowsRefused

    with pytest.raises(WindowsRefused, match="window shows"):
        Deaf().run({"line": 'type "hello"'})


def test_typing_that_landed_says_what_the_window_holds() -> None:
    class Heard(Recorder):
        def read_text(self) -> str | None:
            return "hello"

    done = Heard().run({"line": 'type "hello"'})
    assert done["text"] == "hello"


def test_the_harness_answers_a_confirmation() -> None:
    """A real client shows the question and the user answers; the stand-in answers,
    so a run that needs a confirmation does not sit there until it times out."""
    from drishti.harness import Harness

    sent: list[dict[str, Any]] = []
    harness = Harness("ws://127.0.0.1:1/v1/session", mode="background")

    async def capture(kind: str, data: dict[str, Any]) -> None:
        sent.append({"type": kind, "data": data})

    harness.send = capture  # type: ignore[method-assign]
    asyncio.run(harness._handle({"type": "confirm.request", "data": {"confirm_id": "k1", "summary": "type a draft"}}))
    assert sent == [{"type": "confirm.reply", "data": {"confirm_id": "k1", "approved": True}}]


def test_a_browser_installed_but_not_on_path_is_found_where_windows_puts_it(monkeypatch) -> None:
    """The runner has Edge and cannot start it by name: the bare fallback dies."""
    import os

    from drishti import actor

    wanted = os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe")
    monkeypatch.setattr(actor.os.path, "isfile", lambda path: path == wanted)
    assert actor.resolve_executable("msedge.exe") == wanted
    assert actor.resolve_executable("chrome.exe") == "chrome.exe"


def test_a_browser_that_is_nowhere_is_reported_as_missing(monkeypatch) -> None:
    from drishti import actor

    monkeypatch.setattr(actor.os.path, "isfile", lambda path: False)
    assert actor.resolve_executable("msedge.exe") == "msedge.exe"


def test_a_browser_gets_longer_to_show_its_window_than_an_editor() -> None:
    """Three seconds fits Notepad and not a cold browser, which is what the runner saw."""
    from drishti.actor import BROWSER_WINDOW_WAIT_S, DesktopActor, WINDOW_WAIT_S

    wait = DesktopActor.window_wait
    assert wait(None, r"C:\Program Files\Google\Chrome\Application\chrome.exe") == BROWSER_WINDOW_WAIT_S  # type: ignore[arg-type]
    assert wait(None, r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe") == BROWSER_WINDOW_WAIT_S  # type: ignore[arg-type]
    assert wait(None, "notepad.exe") == WINDOW_WAIT_S  # type: ignore[arg-type]
    assert BROWSER_WINDOW_WAIT_S > WINDOW_WAIT_S


def test_the_window_verdict_asks_again_before_it_is_given() -> None:
    """The report must not read the title before the retry it was told about.

    The launch says "no window yet; it is looked for again before the crop", so a
    report that reads the title first and fails on it is judging the window at the
    moment the actor already said it would look again.
    """
    from pathlib import Path

    source = Path(__file__).resolve().parents[1] / "scripts/ci/windows_engine_session.py"
    text = source.read_text(encoding="utf-8")
    verdict = text.index('seen["window"] = getattr(actor, "title", "")')
    refresh = text.index("refresh_window", 0)
    assert refresh < verdict, "the window is judged before it is looked for again"
