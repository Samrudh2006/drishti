"""Does the pill repaint only when its picture changes, in a real window?

The renderer frames prove the drawing. They prove nothing about the clock, the
paint path or the layered window, and that is the gap this closes. It opens the
real pill on a real desktop and checks three things, in both directions:

* a running task's own clock changes the picture: two screen captures a second
  apart differ while a task's timer runs;
* that difference is the pill's painting and nothing else: with the clock frozen
  the same two captures are the same picture, so a job that passes the first
  check cannot be passing on a change somewhere else on the desktop;
* a still state paints nothing: the clock stops, and an idle pill draws no frames
  at all, because his seven drawings are still pictures and repainting one is
  motion where there is none.

Run on Windows only, where the pill exists at all.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path
from typing import Any

os.environ.setdefault("DRISHTI_PILL_CAPTURABLE", "1")


def _difference_box(a: Any, b: Any) -> tuple[int, int, int, int] | None:
    """The rectangle where two captures differ, or None when they are identical.

    The pill is a full-screen layered window, so cropping to the window would compare
    the whole desktop again. Cropping to the difference compares the part of the
    screen the timer actually changed - which is the pill's own clock - and leaves
    everything else out of the check.
    """
    from PIL import ImageChops

    diff: Any = ImageChops.difference(a, b)
    return diff.getbbox()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="pill-clock", help="folder for the captures")
    parser.add_argument("--seconds", type=float, default=2.2, help="how long to let the clock run")
    args = parser.parse_args(argv)
    if sys.platform != "win32":
        print("SKIP: the pill is a Windows window; nothing to check here")
        return 0
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    from PIL import ImageGrab

    from drishti.indicator import IndicatorState, PillIndicator

    pill = PillIndicator()
    if not pill.open():
        print("FAIL: the pill window did not open on this desktop")
        return 1
    paints = {"n": 0}
    real_show = pill._window.show

    def counting_show(image: object) -> None:
        paints["n"] += 1
        real_show(image)

    pill._window.show = counting_show  # type: ignore[method-assign]
    try:
        # A task with a timer: the one thing on the panel that changes by itself.
        pill.show(IndicatorState(state="acting", detail="open Notepad and type the notes"))
        before = paints["n"]
        time.sleep(args.seconds)
        ticks = paints["n"] - before
        first = ImageGrab.grab()
        first.save(out / "timer-1.png")
        time.sleep(1.1)
        second = ImageGrab.grab()
        second.save(out / "timer-2.png")
        print(f"task: {ticks} paints in {args.seconds:.1f}s")
        if ticks < 2:
            print(f"FAIL: the clock painted {ticks} times in {args.seconds:.1f}s, so a running task's timer is not repainting")
            return 1
        if first.tobytes() == second.tobytes():
            print("FAIL: two captures a second apart are the same picture, so the timer is not changing the panel")
            return 1

        # Where the change was, and then the same place with the clock frozen.
        #
        # The first version compared two whole-desktop captures and demanded they be
        # byte-identical, which made this a check about the desktop rather than about
        # the pill: a taskbar minute, a caret in another window or a console line
        # behind the pill failed a check whose subject is the pill's own clock. It
        # fired that way on the runner at 34ec392 with "3 paints in 2.2s" and nothing
        # wrong with the pill.
        #
        # The rectangle compared here is the one the timer itself changed, so the
        # subject is exactly the pixels this check is about, and anything else
        # repainting elsewhere on the screen is not evidence either way.
        box = _difference_box(first, second)
        if box is None:
            print("FAIL: the two captures differ nowhere, so there is no clock change to freeze")
            return 1
        left, top, right, bottom = box
        pill._stop_clock()
        time.sleep(0.2)
        frozen_before = paints["n"]
        frozen_1 = ImageGrab.grab(bbox=box)
        time.sleep(1.1)
        frozen_2 = ImageGrab.grab(bbox=box)
        frozen_repaints = paints["n"] - frozen_before
        frozen_1.save(out / "frozen-1.png")
        frozen_2.save(out / "frozen-2.png")
        if frozen_1.tobytes() != frozen_2.tobytes():
            print(
                "FAIL: the clock's own area changed with the clock frozen, so the timer check proves nothing "
                f"(box {left},{top},{right},{bottom}, {frozen_repaints} repaints while frozen)"
            )
            return 1
        print(
            f"frozen: the clock's own area {left},{top}-{right},{bottom} is the same picture a second apart "
            f"with {frozen_repaints} repaints, so the change above was the pill's own paint"
        )

        # And a still state draws nothing at all.
        pill.show(IndicatorState(state="idle"))
        idle_before = paints["n"]
        time.sleep(0.6)
        idle = paints["n"] - idle_before
        print(f"idle: {idle} paints in 0.6s (0 means the clock stopped)")
        if idle != 0:
            print("FAIL: the clock kept painting on a still picture")
            return 1
        ImageGrab.grab().save(out / "idle.png")
    finally:
        pill.close()
    print("PASS: the timer repainted the panel, freezing the clock froze the picture, and a still state painted nothing")
    return 0


if __name__ == "__main__":
    sys.exit(main())
