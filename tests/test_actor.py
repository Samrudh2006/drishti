"""The harness actor: what it carries out, and what it refuses to pretend."""

from __future__ import annotations

import asyncio
import ctypes
import ntpath
import time
from pathlib import Path
from typing import Any

import pytest

from drishti.actor import DesktopActor, Unsupported
from drishti.client.dispatch import desktop_actor


class Recorder(DesktopActor):
    """A Windows actor whose OS calls are recorded instead of made.

    Everything that posts input ends at one of two calls - `_send_mouse` and
    `_send_keys` - so recording those two records every verb, including the ones
    built out of others: a drag is points and two mouse events, a chord is four key
    events, and none of them needs a Windows desktop to be checked.
    """

    def __init__(self) -> None:
        super().__init__(platform="win32")
        self.calls: list[tuple[str, Any]] = []

    def _open(self, target: str) -> None:
        self.calls.append(("open", target))

    def _type(self, text: str, *, preserve_focus: bool = False) -> int:
        self.calls.append(("type", text))
        return len(text)

    def _point(self, x: int, y: int) -> None:
        self.calls.append(("point", (x, y)))

    def _send_mouse(self, records: list[Any]) -> None:
        # mouseData is a DWORD and a wheel delta is signed, so it is read back the
        # way Windows reads it: -360 arrives as 4294966936 in the field.
        self.calls.append(
            ("mouse", [(int(r.u.mi.dwFlags), ctypes.c_int32(int(r.u.mi.mouseData)).value) for r in records])
        )

    def _send_keys(self, records: list[Any]) -> None:
        self.calls.append(("keys", [(int(r.u.ki.wVk), int(r.u.ki.dwFlags)) for r in records]))

    def events(self, kind: str) -> list[Any]:
        return [payload for name, payload in self.calls if name == kind]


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
    assert actor.calls == [
        ("point", (320, 200)),
        ("point", (320, 200)),
        ("mouse", [(0x0002, 0), (0x0004, 0)]),
    ]


def test_a_right_click_presses_the_right_button() -> None:
    """The verb spelling, not only the option: `rightclick` was a left click."""
    actor = Recorder()
    actor.run({"line": "rightclick 40 50"})
    assert actor.events("mouse") == [[(0x0008, 0), (0x0010, 0)]]


def test_a_double_click_is_two_clicks_in_one_call() -> None:
    """Windows decides a double click by the clock, so both pairs go in one call."""
    actor = Recorder()
    actor.run({"line": "double 10 20"})
    assert actor.events("mouse") == [[(0x0002, 0), (0x0004, 0), (0x0002, 0), (0x0004, 0)]]


def test_a_drag_presses_walks_and_lets_go() -> None:
    """The middle of a drag is the point: a slider needs the pointer to pass through."""
    actor = Recorder()
    done = actor.run({"line": "drag 0 0 100 100 200 40"})
    mouse = actor.events("mouse")
    assert mouse[0] == [(0x0002, 0)]  # the button goes down at the first point
    assert mouse[-1] == [(0x0004, 0)]  # and comes up at the last
    walked = [point for name, point in actor.calls if name == "point"]
    assert walked[0] == (0, 0)
    assert walked[-1] == (200, 40)
    assert len(walked) > 3  # more than the corners: the space between was walked
    assert "3 points" in done["did"]


def test_a_drag_lets_go_even_when_a_point_fails() -> None:
    """A button left down makes every later line land wrong, so it is released."""

    class Broken(Recorder):
        def _point(self, x: int, y: int) -> None:
            if (x, y) == (200, 40):
                raise RuntimeError("the pointer could not move")
            super()._point(x, y)

    actor = Broken()
    with pytest.raises(RuntimeError):
        actor.run({"line": "drag 0 0 100 100 200 40"})
    assert actor.events("mouse")[-1] == [(0x0004, 0)]


