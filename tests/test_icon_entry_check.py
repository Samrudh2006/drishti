"""The icon check's decisions, on a box that cannot draw the icon.

`scripts/ci/icon_entry_check.py` runs on a Windows runner: it looks for the pill window,
presses it and watches for a browser. The decisions it makes are what these tests hold:
which window counts as the icon, that a press is a click at its middle, that a browser
that appears at any point fails the run, and that a client that dies before the icon
appears is a failure rather than a timeout.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import threading
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / "scripts" / "ci" / "icon_entry_check.py"
spec = importlib.util.spec_from_file_location("icon_entry_check_under_test", PATH)
assert spec is not None and spec.loader is not None
icon_check = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = icon_check
spec.loader.exec_module(icon_check)


def run_check(out: Any, exe: Any, timeout: float, hold: float = 0.0, gave_up: list[int] | None = None) -> int:
    """`check` with the watchdog's give-up recorded instead of ending pytest.

    The watchdog is real and stays real: it calls `os._exit` in the shipped check. Here it
    is handed a recorder, because these tests stub `time.sleep` to keep themselves fast,
    which makes the watchdog fire immediately, and a real `os._exit` took pytest with it
    before it could print a single line.
    """
    given: list[int] = gave_up if gave_up is not None else []
    return icon_check.check(out, exe, timeout, hold, give_up=given.append)


class Process:
    def __init__(self, exit_code: int | None = None) -> None:
        self.pid = 999
        self.returncode = exit_code
        self.exit_code = exit_code

    def poll(self) -> int | None:
        return self.exit_code


def fake(
    monkeypatch: pytest.MonkeyPatch,
    *,
    windows: list[tuple[int, str]] | None = None,
    browsers: list[list[tuple[int, str, str]]] | None = None,
    panel: list[tuple[int, str]] | None = None,
    exit_code: int | None = None,
) -> dict[str, list[Any]]:
    """The window list, the browser list over time, and what was pressed."""
    calls: dict[str, list[Any]] = {"pressed": [], "grabbed": [], "killed": []}
    window_answers = list(windows if windows is not None else [[(77, "DrishtiPillWindow-abc")]])
    browser_answers = list(browsers if browsers is not None else [[]])

    def pill_windows() -> list[tuple[int, str]]:
        return window_answers.pop(0) if len(window_answers) > 1 else window_answers[0]

    def browser_processes() -> list[tuple[int, str, str]]:
        if not browser_answers:
            return []
        return browser_answers.pop(0) if len(browser_answers) > 1 else browser_answers[0]

    monkeypatch.setattr(icon_check, "pill_windows", pill_windows)
    monkeypatch.setattr(icon_check, "browser_processes", browser_processes)
    panel_answers = list(panel if panel is not None else [(9, "Drishti: first run")])

    def panel_windows() -> list[tuple[int, str]]:
        # A list of (hwnd, title), which is what the real function returns. The first version
        # returned the tuple itself, and nothing noticed until the check started reading the
        # hwnd out of it - a fake that does not match its own annotation hides exactly the
        # kind of bug it exists to catch.
        if not panel_answers:
            return []
        return [panel_answers.pop(0)] if len(panel_answers) > 1 else [panel_answers[0]]

    monkeypatch.setattr(icon_check, "panel_windows", panel_windows)
    # The windows this process tree owns: the pill and nothing else, which is what a
    # real launch shows. A test that left this to the real function would be testing
    # the host it runs on.
    monkeypatch.setattr(
        icon_check, "client_windows", lambda pid: [f"{icon_check.PILL_CLASS}-test"]
    )
    monkeypatch.setattr(icon_check, "rect_of", lambda hwnd: (10, 20, 120, 32))
    monkeypatch.setattr(
        icon_check, "press", lambda hwnd: calls["pressed"].append(hwnd) or "a test point"
    )
    def a_photograph(path: Any, box: Any = None) -> None:
        """A picture with more than one colour in it, which is what a real grab writes.

        The check refuses a shot that is one flat colour: a rectangle of one value is what a
        capture returns when it cannot read the window. A fake that wrote nothing, or a blank
        file, would therefore be testing the refusal instead of the run it is here to hold.
        """
        from PIL import Image

        calls["grabbed"].append(path)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        image = Image.new("RGB", (120, 32), (0, 0, 0))
        image.putpixel((0, 0), (255, 255, 255))
        image.save(path)

    monkeypatch.setattr(icon_check, "grab", a_photograph)
    monkeypatch.setattr(icon_check, "stop", lambda: calls["killed"].append(True))
    monkeypatch.setattr(icon_check.subprocess, "Popen", lambda argv, **kwargs: Process(exit_code))
    monkeypatch.setattr(icon_check.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(icon_check.time, "monotonic", _clock())
    return calls


def _clock() -> Any:
    now = {"t": 0.0}

    def monotonic() -> float:
        now["t"] += 1.0
        return now["t"]

    return monotonic


def test_the_icon_that_is_pressed_is_the_pill_window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    exe = tmp_path / "drishti-client.exe"
    exe.write_bytes(b"MZ")
    calls = fake(monkeypatch)
    assert run_check(tmp_path, exe, 5.0) == 0
    assert calls["pressed"] == [77], "the window pressed was not the icon"


def test_a_client_that_dies_before_the_icon_appears_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    exe = tmp_path / "drishti-client.exe"
    exe.write_bytes(b"MZ")
    fake(monkeypatch, windows=[[]], exit_code=1)
    assert run_check(tmp_path, exe, 5.0) == 1


def test_a_browser_that_opens_late_still_fails_the_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The defect he photographed: a tab, whenever it appears."""
    exe = tmp_path / "drishti-client.exe"
    exe.write_bytes(b"MZ")
    fake(
        monkeypatch,
        browsers=[[], [], [], [(4242, "msedge.exe", 'msedge.exe "http://127.0.0.1:5/s/tok/"')]],
        panel=[],
    )
    assert run_check(tmp_path, exe, 5.0) == 1, "a late tab passed the check"


