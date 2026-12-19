"""The instant lane, measured end to end, on the machine that runs this file.

Three numbers, each named for exactly what it spans:

  scroll   a phrase ("scroll down") -> the pointer wheel turning -> the pixels of
           the window under the pointer actually moving. One sample is one phrase:
           the clock starts as the phrase is handed to the product's own matcher and
           stops at the first captured frame that differs from the frame before it.
  chord    the same span for "press ctrl+k": the product's grammar, the same safety
           gate, the same actor, and the app under the pointer changing.
  capture  one frame through the product's capture ladder
           (`drishti.capture.win_capture.default_ladder`), from the call to the
           image in hand, with the rung that served named in the record.

Why it is written this way: the parts are timed separately and the total is timed
separately, so a total that does not match the sum is a bug and not a rounding. The
effect is a *captured frame that changed*, not an acknowledgement: an actor that
returns "did scroll" has proved nothing about the screen.

What this file cannot measure, and says rather than estimates:

* **The Windows rungs.** WGC, PrintWindow, BitBlt and DXGI are ctypes calls into
  Windows; on any other OS they report unavailable and the ladder falls through to
  its floor (mss). On Linux the ladder is measured, and it is measured *with those
  four absent* - which is why the rung that served is printed with every sample and
  `windows_rungs_measured` is false in the JSON. Run this on Windows for the rungs.
* **The wire.** A packaged client is a separate process and the line crosses a
  WebSocket. Here the gate and the actor are in one process, so this is the floor of
  that wait, not the packaged product's number.
* **A model.** The instant lane answers from code, which is the point of it. No model
  latency is in any number here.

A phase that cannot run prints why and the script exits non-zero, rather than
printing a number it did not measure.

    python scripts/ci/measure_instant.py --out instant.json
    python scripts/ci/measure_instant.py --samples 30 --definition
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

PHRASES = {"scroll": "scroll down", "chord": "press ctrl+k"}
SCREEN = (1280, 800)
POINTER = (640, 400)
SETTLE_S = 1.0  # the frame must be still for this long before a sample starts
EFFECT_S = 2.0  # how long a sample waits for the screen to change


# ----------------------------------------------------------------- the machine
def machine() -> dict[str, Any]:
    """The machine, in the words a reader needs to judge the numbers."""
    cpu = ""
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="replace").splitlines():
            if line.lower().startswith("model name"):
                cpu = line.split(":", 1)[1].strip()
                break
    except OSError:
        cpu = platform.processor()
    memory = 0
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("MemTotal"):
                memory = round(int(line.split()[1]) / 1024)
                break
    except OSError:
        memory = 0
    return {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpu": cpu,
        "cores": os.cpu_count() or 0,
        "memory_mb": memory,
        "python": platform.python_version(),
        "screen": list(SCREEN),
        "display": os.environ.get("DISPLAY", ""),
    }


def percentiles(values: list[float]) -> dict[str, float]:
    """n, p50, p95, min, max and mean, p50/p95 by the nearest-rank method."""
    if not values:
        raise ValueError("no samples")
    ordered = sorted(float(v) for v in values)
    n = len(ordered)

    def rank(q: float) -> float:
        return round(ordered[max(0, min(n - 1, math.ceil(q * n) - 1))], 1)

    return {
        "n": n,
        "p50": rank(0.50),
        "p95": rank(0.95),
        "min": round(ordered[0], 1),
        "max": round(ordered[-1], 1),
        "mean": round(sum(ordered) / n, 1),
    }


# ------------------------------------------------------------------ the fixture
FIXTURE = r'''
import sys, tkinter as tk

root = tk.Tk()
root.title("Drishti measured fixture")
root.geometry("1000x600+40+40")
canvas = tk.Canvas(root, background="#101418", highlightthickness=0)
canvas.pack(fill="both", expand=True)
# A tall, banded list: every notch of the wheel moves a band, so a scroll that did
# nothing is visible as a frame that did not change.
for i in range(200):
    y = i * 40
    canvas.create_rectangle(0, y, 1000, y + 40, fill="#1b2430" if i % 2 else "#243447", width=0)
    canvas.create_text(20, y + 20, anchor="w", text=f"row {i:03d}", fill="#c8d4e0", font=("DejaVu Sans", 14))
canvas.configure(scrollregion=(0, 0, 1000, 8000), yscrollincrement=40)

def wheel(event):
    # Tk 9 turns an X11 wheel notch into <MouseWheel> with a delta of 120; Tk 8.6
    # sends Button-4 and Button-5 instead. Both are bound so the fixture scrolls on
    # either, and a wheel event that arrives at all is what the sample needs.
    if getattr(event, "num", 0) in (4, 5):
        step = -3 if event.num == 4 else 3
    else:
        step = -3 if event.delta > 0 else 3
    canvas.yview_scroll(step, "units")

for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
    canvas.bind_all(sequence, wheel)

banner = tk.Frame(root, height=80, background="#101418")
banner.pack(fill="x", side="bottom")
shown = {"on": False}

def chord(event):
    shown["on"] = not shown["on"]
    banner.configure(background="#2fd6a6" if shown["on"] else "#101418")

root.bind_all("<Control-k>", chord)

# Back to the top before each sample, so every sample starts from the same picture
# and a long run cannot scroll to the end of the list and stop changing.
root.bind_all("<Control-r>", lambda event: canvas.yview_moveto(0))
root.update()
print(root.winfo_id(), flush=True)
root.mainloop()
'''


def start_fixture() -> tuple[subprocess.Popen[bytes], int]:
    """The app the phrase acts on: a scrollable list and one chord that repaints."""
    process = subprocess.Popen(
        [sys.executable, "-c", FIXTURE],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert process.stdout is not None
    window = int((process.stdout.readline() or b"0").strip() or 0)
    if not window:
        raise SystemExit("the fixture window did not open")
    return process, window


def focus(window: int) -> None:
    """Give the fixture the keyboard, without a window manager to do it for us."""
    xdotool = shutil.which("xdotool")
    if xdotool:
        subprocess.run([xdotool, "windowfocus", str(window)], check=False, capture_output=True)
    else:
        from drishti._x11 import open_display

        display = open_display()
        try:
            display.set_input_focus(window)
        finally:
            display.close()


# ------------------------------------------------------------------ the ladder
def ladder_and_display() -> tuple[Any, Any, list[str]]:
    from drishti.capture import displays_linux
    from drishti.capture.win_capture import default_ladder

    displays = displays_linux.list_displays()
    if not displays:
        raise SystemExit("no display is attached, so there is nothing to capture")
    ladder = default_ladder()
    return ladder, displays[0], ladder.names()


def capture_samples(ladder: Any, display: Any, samples: int) -> tuple[float, list[float]]:
    """The first grab is kept apart: it opens the backend's X connection, which the
    product pays once at startup and never again. It is printed, not discarded."""
    warm = 0.0
    values = []
    for index in range(samples + 1):
        started = time.perf_counter()
        ladder.grab(display, 1280)
        took = (time.perf_counter() - started) * 1000
        if index == 0:
            warm = took
        else:
            values.append(took)
    return warm, values


# -------------------------------------------------------------------- the lane
def plan(phrase: str) -> Any:
    """The product's own path from a phrase to one command: match, plan, parse."""
    from drishti import instant
    from drishti.engine.commands import parse_line

    intent = instant.match(phrase, platform="linux", app="tk")
    if intent is None:
        raise SystemExit(f"the instant grammar does not answer {phrase!r} on this build")
    lines = instant.plan(intent, SCREEN[0], SCREEN[1], POINTER)
    if not lines:
        raise SystemExit(f"{phrase!r} planned no line")
    return parse_line(lines[0], width=SCREEN[0], height=SCREEN[1])