def test_a_scroll_turns_the_wheel_by_whole_notches() -> None:
    """Positive dy is down the page, and the wheel counts notches away from you."""
    actor = Recorder()
    actor.run({"line": "scroll 5 6 0 120"})
    assert actor.events("mouse") == [[(0x0800, -3 * 120)]]
    actor = Recorder()
    actor.run({"line": "scroll 5 6 0 -10"})  # a delta too small for a notch still turns one
    assert actor.events("mouse") == [[(0x0800, 120)]]


def test_a_chord_holds_the_modifiers_round_the_key() -> None:
    actor = Recorder()
    actor.run({"line": "press ctrl+s"})
    assert actor.events("keys") == [[(0x11, 0), (0x53, 0), (0x53, 2), (0x11, 2)]]


def test_a_key_it_cannot_press_is_refused_by_name_and_nothing_is_posted() -> None:
    actor = Recorder()
    with pytest.raises(Unsupported, match="nosuchkey"):
        actor.run({"line": "press nosuchkey"})
    with pytest.raises(Unsupported, match="nosuchkey"):
        actor.run({"line": "press ctrl+nosuchkey"})
    assert actor.calls == []


def test_a_modifier_on_its_own_is_refused_with_the_verb_that_does_it() -> None:
    actor = Recorder()
    with pytest.raises(Unsupported, match="hold ctrl"):
        actor.run({"line": "press ctrl"})
    assert actor.calls == []


def test_holding_and_releasing_is_two_lines_of_state() -> None:
    actor = Recorder()
    assert "holding the left button" in actor.run({"line": "hold mouse"})["did"]
    assert actor.run({"line": "hold mouse"})["did"] == "the left button is already held"
    assert "released the left button" in actor.run({"line": "release mouse"})["did"]
    assert actor.events("mouse") == [[(0x0002, 0)], [(0x0004, 0)]]
    # A release with nothing held is refused: it means the hold never happened.
    with pytest.raises(Unsupported, match="not held"):
        actor.run({"line": "release mouse"})


def test_holding_a_key_and_letting_go_of_everything() -> None:
    actor = Recorder()
    actor.run({"line": "hold ctrl"})
    actor.run({"line": "hold shift"})
    assert actor.run({"line": "release all"})["did"] == "released control, shift"
    assert actor.events("keys") == [[(0x11, 0)], [(0x10, 0)], [(0x11, 2)], [(0x10, 2)]]


def test_a_command_answers_with_its_exit_code_and_output() -> None:
    """A non-zero exit is a real answer, not a failure of the verb."""
    import sys

    actor = Recorder()
    done = actor._run({"command": f'"{sys.executable}" -c "print(42)"'})
    assert done["exit_code"] == 0
    assert "42" in done["stdout"]
    failed = actor._run({"command": f'"{sys.executable}" -c "raise SystemExit(3)"'})
    assert failed["exit_code"] == 3
    assert "exited 3" in failed["did"]


def test_a_command_in_a_folder_that_is_not_there_is_refused(tmp_path: Path) -> None:
    actor = Recorder()
    missing = tmp_path / "no-such-folder"
    with pytest.raises(Unsupported, match="is not a folder"):
        actor._run({"command": "echo hi", "dir": str(missing)})


def test_a_file_is_read_and_written_through_the_filesystem(tmp_path: Path) -> None:
    actor = Recorder()
    path = tmp_path / "notes.txt"
    written = actor._write({"path": str(path), "text": "one\ntwo"})
    assert written["bytes"] == 7
    assert path.read_text(encoding="utf-8") == "one\ntwo"
    read = actor._read({"path": str(path)})
    assert read["text"] == "one\ntwo"
    assert read["bytes"] == 7
    assert read["truncated"] is False


def test_a_file_it_cannot_read_or_write_is_refused_by_name(tmp_path: Path) -> None:
    actor = Recorder()
    with pytest.raises(Unsupported, match="is not a file"):
        actor._read({"path": str(tmp_path / "missing.txt")})
    with pytest.raises(Unsupported, match="does not exist"):
        actor._write({"path": str(tmp_path / "no-folder" / "out.txt"), "text": "x"})


