"""The packaged client, on a real Windows desktop, typing and clicking.

Two things are checked, and neither is a unit test:

1. The exe opens Notepad, types a known string, and the string is in the window
   afterwards - read back from the live UI tree, not from our own log.
2. A click the model writes in FRAME coordinates lands on the SCREEN point that
   frame corresponds to. The desktop is larger than the frame cap, so the frame
   the client sends is downscaled, which is the case the defect was in: on a
   1920x1080 desktop a click at frame (640, 360) must move the pointer to
   (960, 540), not to (640, 360).

The expected point is computed from the desktop size this run actually has, so a
runner at a different resolution still checks the right arithmetic.

    python scripts/ci/client_screen_check.py --exe dist/drishti-client.exe

Exit code 0 only when both checks pass; each prints PASS or FAIL with what it saw.
"""

from __future__ import annotations

import argparse
import ctypes
import os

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


def desktop_size() -> tuple[int, int]:
    user32 = ctypes.windll.user32
    return int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))


def cursor() -> tuple[int, int]:
    class POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    point = POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(point))
    return int(point.x), int(point.y)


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


def element_dump() -> str:
    out = subprocess.run(
        [sys.executable, "-m", "drishti", "elements", "--dump"],
        cwd=str(ROOT), capture_output=True, text=True, timeout=60,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
    )
    return (out.stdout or "") + (out.stderr or "")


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
        address = wes.wait_for_port(args.port, brain)
        if address is None:
            print((folder / "brain.log").read_text(encoding="utf-8", errors="replace")[-2000:])
            return 1
        print(f"brain listening at {address}", flush=True)
        before = cursor()
        client = subprocess.run(
            [str(ROOT / args.exe), "--url", address, "--mode", "drive", "--utterance", "open Notepad, type the check line, then click the middle of the screen", "--seconds", "25"],
            cwd=str(ROOT), capture_output=True, text=True, timeout=120,
            env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        )
        (folder / "client.log").write_text((client.stdout or "") + (client.stderr or ""), encoding="utf-8")
        time.sleep(1.0)

        dump = element_dump()
        (folder / "elements.txt").write_text(dump, encoding="utf-8")
        typed = TYPED in dump or TYPED.replace(" ", "") in dump.replace(" ", "")
        print(("PASS" if typed else "FAIL") + f": the typed line is in the live UI tree ({TYPED!r})", flush=True)
        if not typed:
            problems.append("the typed line never reached the window")

        landed = cursor()
        ok = landed == want
        print(("PASS" if ok else "FAIL") + f": the click landed at {landed}, expected {want} (pointer was {before} before)", flush=True)
        if not ok:
            problems.append(f"the click landed at {landed} instead of {want}")
    finally:
        try:
            brain.terminate()
            brain.wait(timeout=20)
        except Exception:
            brain.kill()
        handle.close()

    if problems:
        for name in ("client.log", "brain.log", "elements.txt"):
            path = folder / name
            if path.exists():
                print(f"--- {name} (tail) ---")
                print(path.read_text(encoding="utf-8", errors="replace")[-1500:])
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
