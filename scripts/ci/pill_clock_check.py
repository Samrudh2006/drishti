"""Does the pill's frame clock actually tick in a real window, on a real desktop?

The renderer frames prove the drawing. They prove nothing about the clock, the
paint path or the layered window, and that is the gap this closes: it opens the
real pill, lets the clock paint a thinking mark for a moment, then the download
state, counts the paints, captures the window twice and fails if the two captures
are the same picture.

Run on Windows only, where the pill exists at all.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("DRISHTI_PILL_CAPTURABLE", "1")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="pill-clock", help="folder for the captures")
    parser.add_argument("--seconds", type=float, default=1.2, help="how long to let the clock run")
    args = parser.parse_args(argv)
    if sys.platform != "win32":
        print("SKIP: the pill is a Windows window; nothing to check here")
        return 0
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    from drishti.indicator import IndicatorState, PillIndicator
    from drishti.pill.model import PillModel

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
        pill.show(IndicatorState(state="thinking", detail="open Notepad"))
        model = PillModel()
        model.heard("open Notepad")
        pill._model = model
        before = paints["n"]
        pill._start_clock()
        time.sleep(args.seconds)
        ticks = paints["n"] - before
        # A picture of the real desktop, not of our own draw code: the window is
        # the thing under test, so the screen is the only honest evidence.
        from PIL import ImageGrab

        first = ImageGrab.grab()
        first.save(out / "thinking-1.png")
        time.sleep(0.25)
        second = ImageGrab.grab()
        second.save(out / "thinking-2.png")
        print(f"thinking: {ticks} paints in {args.seconds:.1f}s")
        if ticks < 5:
            print(f"FAIL: the clock painted {ticks} times in {args.seconds:.1f}s, so it is not ticking")
            return 1
        if first.tobytes() == second.tobytes():
            print("FAIL: two captures a quarter second apart are the same picture")
            return 1

        pill.show(IndicatorState(state="downloading", detail="Telugu"))
        time.sleep(0.4)
        ImageGrab.grab().save(out / "downloading.png")
        print(f"download state painted, capture: {out / 'downloading.png'}")
        pill.show(IndicatorState(state="idle"))
        idle_before = paints["n"]
        time.sleep(0.4)
        print(f"idle: {paints['n'] - idle_before} paints in 0.4s (0 means the clock stopped)")
        if paints["n"] - idle_before != 0:
            print("FAIL: the clock kept painting on an idle mark")
            return 1
    finally:
        pill.close()
    print("PASS: the clock ticked while thinking, the picture changed, and it stopped when idle")
    return 0


if __name__ == "__main__":
    sys.exit(main())