def test_the_clipboard_is_read_and_written() -> None:
    class Clipped(Recorder):
        def __init__(self) -> None:
            super().__init__()
            self.board = ""

        def _clipboard_write(self, text: str) -> None:
            self.board = text

        def _clipboard_read(self) -> str:
            return self.board

    actor = Clipped()
    written = actor.run({"line": 'clipboard write "one two"'})
    assert "put 7 characters on the clipboard" in written["did"]
    read = actor.run({"line": "clipboard read"})
    assert read["text"] == "one two"
    assert read["bytes"] == 7


def test_a_clipboard_that_cannot_be_read_says_why() -> None:
    class Broken(Recorder):
        def _clipboard_read(self) -> str:
            raise Unsupported("the clipboard is open in another program, so it could not be read")

    with pytest.raises(Unsupported, match="open in another program"):
        Broken().run({"line": "clipboard read"})


def test_the_model_is_told_what_a_command_said() -> None:
    from drishti.engine.loop import output_note

    assert output_note("run", {"exit_code": 1, "stdout": "", "stderr": "boom"}) == (
        "run: it exited 1; stderr: boom"
    )
    assert output_note("run", {"exit_code": 0, "stdout": "ok"}) == "run: it exited 0; stdout: ok"
    assert output_note("read", {"text": "hello", "bytes": 5}).startswith("read: 5 bytes")
    assert output_note("read", {"text": "", "bytes": 0}) == "read: the file is empty (0 bytes)"
    assert output_note("write", {"bytes": 12}) == "write: 12 bytes written"
    assert output_note("click", {"text": "ignored"}) == ""


def test_the_clients_output_reaches_the_engines_outcome() -> None:
    """The note above is only worth anything if the output gets there.

    The adapter turns the client's reply into the engine's Outcome, and the loop reads
    the output off that Outcome. The field was missing and the patch's own mypy fix
    read it with a default instead of adding it: every run, read and write line then
    came back with silence, which is how a failing build is reported as a finished task.
    """
    from drishti.engine.adapter import OurBrain
    from drishti.engine.loop import output_note

    class Reply:
        planned = False
        observed = {"exit_code": 1, "stdout": "", "stderr": "boom"}

    class Adapter(OurBrain):
        # `_outcome` reads nothing off the adapter: the fake only stands in so the
        # method can be called without building a whole engine for one line.
        def __init__(self) -> None:
            pass

    outcome = Adapter()._outcome(Reply(), "sent run")
    assert outcome.ok
    assert output_note("run", outcome.observed) == "run: it exited 1; stderr: boom"


def test_a_wait_for_a_window_returns_as_soon_as_it_is_there() -> None:
    class Appears(Recorder):
        def window_titled(self, needle: str) -> bool:
            return needle == "Notepad"

    done = Appears().run({"line": 'wait window "Notepad"'})
    assert "appeared" in done["did"]
    assert done["waited_ms"] >= 0


def test_a_wait_that_never_happens_is_refused_with_the_right_code() -> None:
    """A screen that never showed it is `stale_target`; a greyed control is not."""
    from drishti.actor import WaitTimedOut

    class Never(Recorder):
        def window_titled(self, needle: str) -> bool:
            return False

        def text_shown(self, needle: str) -> bool:
            return False

        def element_enabled(self, number: int) -> bool:
            return False

    actor = Never()
    with pytest.raises(WaitTimedOut) as slow_window:
        actor._wait({"kind": "window", "text": "Save As", "ms": 60})
    assert slow_window.value.code == "stale_target"
    assert "waited 0.1 s for a window titled 'Save As'" in slow_window.value.words
    with pytest.raises(WaitTimedOut) as disabled:
        actor._wait({"kind": "enabled", "n": 4, "ms": 60})
    assert disabled.value.code == "element_disabled"


def test_a_wait_for_text_reads_the_window_and_its_controls() -> None:
    class Shown(Recorder):
        def read_text(self) -> str | None:
            return "All changes saved"

    assert Shown().text_shown("changes saved")
    assert not Shown().text_shown("nothing like it")


@pytest.mark.parametrize("line", ["drag 1 2", "press ctrl", "say hello", 'done "x"', "wait sideways 5"])
def test_it_refuses_what_it_does_not_carry_out(line: str) -> None:
    actor = Recorder()
    with pytest.raises(Unsupported):
        actor.run({"line": line})
    assert actor.calls == []


