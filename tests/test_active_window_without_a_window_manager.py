"""A session with no window manager says it cannot name the window, and lives.

XGetInputFocus answers with PointerRoot (1) when no window manager is holding the
focus, and with None (0) when there is no focus at all. Neither is a window, and asking
either one for a title is a BadWindow X error. ctypes' Xlib ends the process on an X
error instead of raising it, so the brain used to die here - not refuse, die - at the
first instruction on a display with no window manager, which is every Xvfb and some
real sessions.

The test starts its own bare Xvfb, with no window manager on it, and asks for the
active window in a separate process so a process that dies is an exit code rather than
a test run that never returns.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="this is the X11 path's own sentinel handling"
)

ASK = """
from drishti.structure.atspi_linux import active_window

print(active_window(), flush=True)
"""


def _free_display() -> str:
    for number in range(71, 99):
        if not Path(f"/tmp/.X11-unix/X{number}").exists():
            return f":{number}"
    pytest.skip("every X display number this test could use is taken")


def test_the_active_window_is_unreadable_and_the_process_survives(tmp_path: Path) -> None:
    if shutil.which("Xvfb") is None:
        pytest.skip("Xvfb is not installed here, so there is no display without a window manager")
    where = _free_display()
    server = subprocess.Popen(  # noqa: S603 - a fixed argv
        ["Xvfb", where, "-screen", "0", "640x480x24"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline and not Path(f"/tmp/.X11-unix/X{where[1:]}").exists():
            time.sleep(0.05)
        asked = subprocess.run(  # noqa: S603 - a fixed argv
            [sys.executable, "-c", ASK],
            env={"DISPLAY": where, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")},
            capture_output=True,
            text=True,
            timeout=60,
        )
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()

    # An X error prints its own paragraph and exits 1, so the exit code is the assertion
    # that carries the weight: the reading is allowed to be "cannot say", never a death.
    assert asked.returncode == 0, f"exit {asked.returncode}\n{asked.stdout}\n{asked.stderr}"
    assert asked.stdout.strip() == "(0, '')", asked.stdout