def test_our_own_panel_is_not_a_tab(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The WebView2 runtime hosting our window is browser-shaped and is not a browser."""
    exe = tmp_path / "drishti-client.exe"
    exe.write_bytes(b"MZ")
    fake(
        monkeypatch,
        browsers=[[], [(500, "msedgewebview2.exe", "msedgewebview2.exe --embedded-browser")]],
        panel=[(9, "Drishti: first run")],
    )
    assert run_check(tmp_path, exe, 5.0) == 0, "our own panel was reported as a tab"


def test_a_browser_that_was_already_running_is_not_counted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    exe = tmp_path / "drishti-client.exe"
    exe.write_bytes(b"MZ")
    fake(monkeypatch, browsers=[[(11, "chrome.exe", "chrome.exe")], [(11, "chrome.exe", "chrome.exe")]])
    assert run_check(tmp_path, exe, 5.0) == 0, "the runner's own browser failed the check"


def test_a_press_that_opens_nothing_is_a_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    exe = tmp_path / "drishti-client.exe"
    exe.write_bytes(b"MZ")
    fake(monkeypatch, browsers=[[]], panel=[])
    assert run_check(tmp_path, exe, 5.0) == 1


def test_the_screenshots_are_written_in_order(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    exe = tmp_path / "drishti-client.exe"
    exe.write_bytes(b"MZ")
    fake(monkeypatch)
    run_check(tmp_path, exe, 5.0)
    shots = json.loads((tmp_path / "shots.json").read_text(encoding="utf-8"))["screenshots"]
    assert [Path(shot).name for shot in shots] == ["0-rest.png", "1-pressed.png"]


def test_a_client_that_is_not_there_is_a_failure_not_a_crash(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake(monkeypatch)
    assert run_check(tmp_path, tmp_path / "missing.exe", 5.0) == 1


def test_the_watchdog_hands_the_budget_over_instead_of_ending_the_process(monkeypatch: pytest.MonkeyPatch) -> None:
    """The guard for the reason this file used to exit 1 with no output.

    The shipped default is `os._exit`, and it has to be: a check that outlives its budget
    is the hang the watchdog exists for. What it must also be is injectable, so a test can
    see the give-up rather than be ended by it.
    """
    given: list[int] = []
    real_sleep = icon_check.time.sleep
    monkeypatch.setattr(icon_check.time, "sleep", lambda seconds: None)  # the watchdog fires at once
    try:
        icon_check.watch_the_clock(240.0, lambda: "the phase it died in", given.append)
        for _ in range(100):
            if given:
                break
            threading.Event().wait(0.01)
    finally:
        monkeypatch.setattr(icon_check.time, "sleep", real_sleep)
    assert given == [1], "the watchdog did not report a give-up to the recorder"


def test_the_shipped_check_still_gives_up_by_exiting() -> None:
    """The other direction: the default must stay the real thing."""
    from inspect import signature as _signature

    signature = _signature(icon_check.check)
    assert signature.parameters["give_up"].default is icon_check.os._exit