def test_a_point_it_cannot_read_is_refused() -> None:
    actor = Recorder()
    with pytest.raises(Unsupported, match="not a number"):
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

    # Drive mode: this test is about a refusal reaching the brain as a refusal, and
    # Background mode now refuses a client that cannot post window messages before any
    # line is carried out, which would make the second half assert the wrong thing.
    harness = Harness("ws://127.0.0.1:1/v1/session", mode="drive", actor=Capture())

    async def capture(kind: str, data: dict[str, Any]) -> None:
        sent.append({"type": kind, "data": data})

    harness.send = capture  # type: ignore[method-assign]
    asyncio.run(harness._answer({"cmd_id": "c_1", "line": "drag 1 2", "mode": "drive"}))
    assert sent[0]["data"]["results"][0]["ok"] is False
    assert "Unsupported" in sent[0]["data"]["results"][0]["observed"]["error"]

    sent.clear()
    asyncio.run(harness._answer({"cmd_id": "c_2", "line": 'type "hi"', "mode": "drive"}))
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


class FakeUser32:
    """A user32 whose foreground window answers from a list, then repeats its last answer.

    `error` is how many calls raise first: a call that raises is a fact about the desktop,
    not a reason to stop waiting.
    """

    def __init__(self, answers: list[int], error: int = 0) -> None:
        self.answers = answers
        self.error = error
        self.asked = 0

    def GetForegroundWindow(self) -> int:
        self.asked += 1
        if self.asked <= self.error:
            raise OSError("the desktop did not answer")
        return self.answers[min(self.asked - self.error - 1, len(self.answers) - 1)]


def test_a_focus_wait_ends_the_moment_the_window_is_in_front() -> None:
    """The flat 0.2 s sleep this replaced: the ordinary case must not pay for it."""
    actor = Recorder()
    user32 = FakeUser32([0, 0, 4242])
    actor._user32 = lambda: user32  # type: ignore[method-assign]  # noqa: B010 - the fake stands in for the loader
    actor._wait_foreground(4242, seconds=5)
    assert user32.asked == 3, "it kept asking after the window came forward, so this is a sleep"


def test_a_focus_wait_gives_up_at_its_bound() -> None:
    """A window that never comes forward costs the old sleep, and not a hang."""
    actor = Recorder()
    user32 = FakeUser32([0])
    actor._user32 = lambda: user32  # type: ignore[method-assign]
    started = time.monotonic()
    actor._wait_foreground(4242, seconds=0.01)
    assert time.monotonic() - started < 1.0
    assert user32.asked >= 1, "it never asked Windows whether the window was in front"


def test_a_typed_line_waits_until_the_window_holds_it() -> None:
    """The read that landed before the last characters: it polls instead of reading once."""
    actor = Recorder()
    answers: list[str | None] = [None, "hel", "hello"]
    actor.read_text = lambda: answers.pop(0) if answers else "hello"  # type: ignore[method-assign]
    actor._wait_until_shown("hello", seconds=5)
    assert answers == [], "it stopped polling before the window held the line"


def test_the_text_wait_gives_up_at_its_bound() -> None:
    """A window that never holds the line gives up inside the bound, not on the next line."""
    actor = Recorder()
    actor.read_text = lambda: None  # type: ignore[method-assign]
    started = time.monotonic()
    actor._wait_until_shown("hello", seconds=0.01)
    assert time.monotonic() - started < 1.0


def test_a_focus_wait_keeps_waiting_when_windows_does_not_answer() -> None:
    """A call that raises is not the window being in front, and not a reason to stop."""
    actor = Recorder()
    user32 = FakeUser32([4242], error=1)
    actor._user32 = lambda: user32  # type: ignore[method-assign]
    actor._wait_foreground(4242, seconds=5)
    assert user32.asked == 2, "an error from Windows ended the wait or was read as success"


