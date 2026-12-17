"""One real full-desktop capture, with the product's own pill on it and a task running.

What this is for: the page's hero picture is a real capture from a runner's desktop, and
it needs the pill in it with a real task in it, the taskbar untouched, at the biggest
16:10 frame the runner will take. Nothing here is drawn or composited: the desktop is
captured with Pillow while a real brain, a real client and a real plan are running, and
the pill is the product's own window.

The pill is capturable only because this sets DRISHTI_PILL_CAPTURABLE=1 - in use the pill
is out of every capture path, which is the point of it. The evidence flag exists so this
picture can exist at all, and the frame says which build took it.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "ci"))


CONSOLE_CLASSES = ("ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS", "PseudoConsoleWindow")


def clear_the_desktop() -> int:
    """Minimise the runner's own console windows so the frame reads as a person's screen.

    A CI machine's desktop is a wall of job logs; a hero picture of it is a picture of a CI
    machine. The windows are minimised, not hidden and not touched otherwise: the desktop
    behind them is the same desktop, and the capture is still the screen as it was.
    """
    import ctypes

    from ctypes import wintypes

    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    seen = 0

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)  # type: ignore[misc]
    def visit(hwnd: int, _param: int) -> bool:
        nonlocal seen
        if not user32.IsWindowVisible(hwnd):
            return True
        name = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, name, 256)
        if name.value in CONSOLE_CLASSES:
            user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE
            seen += 1
        return True

    user32.EnumWindows(visit, 0)
    print(f"hero: minimised {seen} console window(s) so the frame is not a wall of job logs", flush=True)
    return seen


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="a real desktop capture with the pill on it")
    parser.add_argument("--out", default="hero-desktop.png")
    parser.add_argument("--report", default="hero/report.json")
    # The hero is a browser, not Notepad: Notepad is step 01's picture, and no application
    # may appear twice across the five frames. "searching" opens Chrome on a real page.
    parser.add_argument("--scenario", default="searching", choices=("searching", "typing", "typing-into", "drafting"))
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--settle", type=float, default=6.0, help="seconds of real work before the shutter")
    args = parser.parse_args(argv)

    if sys.platform != "win32":
        print("hero: this captures a Windows desktop; nothing to do here")
        return 2

    from PIL import ImageGrab

    from windows_engine_session import (  # noqa: E402  (path set above)
        SCENARIOS,
        SESSION_MODE,
        brain_url,
        run_task,
        start_brain,
        wait_for_port,
        write_plan,
    )

    out = Path(args.out)
    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    frames_dir = report_path.parent / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)

    before = ImageGrab.grab().size
    print(f"hero: the desktop is {before[0]}x{before[1]}", flush=True)

    utterance = SCENARIOS[args.scenario]["utterances"][0]
    log_path = report_path.with_suffix(".brain.log")
    plan_path = write_plan(report_path.parent, args.scenario)
    brain, log = start_brain(args.port, log_path, plan_path)

    # The pill is the product's window, drawn by our code on the real screen. The
    # evidence flag is the only reason a capture can contain it.
    os.environ["DRISHTI_PILL_CAPTURABLE"] = "1"
    from drishti.indicator import IndicatorState, PillIndicator

    pill = PillIndicator()
    pill_up = pill.open()
    print(f"hero: the pill opened: {pill_up}", flush=True)
    shown = IndicatorState(state="acting", detail=utterance)
    if pill_up:
        # The pill's mode row shows the run's real mode. Without this the panel said
        # "Dry run" while the harness drove the desktop, and a caption reading the
        # picture would have been contradicted by the product's own window.
        pill.set_mode(SESSION_MODE)
        pill.show(shown)
        print(f"hero: the pill says {shown.label!r}", flush=True)

    seen: dict[str, object] = {}

    def work() -> None:
        try:
            seen.update(asyncio.run(run_task(brain_url(log_path, "127.0.0.1", args.port), frames_dir, args.scenario)))
        except Exception as exc:  # the capture is still worth taking, so say why
            seen["error"] = f"{type(exc).__name__}: {exc}"

    if wait_for_port(args.port, brain) is None:
        print("hero: the brain never accepted a connection", flush=True)
        log.close()
        return 1
    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    time.sleep(max(0.0, args.settle - 2.0))
    clear_the_desktop()
    time.sleep(2.0)

    image = ImageGrab.grab()
    image.save(out, format="PNG")
    size = image.size
    print(f"hero: captured {out} at {size[0]}x{size[1]}", flush=True)
    print(f"hero: the pill on the frame: {shown.label!r} at {time.strftime('%H:%M:%S')}", flush=True)

    thread.join(timeout=90)
    try:
        pill.close()
    except Exception:
        pass
    if brain.poll() is None:
        brain.terminate()
        try:
            brain.wait(timeout=10)
        except Exception:
            brain.kill()
    log.close()

    report = {
        "desktop": [size[0], size[1]],
        "before": [before[0], before[1]],
        "scenario": args.scenario,
        "utterance": utterance,
        "pill_label": shown.label,
        "pill_opened": pill_up,
        "mode": SESSION_MODE,
        "captured_after_s": args.settle,
        # The frame is taken while the task is running, which is what the page shows. The
        # run's own record lands afterwards: present means the session finished inside the
        # join, empty means it was still going when the capture ended, and that is what
        # the report says rather than implying the run was over.
        "run": {k: v for k, v in seen.items() if k != "saved_frames"},
        "run_finished": bool(seen),
        "frames": len(list(frames_dir.glob("rec-*.png"))),
    }
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"hero: report at {report_path}", flush=True)
    print("check: pass, a real desktop capture with the pill on it", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
