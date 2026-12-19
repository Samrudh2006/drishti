"""A stroke written as one line is drawn as a path on the brain's own input path too.

Two routes carry a line to the screen. The client is the one the Windows build uses, and it
keeps a drag's points (`client/lines.py`) and walks every one of them (`DesktopActor._drag`).
The other is the brain's own executor, which posts input itself when the brain is driving
the machine it runs on - `s.local` in `engine/sink.py`, the path `drishti talk` takes.

On that second route `act/events.py` planned only `x1 y1 x2 y2`, so a four-point stroke - the
shape the Paint path draws, one line per stroke - was carried out as a single straight line
from the first point to the last. Nothing refused it and nothing said so: the ack reported
the drag, the two ends were right, and the corner in the middle was never drawn.

This test drives that real route: the brain's grammar reads the line, `Executor` plans the
OS events, `LinuxBackend` posts them through XTest, and a Tk canvas in a real window on a
real X server reports the points its pointer actually visited.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import threading
import time
from typing import Any, Iterator

import pytest

pytestmark = [pytest.mark.linux]

DISPLAY = ":93"
WINDOW_DEADLINE_S = 20.0
WIDTH, HEIGHT = 1280, 800


def _wait_for_display(display: str, seconds: float = 10.0) -> bool:
    deadline = time.monotonic() + seconds
    socket_path = "/tmp/.X11-unix/X" + display.lstrip(":")
    while time.monotonic() < deadline:
        if os.path.exists(socket_path):
            return True
        time.sleep(0.1)
    return False


@pytest.fixture(scope="module")
def xserver() -> Iterator[str]:
    from shutil import which

    if not which("Xvfb"):
        pytest.skip("Xvfb is not installed here, so there is no X server to drive")
    server = subprocess.Popen(
        ["Xvfb", DISPLAY, "-screen", "0", f"{WIDTH}x{HEIGHT}x24"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if not _wait_for_display(DISPLAY):
        server.kill()
        pytest.fail("the virtual X server never came up, so nothing here could be measured")
    os.environ["DISPLAY"] = DISPLAY
    yield DISPLAY
    server.terminate()
    try:
        server.wait(timeout=5)
    except Exception:
        server.kill()


@pytest.fixture()
def canvas(xserver: str) -> Iterator[tuple[Any, list[tuple[int, int]]]]:
    tk = pytest.importorskip("tkinter")
    from drishti.act.linux import available

    if not available():
        pytest.skip("no X display with the XTest extension is available here")
    root = tk.Tk()
    root.title("Stroke bench")
    root.geometry(f"{WIDTH}x{HEIGHT}+0+0")
    widget = tk.Canvas(root, bg="white")
    widget.place(x=0, y=0, width=WIDTH, height=HEIGHT)
    visited: list[tuple[int, int]] = []

    def on_move(event: Any) -> None:
        visited.append((event.x_root, event.y_root))

    widget.bind("<B1-Motion>", on_move)
    root.update()
    deadline = time.monotonic() + WINDOW_DEADLINE_S
    while time.monotonic() < deadline and not widget.winfo_ismapped():
        root.update()
        time.sleep(0.05)
    if not widget.winfo_ismapped():
        root.destroy()
        pytest.fail("the bench window never appeared on the X server, so nothing could be measured")
    try:
        yield root, visited
    finally:
        root.destroy()


def _run_line(root: Any, line: str) -> dict[str, Any]:
    """Carry out one line on the brain's local path, with the window live."""
    from drishti.act.executor import Executor
    from drishti.act.linux import LinuxBackend
    from drishti.clock import SessionClock
    from drishti.engine.commands import Command, Rejected, parse_line
    from drishti.engine.types import Frame
    from drishti.killswitch import KillSwitch

    frame = Frame(jpeg=b"", width=WIDTH, height=HEIGHT, t=0.0)
    parsed = parse_line(line, width=WIDTH, height=HEIGHT)
    if isinstance(parsed, Rejected):
        pytest.fail(f"the brain's own grammar refused the line: {parsed.reason}")
    assert isinstance(parsed, Command), f"the line was not read as a command: {parsed!r}"

    backend = LinuxBackend()
    executor = Executor(backend, SessionClock(), KillSwitch(), live=True)
    box: dict[str, Any] = {}

    def work() -> None:
        started = time.monotonic()
        try:
            box["result"] = asyncio.run(executor.execute(parsed, frame))
        except Exception as exc:  # a refusal is an outcome here, not a crash
            box["error"] = f"{type(exc).__name__}: {exc}"
        box["ms"] = (time.monotonic() - started) * 1000.0

    thread = threading.Thread(target=work, name="stroke-driver")
    thread.start()
    while thread.is_alive():
        root.update()
        time.sleep(0.002)
    thread.join()
    deadline = time.monotonic() + 0.4
    while time.monotonic() < deadline:
        root.update()
        time.sleep(0.005)
    backend.close()
    return box


def _near(points: list[tuple[int, int]], corner: tuple[int, int], tolerance: int = 2) -> bool:
    return any(abs(x - corner[0]) <= tolerance and abs(y - corner[1]) <= tolerance for x, y in points)


def test_a_four_point_stroke_draws_every_corner_on_the_local_path(canvas: tuple[Any, list[tuple[int, int]]]) -> None:
    root, visited = canvas
    corners = [(20, 20), (120, 20), (120, 200), (320, 200)]
    line = "drag " + " ".join(f"{x} {y}" for x, y in corners)
    visited.clear()
    box = _run_line(root, line)
    assert "error" not in box, box["error"]
    result = box["result"]
    assert result.error is None, result.error
    assert result.injected, "the executor did not post anything"

    for corner in corners[1:]:
        assert _near(visited, corner), (
            f"the pointer never reached {corner}; it visited {sorted(set(visited))[:20]}"
        )
    # The path is walked, not jumped: a corner is only drawn if the pointer stopped on it.
    assert len(set(visited)) >= 8, f"the window saw {len(set(visited))} distinct points of a four-point path"
    print(f"PROOF stroke-local ms={box['ms']:.1f} points={len(set(visited))}")


def test_a_two_point_drag_stays_a_straight_line(canvas: tuple[Any, list[tuple[int, int]]]) -> None:
    """The control: the corner is not visited when the line does not name it."""
    root, visited = canvas
    visited.clear()
    box = _run_line(root, "drag 20 20 320 200")
    assert "error" not in box, box["error"]
    assert box["result"].error is None, box["result"].error
    assert not _near(visited, (120, 200)), f"a straight drag visited the corner: {sorted(set(visited))[:20]}"
    assert len(set(visited)) >= 4, "the straight drag posted no intermediate motion at all"
    print(f"PROOF straight-local ms={box['ms']:.1f} points={len(set(visited))}")
