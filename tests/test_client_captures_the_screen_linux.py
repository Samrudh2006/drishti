"""A typed instruction on Linux, planned from a picture the client took itself.

The claim this test makes is the one that was missing: the Python client a Linux
tarball installs captures the live screen, so an instruction a person types is planned
from it. It is proved end to end, with no fake in the middle:

1. a real X server (this test starts its own, at a size it chooses) and a real GTK
   window on it;
2. the real brain (`drishti serve`) and the real client (`python -m drishti.client`),
   over the protocol's own socket;
3. the planner is handed a picture whose width and height this test knows, and the
   scripted model writes its click at that picture's centre - 320,240 on a 640x480
   display, where its canned script says 640,360. A plan that says 320,240 is a plan
   made from the frame and from nothing else.

Two more things are asserted, and they are what separate a live capture from a picture
resent out of a file: the client reports more than one frame, and the frames differ in
size after the window repaints, because a file resent on a timer is the same bytes
every second.

What this does not prove: that the picture's pixels are the window's. That is the
capture backend's own test (`tests/test_capture_linux.py`); this one is about the path
from the client's grabber to the planner.

It needs an X server and python3-gi for the window, and skips with the reason without
either - never a quiet pass.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="this is the Linux client's capture loop")

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"

# The display this test makes for itself, and why it is this size: the scripted demo
# model is written for a 640x360 screen and rewrites its click to the centre of the
# picture it is handed, but only when its canned point (640,360) does not fit. At
# 640x480 it does not fit, so the centre is 320,240 and a plan that says so can only
# have been made from a frame of exactly this display.
WIDTH, HEIGHT = 640, 480
CENTRE = (WIDTH // 2, HEIGHT // 2)

FRAME_LINE = re.compile(r"\[drishti\] frame (\d+) (\d+)x(\d+) (\d+) bytes")
ACCEPTED = re.compile(r"frames: the session accepted (\d+) client frame\(s\)")

APP = '''
import gi, sys
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib

window = Gtk.Window(title="drishti capture probe")
box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
entry = Gtk.Entry()
entry.get_accessible().set_name("Name")
button = Gtk.Button(label="Save")
box.pack_start(entry, True, True, 0)
box.pack_start(button, True, True, 0)
window.add(box)
window.show_all()


def repaint():
    """Change what the screen shows, so a picture taken later is a different picture.

    Text in the entry and on the button, not the window's background: the background is
    behind the box and its children, and a change nobody can see is not a change to the
    screen.
    """
    entry.set_text("the screen changed after this run started")
    button.set_label("Save (repainted)")
    return False


GLib.timeout_add(3500, repaint)
GLib.timeout_add(60000, lambda: (Gtk.main_quit(), False)[1])
Gtk.main()
'''


def _gtk_python() -> str:
    for candidate in ("/usr/bin/python3", shutil.which("python3") or ""):
        if not candidate or not os.path.exists(candidate):
            continue
        probe = subprocess.run(
            [candidate, "-c", "import gi; gi.require_version('Gtk','3.0')"],
            capture_output=True,
            text=True,
        )
        if probe.returncode == 0:
            return candidate
    pytest.skip("no interpreter with python3-gi here, so there is no window to capture")


def _free_display() -> str:
    for number in range(71, 99):
        if not Path(f"/tmp/.X11-unix/X{number}").exists():
            return f":{number}"
    pytest.skip("every X display number this test could use is taken")


@pytest.fixture()
def display():  # type: ignore[no-untyped-def]
    """A virtual X server of this test's own, and a GTK window on it."""
    if shutil.which("Xvfb") is None:
        pytest.skip("Xvfb is not installed here, so there is no X server to capture")
    where = _free_display()
    server = subprocess.Popen(  # noqa: S603 - a fixed argv
        ["Xvfb", where, "-screen", "0", f"{WIDTH}x{HEIGHT}x24"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + 20.0
    while time.monotonic() < deadline and not Path(f"/tmp/.X11-unix/X{where[1:]}").exists():
        time.sleep(0.05)
    env = {**os.environ, "DISPLAY": where, "GTK_A11Y": "1"}
    app = subprocess.Popen(  # noqa: S603 - a fixed argv with a fixed script
        [_gtk_python(), "-c", APP], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    try:
        _wait_for_the_window(where)
        yield where
    finally:
        app.terminate()
        try:
            app.wait(timeout=10)
        except subprocess.TimeoutExpired:
            app.kill()
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()


def _wait_for_the_window(where: str) -> None:
    """The window is up before the client takes its first picture.

    A window that opens after the run started is a screen the planner never saw, and
    the frame sizes below would then be a still picture rather than a changed one.
    """
    if shutil.which("xdotool") is None:
        time.sleep(2.0)
        return
    deadline = time.monotonic() + 20.0
    while time.monotonic() < deadline:
        found = subprocess.run(  # noqa: S603 - a fixed argv
            ["xdotool", "search", "--name", "drishti capture probe"],
            env={**os.environ, "DISPLAY": where},
            capture_output=True,
            text=True,
        )
        if found.stdout.strip():
            time.sleep(0.5)
            return
        time.sleep(0.1)
    pytest.skip("the GTK window never appeared on the virtual display")


def _env(home: Path, display: str) -> dict[str, str]:
    env = dict(os.environ)
    env["DISPLAY"] = display
    env["DRISHTI_ENGINE"] = "ours"
    env["DRISHTI_HOME"] = str(home)
    env["DRISHTI_DATA_DIR"] = str(home / "data")
    # The brain asks before it looks at a screen, and there is nobody here to answer:
    # this is the same yes a person gives once, in the environment the brain reads.
    env["DRISHTI_CONSENT"] = "yes"
    path = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(SRC) + (os.pathsep + path if path else "")
    (home / "data").mkdir(parents=True, exist_ok=True)
    return env


def _brain(env: dict[str, str], log: Path) -> tuple[subprocess.Popen[bytes], str]:
    handle = log.open("wb")
    proc = subprocess.Popen(  # noqa: S603 - a fixed argv
        [sys.executable, "-m", "drishti", "serve", "--port", "0", "--provider", "demo:demo"],
        cwd=str(ROOT),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=handle,
        stderr=subprocess.STDOUT,
    )
    from tests.brainport import ready_url

    url = ready_url(log, 45.0)
    if url is None:
        proc.terminate()
        handle.close()
        pytest.skip(f"the brain never answered: {log.read_text(encoding='utf-8', errors='replace')[-1500:]}")
    return proc, url


def test_a_typed_instruction_is_planned_from_the_screen_the_client_captured(tmp_path: Path, display: str) -> None:  # type: ignore[no-untyped-def]
    env = _env(tmp_path / "home", display)
    log = tmp_path / "brain.log"
    brain, url = _brain(env, log)
    try:
        done = subprocess.run(  # noqa: S603 - a fixed argv
            [
                sys.executable,
                "-m",
                "drishti.client",
                "--url",
                url,
                "--mode",
                "dry-run",
                "--no-setup",
                "--unattended",
                "--seconds",
                "12",
                "--utterance",
                "open the notes app and type hello",
            ],
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
    finally:
        brain.terminate()
        try:
            brain.wait(timeout=20)
        except subprocess.TimeoutExpired:
            brain.kill()

    said = done.stdout + done.stderr
    brain_said = log.read_text(encoding="utf-8", errors="replace")

    frames = FRAME_LINE.findall(said)
    assert len(frames) >= 2, f"the client sent {len(frames)} frame(s) of its own\n{said[-2000:]}"
    sizes = {(int(width), int(height)) for _, width, height, _ in frames}
    assert sizes == {(WIDTH, HEIGHT)}, f"the frames are {sizes}, not the {WIDTH}x{HEIGHT} screen"

    # The screen changes at 3.5 s (the window repaints). Frames taken from the screen
    # after that are different pictures; a file resent on a timer is the same bytes.
    lengths = {int(length) for _, _, _, length in frames}
    assert len(lengths) >= 2, f"every frame was {lengths} bytes: that is one picture resent, not a capture"

    accepted = [int(count) for count in ACCEPTED.findall(brain_said)]
    assert accepted and max(accepted) >= 2, f"the brain accepted {accepted} client frames\n{brain_said[-2000:]}"
    assert "no frames captured" not in said + brain_said, said[-2000:] + brain_said[-2000:]

    # The planner's own plan, in the coordinates of the picture it was handed.
    assert f"line handed to the sink: verb=move line='move {CENTRE[0]} {CENTRE[1]}'" in brain_said, (
        f"the plan does not name the centre of a {WIDTH}x{HEIGHT} frame, so the planner was not "
        f"given one\n{brain_said[-3000:]}"
    )