def _an_actor(monkeypatch: Any, files: dict[str, bool]) -> Any:
    """A DesktopActor with the Windows calls it makes replaced by recorders.

    `_open` reaches the desktop in four places: the shell, the process launch, the
    window lookup and the window wait. On a build box only the first three can be
    answered, and answering them is what lets this test say which program was started.
    """
    from drishti import actor as actor_module

    started: list[list[str]] = []
    shelled: list[str] = []
    # These paths are Windows paths, and this file runs wherever the suite runs: without
    # ntpath, `os.path.basename` does not split on a backslash and the shortcut's own
    # name - the thing this whole fix turns on - comes back as the whole path.
    monkeypatch.setattr(actor_module.os.path, "basename", ntpath.basename)
    monkeypatch.setattr(actor_module.os.path, "isfile", lambda path: bool(files.get(path)))
    monkeypatch.setattr(actor_module.os.path, "isdir", lambda path: False)
    monkeypatch.setattr(actor_module.subprocess, "Popen", lambda argv, **kw: started.append(list(argv)))
    monkeypatch.setattr(actor_module.opening, "open_uri", shelled.append)
    actor = DesktopActor.__new__(DesktopActor)
    actor.notes = []
    actor.window = None
    actor.title = ""
    actor.candidates = ()
    actor.exe = ""
    actor._window_of = lambda exe: None  # type: ignore[method-assign]
    actor._focus = lambda window: None  # type: ignore[method-assign]
    actor.window_wait = lambda exe: 0.0  # type: ignore[method-assign]
    return actor, started, shelled


def test_a_shortcut_is_opened_as_the_program_it_names(monkeypatch: Any) -> None:
    """A `.lnk` is not a program image, and CreateProcess says so in WinError 193.

    Run 50691555938, our-engine (typing) job 156419785716: the app index resolved
    "Notepad" to its Start Menu shortcut, the client launched the shortcut as a program,
    and Windows refused it with "not a valid Win32 application" - so the line was
    refused and the frame had no window to photograph.
    """
    shortcut = r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs\Notepad.lnk"
    actor, started, shelled = _an_actor(monkeypatch, {shortcut: True})
    actor._open(shortcut)
    assert started == [["notepad.exe"]], f"the shortcut was launched as a program: {started}"
    assert not any(line.lower().endswith(".lnk") for line in started[0]), started
    assert shelled == [], "a shortcut to a known program was handed to the shell anyway"
    # The file itself could not be read here (it is a Windows path on this box), so the
    # table is what answered - which is the fallback, and says so.
    assert "known here" in " ".join(actor.notes), actor.notes


def test_a_shortcut_to_something_unknown_is_started_by_the_shell(monkeypatch: Any) -> None:
    """The shell is what Explorer uses, and it is the only thing that knows this one."""
    shortcut = r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs\Wibbleflop.lnk"
    actor, started, shelled = _an_actor(monkeypatch, {shortcut: True})
    actor._open(shortcut)
    assert shelled == [shortcut], f"the shell was not asked to start it: {shelled}"
    assert started == [], f"an unknown shortcut was launched as a program: {started}"
    assert "through the shell" in " ".join(actor.notes), actor.notes


def test_a_shortcut_is_started_as_the_program_its_file_names(monkeypatch: Any, tmp_path: Path) -> None:
    """Word, VS Code, Spotify: the names a person says are not in this build's table.

    The target is read from the shortcut's own file, and the program is then started the
    same way a named one is - which is what keeps the window findable and the frame
    photographable. The table is not consulted at all when the file answers.
    """
    from tests.test_a_shortcut_says_where_it_points import WORD, a_shortcut

    shortcut = tmp_path / "Word.lnk"
    shortcut.write_bytes(a_shortcut(local=WORD, wide=WORD))
    actor, started, shelled = _an_actor(monkeypatch, {str(shortcut): True})
    actor._open(str(shortcut))
    assert started == [[WORD]], f"the program the shortcut names was not started: {started}"
    assert shelled == [], shelled
    assert actor.candidates == (WORD.lower(),), actor.candidates
    assert f"shortcut to {WORD}" in " ".join(actor.notes), actor.notes
