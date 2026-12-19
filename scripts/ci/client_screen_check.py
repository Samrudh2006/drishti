"""The packaged client, on a real Windows desktop, typing and clicking.

Three things are checked, and none of them is a unit test:

1. The exe opens Notepad, types a known string, and the string is in the live UI
   tree afterwards - read back through the element reader, not from our own log.
2. A click the brain writes in FRAME coordinates is POSTED to the app the session
   names, and the pointer does not move while it happens. Background mode's whole
   claim is that the person keeps their pointer, so the assertion is the opposite of
   the one this check used to make: the pointer must still be exactly where it was
   before the run, the client's own log must say the line was posted rather than
   sent, and the typed line must be in Notepad's own edit control afterwards, read
   back from the live window. That last one is the one that carries the weight: a
   client that posted nothing at all also leaves the pointer where it was, and the
   log note is the client describing its own answer, so neither of them can tell
   "posted the click" from "posted nothing". The window can. The frame-to-screen
   arithmetic is still printed, and it is proven by the unit suite
   (`tests/test_coordinates_windows.py`, `tests/test_aim*.py`) and by
   `tests/test_background_windows.py`, which posts a click into a window that is not
   in front and reads the app's own count back.
3. The element reader returns a NON-EMPTY table. That number is the only thing
   that can prove the model is offered names at all: a table that reads empty
   means the prompt has no elements in it, whatever the code says.

    python scripts/ci/client_screen_check.py --exe dist/drishti-client.exe

Exit code 0 only when all three pass; each prints PASS or FAIL with what it saw.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / "src"))

import windows_engine_session as wes  # noqa: E402

TYPED = "drishti click check"
FRAME_CENTRE = (640, 360)
MAX_EDGE = 1280
# The reader says "wrote 26 elements to <file>" when it dumps, and "# 26 elements"
# when it prints the vocabulary. Matching only the second read a successful dump as
# zero, and the check reported an empty table for a tree it had just written.
COUNT = re.compile(r"(?:#\s*|wrote\s+)(\d+)\s+elements")


def desktop_size() -> tuple[int, int]:
    user32 = ctypes.windll.user32
    return int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))


def cursor() -> tuple[int, int]:
    class POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    point = POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(point))
    return int(point.x), int(point.y)


def move_cursor(x: int, y: int) -> None:
    ctypes.windll.user32.SetCursorPos(int(x), int(y))


def frame_size(width: int, height: int) -> tuple[int, int]:
    """What the capture caps a screen of this size to."""
    longest = max(width, height)
    if longest <= MAX_EDGE:
        return width, height
    scale = MAX_EDGE / float(longest)
    return max(1, int(width * scale)), max(1, int(height * scale))


def expected_screen(frame: tuple[int, int], screen: tuple[int, int]) -> tuple[int, int]:
    x = round(FRAME_CENTRE[0] * (screen[0] / frame[0]))
    y = round(FRAME_CENTRE[1] * (screen[1] / frame[1]))
    return min(max(x, 0), screen[0] - 1), min(max(y, 0), screen[1] - 1)


def window_rect(title: str) -> tuple[int, int, int, int] | None:
    """The first visible window whose title contains `title`, and its screen rectangle.

    Used to say whether the frame point the plan clicks is inside the app the session
    is limited to. A point outside it is not a failure of the product - background mode
    refuses a point that is not over the target - so this only reports where the app was.
    """
    user32 = ctypes.windll.user32
    found: list[int] = []
    callback_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def visit(hwnd: int, _param: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        if title.lower() in buffer.value.lower():
            found.append(int(hwnd))
        return True

    user32.EnumWindows(callback_type(visit), 0)
    if not found:
        return None

    class RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    rect = RECT()
    user32.GetWindowRect(found[0], ctypes.byref(rect))
    return int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)


def window_text(title: str) -> str | None:
    """What the edit control of the first window titled `title` holds, read from Windows.

    The same three classes the actor reads back through (`Edit`, `RichEditD2DPT`,
    `RichEdit20W`), because Notepad on Windows 11 is the third of them and the older
    class name finds nothing there. None means the window or its edit could not be
    read at all, which is not the same answer as an empty control.
    """
    user32 = ctypes.windll.user32
    found: list[int] = []
    callback_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def visit(hwnd: int, _param: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        if title.lower() in buffer.value.lower():
            found.append(int(hwnd))
        return True

    user32.EnumWindows(callback_type(visit), 0)
    if not found:
        return None
    WM_GETTEXT = 0x000D
    for klass in ("Edit", "RichEditD2DPT", "RichEdit20W"):
        control = user32.FindWindowExW(found[0], None, klass, None)
        if control:
            text = ctypes.create_unicode_buffer(4096)
            user32.SendMessageW(control, WM_GETTEXT, 4096, text)
            return str(text.value)
    return None


def grab(path: Path) -> Path | None:
    """The desktop as it is, or None when there is nothing to capture.

    A picture of the real screen is the only honest evidence of what the client
    draws: anything rendered from our own draw code is a drawing of the product,
    not the product.
    """
    try:
        from PIL import ImageGrab

        ImageGrab.grab().save(path)
    except Exception as exc:
        print(f"could not capture the desktop: {type(exc).__name__}: {exc}", flush=True)
        return None
    print(f"screenshot {path.name} {path.stat().st_size} bytes", flush=True)
    return path


def run_exe(exe: str, address: str, folder: Path, seconds: float = 120.0, shot_after: float = 8.0) -> tuple[int | None, Path | None]:
    """Run the packaged client to its own end; return its exit code or None.

    Its stdout and stderr go to files rather than pipes, because the window it
    opens (Notepad) inherits those handles: a pipe the child holds never reaches
    EOF, so reading it would hang a run that had already finished.
    """
    out_path, err_path = folder / "client.out", folder / "client.err"
    with out_path.open("wb") as out_f, err_path.open("wb") as err_f:
        client = subprocess.Popen(
            # Background with a declared app, not drive: the brain hands a scripted
            # model input only in background mode for one named app, and this check
            # drives a scripted brain. Drive refused every line, so the client exited
            # 0 having done nothing, which is why the element count was 0.
            [str(ROOT / exe), "--url", address, "--mode", "background", "--target-app", "Notepad",
             "--utterance", "open Notepad, type the check line, then click the middle of the screen",
             "--seconds", "25", "--unattended", "--log", str(folder / "client.log")],
            cwd=str(ROOT), stdout=out_f, stderr=err_f,
            env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        )
        shot: Path | None = None
        try:
            # The window is on screen while the session runs, so the picture is
            # taken then, not after the client has closed it.
            until = time.monotonic() + shot_after
            while time.monotonic() < until and client.poll() is None:
                time.sleep(0.2)
            shot = grab(folder / "client-window.png")
            return client.wait(timeout=seconds), shot
        except subprocess.TimeoutExpired:
            client.kill()
            client.wait(timeout=20)
            return None, shot


def element_dump(folder: Path) -> tuple[str, int]:
    """The live UI tree as the element reader sees it, and how many it found.

    `--dump` writes the tree the brain would be handed and prints the numbered
    vocabulary the model would be given, so this is the same reader and the same
    rendering, not a second implementation of either.
    """
    tree = folder / "tree.json"
    out = subprocess.run(
        [sys.executable, "-m", "drishti", "elements", "--dump", str(tree),
         "--title", "Notepad", "--any-token", "--max-lines", "40"],
        cwd=str(ROOT), capture_output=True, text=True, timeout=90,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
    )
    text = (out.stdout or "") + (out.stderr or "")
    (folder / "elements.txt").write_text(text, encoding="utf-8")
    found = COUNT.search(text)
    count = int(found.group(1)) if found else 0
    # What the model was actually given is the tree, not the summary line: read the
    # dump back so the typed line is looked for in the elements themselves.
    if tree.is_file():
        try:
            dumped = json.loads(tree.read_text(encoding="utf-8"))
        except ValueError:
            dumped = {}
        elements = dumped.get("elements") or []
        if elements:
            count = max(count, len(elements))
            lines = [f"{e.get('role', '')} {str(e.get('name', ''))!r} value={str(e.get('value', ''))!r}" for e in elements]
            text += "\n".join(lines[:40])
            (folder / "elements.txt").write_text(text, encoding="utf-8")
    return text, count


def tail(path: Path, limit: int = 1200) -> str:
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8", errors="replace")[-limit:]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", default="dist/drishti-client.exe")
    parser.add_argument("--port", type=int, default=8795)
    args = parser.parse_args(argv)

    folder = ROOT / "client-screen-check"
    folder.mkdir(exist_ok=True)
    plan = folder / "plan.txt"
    plan.write_text(f'open "Notepad"\ntype "{TYPED}"\nclick {FRAME_CENTRE[0]} {FRAME_CENTRE[1]}\ndone "typed and clicked"\n', encoding="utf-8")

    screen = desktop_size()
    frame = frame_size(*screen)
    want = expected_screen(frame, screen)
    print(f"desktop {screen[0]}x{screen[1]}, frame {frame[0]}x{frame[1]}, expected pointer {want}", flush=True)

    brain, handle = wes.start_brain(args.port, folder / "brain.log", plan, provider=wes.PROVIDER)
    problems: list[str] = []
    try:
        host = wes.wait_for_port(args.port, brain)
        if host is None:
            print(tail(folder / "brain.log", 2000), flush=True)
            return 1
        # wait_for_port answers with the host that accepted a connection, not a URL.
        # Handing that to --url is what every run of this check did: the client
        # refused it as an invalid URI and the check measured a program that had
        # already died.
        address = f"ws://{host}:{args.port}/v1/session"
        print(f"brain listening at {address}", flush=True)
        # Away from the expected point first, so a pointer that never moved cannot
        # look like a click that landed correctly.
        move_cursor(0, 0)
        before = cursor()
        code, shot = run_exe(args.exe, address, folder)
        print(f"client exited with {code}", flush=True)
        time.sleep(1.0)

        text, count = element_dump(folder)
        print(f"elements: the reader returned {count} for the front window", flush=True)
        # The first three element lines the model was given, then the rest of the
        # reader's output, so a count with no names behind it is visible as such.
        element_lines = [ln for ln in text.splitlines() if " value=" in ln]
        for line in element_lines[:3]:
            print(f"  {line}", flush=True)
        for line in text.strip().splitlines()[:8]:
            print(f"  {line}", flush=True)
        if count <= 0:
            problems.append("the element reader returned an empty table")

        typed = TYPED in text or TYPED.replace(" ", "") in text.replace(" ", "")
        print(("PASS" if typed else "FAIL") + f": the typed line is in the live UI tree ({TYPED!r})", flush=True)
        if not typed:
            problems.append("the typed line never reached the window")

        if shot is None:
            print("no screenshot: the client drew no window we could capture", flush=True)

        # The mode's promise, measured: the pointer is where it was before the run.
        landed = cursor()
        still = landed == before
        print(
            ("PASS" if still else "FAIL")
            + f": the pointer never moved (was {before} before the run, is {landed} after; "
            f"the frame point maps to {want})",
            flush=True,
        )
        if not still:
            problems.append(f"the pointer moved from {before} to {landed} in background mode")

        rect = window_rect("Notepad")
        inside = rect is not None and rect[0] <= want[0] <= rect[2] and rect[1] <= want[1] <= rect[3]
        print(
            f"the frame point {want} is {'inside' if inside else 'outside'} the Notepad window "
            f"{rect if rect is not None else '(no window found)'}",
            flush=True,
        )

        # The window itself, read back: the one answer a client that posted nothing
        # cannot give. This is the assertion the other two rest on.
        # Polled for a few seconds: Notepad applies the characters on its own thread,
        # and a read that lands a moment early would fail a run that worked.
        shown = window_text("Notepad")
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and not (shown is not None and TYPED in shown):
            time.sleep(0.1)
            shown = window_text("Notepad")
        read_back = shown is not None and TYPED in shown
        print(
            ("PASS" if read_back else "FAIL")
            + f": Notepad's edit holds the typed line read back from the window "
            f"({len(shown) if shown is not None else 'unreadable'} characters)",
            flush=True,
        )
        if not read_back:
            problems.append("Notepad's edit does not hold the typed line when read from the window itself")

        # The client's own log, which is where the mode says how the line reached the app.
        log_path = folder / "client.log"
        log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
        said = "no pointer moved" in log_text
        print(("PASS" if said else "FAIL") + ": the client's log says the line was posted, not sent", flush=True)
        if not said:
            problems.append("the client's log does not say the pointer stayed put")
    finally:
        try:
            brain.terminate()
            brain.wait(timeout=20)
        except Exception:
            brain.kill()
        handle.close()

    if problems:
        for path in (folder / "client.log", folder / "client.out", folder / "client.err", folder / "brain.log"):
            print(f"--- {path.name} (tail) ---", flush=True)
            print(tail(path), flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
