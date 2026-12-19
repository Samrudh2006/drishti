"""Does a click move the user's keyboard focus? Measured, not assumed.

This is the measurement behind the default: with a second window holding focus,
a click through the DOM path must leave focus exactly where it was, and the
synthetic mouse path must move it - which is why the mouse path is a fallback
rather than the default.

Runs against a virtual X server, so it is skipped where Xvfb or xdotool is
missing. Chrome's activation is a window-manager matter, and a bare Xvfb has no
window manager, which is why the mouse path still shows up here.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from typing import Iterator

import pytest

from drishti.browser.cdp import Chrome, Page, find_browser

pytestmark = [
    pytest.mark.linux,
    pytest.mark.skipif(
        not (shutil.which("Xvfb") and shutil.which("xdotool") and find_browser()),
        reason="needs Xvfb, xdotool and Chromium",
    ),
]

DISPLAY = ":97"
# How long to give a window or a focus change before calling it a failure. A skip
# here would hide a real "the window never opened" behind a green suite, which is
# the one outcome this file must never produce.
WINDOW_DEADLINE_S = 20.0
FOCUS_DEADLINE_S = 5.0
PAGE = "data:text/html,<button id='go' onclick=\"document.getElementById('out').textContent='clicked'\">Go</button><p id='out'>idle</p>"


def _wait_for_display(display: str, seconds: float = 10.0) -> bool:
    deadline = time.monotonic() + seconds
    socket_path = "/tmp/.X11-unix/X" + display.lstrip(":")
    while time.monotonic() < deadline:
        if os.path.exists(socket_path):
            return True
        time.sleep(0.1)
    return False


def _focused() -> str:
    return subprocess.run(["xdotool", "getwindowfocus"], capture_output=True, text=True).stdout.strip()


def _windows_of(pid: int) -> list[str]:
    out = subprocess.run(["xdotool", "search", "--onlyvisible", "--pid", str(pid)], capture_output=True, text=True)
    return [line for line in out.stdout.split() if line.strip()]


@pytest.fixture(scope="module")
def xserver() -> Iterator[str]:
    server = subprocess.Popen(
        ["Xvfb", DISPLAY, "-screen", "0", "1280x800x24"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    if not _wait_for_display(DISPLAY):
        server.kill()
        pytest.skip("the virtual X server did not come up")
    os.environ["DISPLAY"] = DISPLAY
    yield DISPLAY
    server.terminate()
    try:
        server.wait(timeout=5)
    except Exception:
        server.kill()


@pytest.fixture()
def two_windows(xserver: str, tmp_path: "os.PathLike[str]") -> Iterator[tuple[Page, str]]:
    """Chrome on one window, a second window holding the focus."""
    ours = Chrome.launch(headless=False, extra_args=["--window-size=900,600", "--window-position=10,10"])
    page = Page(ours.page_ws_url("about:blank"))
    page.navigate(PAGE)
    other = subprocess.Popen(
        [
            str(find_browser()),
            f"--user-data-dir={tmp_path / 'other'}",
            "--no-first-run",
            "--window-size=500,400",
            "--window-position=600,300",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + WINDOW_DEADLINE_S
        other_windows: list[str] = []
        while time.monotonic() < deadline:
            other_windows = _windows_of(other.pid)
            if other_windows:
                break
            time.sleep(0.2)
        if not other_windows:
            pytest.fail(
                f"the second window never appeared within {WINDOW_DEADLINE_S:.0f}s "
                f"(browser pid {other.pid}, display {xserver}): nothing to take focus with"
            )
        target = other_windows[-1]
        deadline = time.monotonic() + FOCUS_DEADLINE_S
        while time.monotonic() < deadline:
            subprocess.run(["xdotool", "windowfocus", target], check=False)
            time.sleep(0.2)
            if _focused() == target:
                break
        if _focused() != target:
            pytest.fail(
                f"the focus stayed on window {_focused() or 'none'} instead of {target} "
                f"after {FOCUS_DEADLINE_S:.0f}s of asking: the measurement cannot run"
            )
        yield page, target
    finally:
        page.close()
        ours.close()
        other.terminate()
        try:
            other.wait(timeout=5)
        except Exception:
            other.kill()


def test_a_dom_click_leaves_the_keyboard_where_it_was(two_windows: tuple[Page, str]) -> None:
    page, target = two_windows
    assert _focused() == target
    result = page.click("#go", mode="dom")
    time.sleep(0.6)
    assert result["mode"] == "dom"
    assert page.evaluate("document.getElementById('out').textContent") == "clicked"
    assert _focused() == target, "the DOM click moved the keyboard focus"


def test_a_synthetic_mouse_click_does_move_it(two_windows: tuple[Page, str]) -> None:
    page, target = two_windows
    assert _focused() == target
    result = page.click("#go", mode="mouse")
    time.sleep(0.6)
    assert result["mode"] == "mouse"
    assert _focused() != target, "the mouse path did not move the focus, so this measurement proves nothing"