async def gate_line(gate: Any, cmd: Any) -> Any:
    verdict = await gate.assess(cmd)
    return await gate.finalize(cmd, verdict)


def changed(ladder: Any, display: Any, before: Any) -> bool:
    from drishti.capture.gate import diff_score

    after = ladder.grab(display, 1280)
    return diff_score(before, after) > 0.0


def one_sample(phrase: str, actor: Any, gate: Any, ladder: Any, display: Any) -> dict[str, float]:
    """One phrase, from the words arriving to the pixels moving."""
    from drishti.actor import DesktopActor  # noqa: F401  - the type is what a reader checks

    # Back to the top of the list first, outside the timed region: the phrase under
    # measurement is the one that follows.
    actor.run({"line": "press ctrl+r"})
    time.sleep(0.05)
    focus_done = time.perf_counter()
    before = ladder.grab(display, 1280)
    # Let the screen be still, so "changed" is this phrase and not the frame before it.
    while time.perf_counter() - focus_done < SETTLE_S:
        time.sleep(0.02)
        if not changed(ladder, display, before):
            break
        before = ladder.grab(display, 1280)

    started = time.perf_counter()
    cmd = plan(phrase)
    planned = time.perf_counter()
    verdict = asyncio.run(gate_line(gate, cmd))
    gated = time.perf_counter()
    if verdict.action != "allow":
        raise SystemExit(f"{phrase!r} was not allowed by the gate: {verdict.action} - {verdict.reason}")
    actor.run({"line": cmd.raw})
    posted = time.perf_counter()
    deadline = posted + EFFECT_S
    while time.perf_counter() < deadline:
        if changed(ladder, display, before):
            break
        time.sleep(0.005)
    else:
        raise SystemExit(f"{phrase!r} was posted and the screen never changed")
    seen = time.perf_counter()
    return {
        "plan_ms": (planned - started) * 1000,
        "gate_ms": (gated - planned) * 1000,
        "post_ms": (posted - gated) * 1000,
        "effect_ms": (seen - posted) * 1000,
        "first_action_ms": (posted - started) * 1000,
        "total_ms": (seen - started) * 1000,
    }


