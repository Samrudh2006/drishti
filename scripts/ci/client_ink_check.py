"""Photograph the desktop while the client's ink is up, and look for it there.

The claim this checks is the one the product needs: a draw line sent to the packaged client
puts ink on a real screen. Nothing here can be satisfied by a unit test - the client is
launched as a real process, the desktop is really captured, and the pixels are read back at
the coordinates the client printed. A screenshot is saved next to this script's output so a
person can look at it too.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from pathlib import Path

INK = (194, 64, 46)  # KUMKUM, the stroke colour the ink layer draws a box with
TOLERANCE = 60


def _flag(argv: list[str], name: str, default: str) -> str:
    for arg in argv:
        if arg.startswith(f"--{name}="):
            return arg.split("=", 1)[1]
    return default


def _find_exe(argv: list[str]) -> str:
    given = _flag(argv, "exe", "")
    if given:
        return given
    found = list(Path("dist").glob("*.exe")) + list(Path(".").glob("Drishti*.exe"))
    if not found:
        raise SystemExit("ink-check: no client executable to run (pass --exe=PATH)")
    return str(found[0])


def _shot(path: Path) -> object:
    from PIL import ImageGrab

    image = ImageGrab.grab(all_screens=True)
    image.save(path)
    return image


def main(argv: list[str]) -> int:
    exe = _find_exe(argv)
    out = Path(_flag(argv, "ink-out", os.environ.get("DRISHTI_INK_OUT", "ink-check.png")))
    log = Path(_flag(argv, "log-out", "ink-check.log"))
    if log.exists():
        log.unlink()
    env = dict(os.environ)
    env.setdefault("DRISHTI_INK_HOLD", "25")
    # The packaged build is windowed: it has no stdout at all, so its sentences go to a
    # file. Reading the file is the only way to learn where it drew.
    print(f"ink-check: launching {exe} --ink-check --log {log}", flush=True)
    proc = subprocess.Popen([exe, "--ink-check", "--log", str(log)], env=env)
    box: tuple[int, int, int, int] | None = None
    deadline = time.time() + 45
    seen: list[str] = []
    try:
        while time.time() < deadline:
            if log.exists():
                for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
                    if line in seen:
                        continue
                    seen.append(line)
                    print(line, flush=True)
                    if line.startswith("ink-check: box edges"):
                        numbers = [int(n) for n in re.findall(r"\d+", line)]
                        if len(numbers) == 4:
                            box = (numbers[0], numbers[1], numbers[2], numbers[3])
            if box is not None:
                break
            if proc.poll() is not None:
                break
            time.sleep(0.5)
        if box is None:
            # Say what the process did: a fast exit with an empty log is a different
            # fault from a window that never painted, and the two were indistinguishable
            # the first time this ran.
            code = proc.poll()
            if proc.poll() is None:
                code = "still running"
            said = log.read_text(encoding="utf-8", errors="replace").strip() if log.exists() else ""
            print(f"check: fail, the client never said where it drew (exit {code}, log {len(said)} chars)", flush=True)
            if said:
                print(said, flush=True)
            return 1
        time.sleep(3)  # let the window paint before the shutter
        image = _shot(out)
        print(f"ink-check: photographed the desktop into {out}", flush=True)
        left, right, top, bottom = box

        def inked(x: int, y: int) -> bool:
            if x < 0 or y < 0 or x >= image.width or y >= image.height:
                return False
            r, g, b = image.getpixel((x, y))[:3]
            return abs(r - INK[0]) < TOLERANCE and abs(g - INK[1]) < TOLERANCE and abs(b - INK[2]) < TOLERANCE

        hits = 0
        # The stroke sits on the rectangle's edge, so look a few pixels either side of it
        # rather than at one exact row: a one-pixel miss is not a missing box.
        for x in range(left, right + 1, 2):
            for y in range(top - 3, top + 4):
                if inked(x, y):
                    hits += 1
                    break
            for y in range(bottom - 3, bottom + 4):
                if inked(x, y):
                    hits += 1
                    break
        for y in range(top, bottom + 1, 2):
            for x in range(left - 3, left + 4):
                if inked(x, y):
                    hits += 1
                    break
            for x in range(right - 3, right + 4):
                if inked(x, y):
                    hits += 1
                    break
        print(f"ink-check: {hits} ink pixels on the box edges of {box}", flush=True)
        if hits < 40:
            print("check: fail, the box was drawn but no ink is at those pixels", flush=True)
            return 1
        print("check: pass, ink from the packaged client is on the real screen", flush=True)
        return 0
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