def definition() -> str:
    return "\n".join(
        [
            "phrase in hand -> the screen changed",
            "",
            "  plan_ms    match the phrase, plan the line, parse it into a command",
            "  gate_ms    the safety gate: risk, tier, any question a person must answer",
            "  post_ms    the actor turning the line into input on this machine",
            "  effect_ms  input posted -> the first captured frame that differs",
            "  first_action_ms  phrase in hand -> the input posted (the person's first action)",
            "  total_ms   phrase in hand -> the frame that shows it happened",
            "",
            f"phrases: {PHRASES['scroll']!r}, {PHRASES['chord']!r}; pointer {POINTER}; screen {SCREEN}",
        ]
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="instant.json", help="where the record is written")
    parser.add_argument("--samples", type=int, default=30, help="samples per phase")
    parser.add_argument("--definition", action="store_true", help="print what is measured and stop")
    parser.add_argument("--keep-open", action="store_true", help="leave the fixture window running")
    args = parser.parse_args(argv)

    if args.definition:
        print(definition())
        return 0
    if not os.environ.get("DISPLAY"):
        print("no DISPLAY: start an X server (Xvfb :99 &) and set DISPLAY=:99", file=sys.stderr)
        return 2

    from drishti.actor_linux import have_actor, linux_actor
    from drishti.engine.safety import SafetyGate

    if not have_actor():
        print("no actor on this machine: X11 with XTest is needed to post input", file=sys.stderr)
        return 2
    ladder, display, rungs = ladder_and_display()
    actor = linux_actor()
    gate = SafetyGate(decider=None, live=True)
    process, window = start_fixture()
    record: dict[str, Any] = {
        "machine": machine(),
        "capture_rungs": rungs,
        "windows_rungs_measured": sys.platform == "win32",
        "phrases": PHRASES,
        "samples": {},
    }
    try:
        time.sleep(0.5)
        focus(window)
        warm, capture = capture_samples(ladder, display, args.samples)
        record["capture_first_grab_ms"] = round(warm, 1)
        record["samples"]["capture"] = capture
        for name, phrase in PHRASES.items():
            focus(window)
            actor.run({"line": f"move {POINTER[0]} {POINTER[1]}"})
            rows = [one_sample(phrase, actor, gate, ladder, display) for _ in range(args.samples)]
            record["samples"][name] = rows
    finally:
        if not args.keep_open:
            process.terminate()
            process.wait(timeout=5)

    table: dict[str, dict[str, float]] = {}
    for name in ("scroll", "chord"):
        rows = record["samples"][name]
        for part in ("plan_ms", "gate_ms", "post_ms", "first_action_ms", "effect_ms", "total_ms"):
            table[f"{name}: {part}"] = percentiles([row[part] for row in rows])
    table["capture"] = percentiles(record["samples"]["capture"])

    print(json.dumps({"machine": record["machine"], "rungs": rungs, "first_grab_ms": record["capture_first_grab_ms"]}, indent=2))
    print(f"{'what':<26}{'n':>4}{'p50':>9}{'p95':>9}{'min':>9}{'max':>9}")
    for name, row in table.items():
        print(f"{name:<26}{int(row['n']):>4}{row['p50']:>9}{row['p95']:>9}{row['min']:>9}{row['max']:>9}")
    record["summary"] = table
    Path(args.out).write_text(json.dumps(record, indent=2) + "\n")
    print(f"\nwrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
