"""Measured latency and targeting accuracy, on a real Windows desktop.

Four numbers, each named for exactly what it spans, all measured on the machine
that runs this file (a GitHub-hosted windows-latest runner in CI):

  click   the client's by-name path for one control: read the foreground
          window's UI Automation tree, match the name, send the click, read the
          pointer back at the control. From the call that starts the read to the
          pointer arriving within 8 px of the control's centre.
  type    the client's type line: focus the window, put the caret in it, send
          the line as unicode key events, wait for the edit control to hold all
          of it. From the call that issues the line to the read-back showing it.
  plan    capture to plan: one screen capture through the product's capture
          backend, one frame and one instruction over loopback to the brain, and
          the first command arriving back at the client. The provider is the
          scripted one, so this contains no model inference and is a floor.
  accuracy  by-name targeting: clicks issued by name at distinct controls in one
          window with deliberate near-duplicates; the control that was named has
          to run its own click handler, which writes its own name to a file. The
          figure is that count, not a model's judgement.

Every number is printed with its n, p50, p95 (nearest rank), min and max, and
with the machine it was measured on. Nothing here invents a number: a phase that
cannot run prints why and the script exits non-zero.

    python scripts/ci/measure_latency.py --out latency.json
    python scripts/ci/measure_latency.py --self-check   # no desktop needed
"""

from __future__ import annotations

import argparse
import asyncio
import ctypes
import json
import math
import os
import platform
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

CAPTURE_EDGE = 960
FRAME = (960, 600)
TYPED_LINE = "drishti type sample {n:02d} of the run kq"

# The window's controls. The near-duplicates are deliberate: "Save", "Save as",
# "Save all" and "Save and close" all contain "Save", and "Accept all" is carried
# by both a button and a label, which is the tie a wrong matcher loses.
TARGETS = (
    "Save", "Save as", "Save all", "Save and close", "Discard",
    "Cancel", "Apply", "Continue", "Back", "Next",
    "Finish", "Accept all", "Reject all", "Settings", "Advanced settings",
    "Reset", "Restore defaults", "Export", "Import", "Close",
)
ABSENT = ("This control does not exist 7f3a", "Delete everything 9c1d", "Publish to production 4b2e")

WINDOW = r"""
param([string]$Clicks)
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$script:clicks = $Clicks
$form = New-Object System.Windows.Forms.Form
$form.Text = 'Drishti measured targets'
$form.Width = 640
$form.Height = 420
$form.TopMost = $true
$form.StartPosition = 'CenterScreen'
$names = @(__NAMES__)
for ($i = 0; $i -lt $names.Count; $i++) {
  $b = New-Object System.Windows.Forms.Button
  $b.Text = $names[$i]
  $b.Width = 140
  $b.Height = 30
  $b.Left = 20 + (($i % 4) * 150)
  $b.Top = 20 + ([math]::Floor($i / 4) * 40)
  $b.Add_Click({ param($s, $e) [System.IO.File]::AppendAllText($script:clicks, "$($s.Text)`n") })
  $form.Controls.Add($b)
}
$label = New-Object System.Windows.Forms.Label
$label.Text = 'Accept all'
$label.AccessibleName = 'Accept all'
$label.Left = 20
$label.Top = 250
$label.Width = 300
$form.Controls.Add($label)
$form.Add_Shown({ $form.Activate() })
[System.Windows.Forms.Application]::Run($form)
"""


def percentiles(values: list[float]) -> dict[str, float]:
    """n, p50, p95, min, max and mean, p50/p95 by the nearest-rank method."""
    if not values:
        raise ValueError("no samples")
    ordered = sorted(float(v) for v in values)
    n = len(ordered)

    def rank(q: float) -> float:
        index = max(0, min(n - 1, math.ceil(q * n) - 1))
        return round(ordered[index], 1)

    return {
        "n": n,
        "p50": rank(0.50),
        "p95": rank(0.95),
        "min": round(ordered[0], 1),
        "max": round(ordered[-1], 1),
        "mean": round(sum(ordered) / n, 1),
    }


def machine() -> dict[str, Any]:
    """The machine, in the words a reader needs to judge the numbers."""
    width = height = 0
    try:
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        width, height = int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))
    except Exception:
        pass
    ram = 0
    try:
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_uint32), ("dwMemoryLoad", ctypes.c_uint32),
                ("ullTotalPhys", ctypes.c_uint64), ("ullAvailPhys", ctypes.c_uint64),
                ("ullTotalPageFile", ctypes.c_uint64), ("ullAvailPageFile", ctypes.c_uint64),
                ("ullTotalVirtual", ctypes.c_uint64), ("ullAvailVirtual", ctypes.c_uint64),
                ("ullAvailExtendedVirtual", ctypes.c_uint64),
            ]

        status = MEMORYSTATUSEX()
        status.dwLength = ctypes.sizeof(status)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))  # type: ignore[attr-defined]
        ram = int(status.ullTotalPhys // (1024 * 1024))
    except Exception:
        pass
    return {
        "platform": platform.platform(),
        "processor": platform.processor() or platform.machine(),
        "cores": os.cpu_count(),
        "ram_mb": ram,
        "python": platform.python_version(),
        "screen": f"{width}x{height}",
        "image_os": os.environ.get("ImageOS", ""),
        "image_version": os.environ.get("ImageVersion", ""),
        "runner": os.environ.get("RUNNER_NAME", ""),
        "network": "none: the provider is scripted and every socket is loopback",
    }


# ------------------------------------------------------------------ click


def click_once(name: str) -> dict[str, Any]:
    """One by-name click, timed in its parts, through the client's own path."""
    from drishti.client import byname, dpi, win_input
    from drishti.structure.uia_win import read_elements

    start = time.perf_counter()
    elements = read_elements()
    aimed = time.perf_counter()
    found = byname.find(elements, name)
    element = found.element
    if element is None or element.rect is None:
        return {"name": name, "found": False, "total": found.total}
    rect = element.rect
    x, y = rect.x + rect.width // 2, rect.y + rect.height // 2
    screen = dpi.desktop()
    win_input.click(x, y, (screen.x, screen.y, screen.width, screen.height))
    at = win_input.pointer_within(x, y)
    end = time.perf_counter()
    return {
        "name": name,
        "found": True,
        "landed": at is not None and abs(at[0] - x) <= 8 and abs(at[1] - y) <= 8,
        "total": found.total,
        "aim_ms": round((aimed - start) * 1000.0, 1),
        "click_ms": round((end - aimed) * 1000.0, 1),
        "ms": round((end - start) * 1000.0, 1),
        "at": at,
        "target": [x, y],
        "role": element.role,
    }


# ------------------------------------------------------------------- type


def type_once(actor: Any, line: str) -> dict[str, float]:
    """One type line, then the same work in its parts, each timed on its own call.

    The total is the product's own line, exactly as a person's request runs it:
    focus the window, put the caret in it, send the keys, settle, read the field
    back. The parts are measured on a second line with the same actor, because
    the actor does not report where inside its line the time went:

      focus     bring the window forward and move the pointer into it
      keys      send the line as unicode key events, plus the actor's fixed settle
      readback  the poll that reads the field back and compares it

    Each part is a measurement, not a subtraction: a reader can see that the
    parts add up to about the total, and no part is inferred from the others.
    """
    start = time.perf_counter()
    actor.run({"line": f'type "{line}"'})
    total = round((time.perf_counter() - start) * 1000.0, 1)

    other = f"{line} parts"
    begin = time.perf_counter()
    actor._focus(actor.window)
    actor._click_inside(actor.window)
    focus = round((time.perf_counter() - begin) * 1000.0, 1)

    begin = time.perf_counter()
    actor.run({"line": f'type "{other}"', "preserve_focus": True})
    keys = round((time.perf_counter() - begin) * 1000.0, 1)

    begin = time.perf_counter()
    actor._read_back(other)
    readback = round((time.perf_counter() - begin) * 1000.0, 1)
    return {"total": total, "focus": focus, "keys": keys, "readback": readback}


# -------------------------------------------------------------- the window


def start_window(folder: Path) -> tuple[subprocess.Popen[bytes], Path]:
    clicks = folder / "clicks.txt"
    clicks.write_text("", encoding="utf-8")
    script = folder / "targets.ps1"
    script.write_text(WINDOW.replace("__NAMES__", ",".join(f"'{name}'" for name in TARGETS)), encoding="utf-8")
    proc = subprocess.Popen(
        ["powershell", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-File", str(script), str(clicks)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return proc, clicks


def last_line(path: Path) -> str:
    try:
        lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    except OSError:
        return ""
    return lines[-1] if lines else ""


def wait_for_line(path: Path, previous: str, seconds: float = 1.5) -> str:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        current = last_line(path)
        if current != previous:
            return current
        time.sleep(0.02)
    return last_line(path)


def accuracy(clicks: Path) -> dict[str, Any]:
    """Each named control has to run its own handler; each absent name must click nothing."""
    hits: list[str] = []
    misses: list[dict[str, Any]] = []
    for name in TARGETS:
        before = last_line(clicks)
        result = click_once(name)
        got = wait_for_line(clicks, before) if result["found"] else ""
        if result["found"] and got == name:
            hits.append(name)
        else:
            misses.append({"name": name, "found": result["found"], "ran": got, "target": result.get("target")})
    absent_clicked: list[str] = []
    for name in ABSENT:
        before = last_line(clicks)
        result = click_once(name)
        if result["found"] or last_line(clicks) != before:
            absent_clicked.append(name)
    return {
        "targets": len(TARGETS),
        "hits": len(hits),
        "misses": misses,
        "absent": len(ABSENT),
        "absent_clicked": absent_clicked,
    }


# ------------------------------------------------------------------- plan


def start_brain(port: int, log: Path, plan: Path) -> subprocess.Popen[bytes]:
    home = Path(tempfile.mkdtemp(prefix="drishti-latency-home-")).resolve()
    plan.write_text('open "Notepad"\ndone "measured"\n', encoding="utf-8")
    handle = log.open("wb")
    env = {
        **os.environ,
        "PYTHONUNBUFFERED": "1",
        "DRISHTI_ENGINE": "ours",
        "DRISHTI_FAKE_SCRIPT_FILE": str(plan),
        "DRISHTI_HOME": str(home),
        "DRISHTI_DATA_DIR": str(home / "data"),
    }
    return subprocess.Popen(
        [sys.executable, "-m", "drishti", "serve", "--port", str(port), "--provider", "fake:", "--no-confirm"],
        cwd=str(ROOT), env=env, stdout=handle, stderr=subprocess.STDOUT,
    )


def wait_for_port(port: int, proc: subprocess.Popen[bytes], seconds: float = 45.0) -> bool:
    import socket

    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return False
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.2)
    return False


async def settle(harness: Any, seconds: float = 20.0) -> bool:
    """Read until every task this session made has finished, so the next sample starts clean."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            event = await asyncio.wait_for(harness._next_json(), max(0.05, deadline - time.monotonic()))
        except asyncio.TimeoutError:
            return False
        await harness._handle(event)
        states = [task.get("state") for task in harness.result.tasks]
        if states and all(state in ("done", "failed", "stopped") for state in states):
            return True
    return False


async def one_sample(harness: Any, backend: Any, display: Any) -> float | None:
    """One capture-to-first-command sample, and then the task is carried to its end."""
    from drishti.capture.gate import encode_jpeg

    await asyncio.sleep(0.2)
    start = time.perf_counter()
    image = backend.grab(display, CAPTURE_EDGE)
    jpeg = encode_jpeg(image)
    await harness.frame(jpeg)
    await harness.say("open Notepad")
    deadline = time.monotonic() + 20.0
    while time.monotonic() < deadline:
        try:
            event = await asyncio.wait_for(harness._next_json(), max(0.05, deadline - time.monotonic()))
        except asyncio.TimeoutError:
            return None
        if event.get("type") == "computer.commands":
            value = round((time.perf_counter() - start) * 1000.0, 1)
            # Answer it, and let the task finish: a session left with a task in the
            # air leaves the next sample's instruction queued behind it, which is
            # how the first version of this script lost its eighth sample.
            await harness._handle(event)
            await settle(harness)
            return value
        await harness._handle(event)
    return None


async def plan_run(url: str, backend: Any, display: Any, count: int) -> list[float]:
    from drishti.harness import Harness

    samples: list[float] = []
    for index in range(count + 2):  # two warm-up runs, discarded
        harness = Harness(url, mode="background", platform="windows", target_app="Notepad", size=FRAME)
        await harness.open()
        try:
            value = await one_sample(harness, backend, display)
        finally:
            await harness.close()
        if value is None:
            raise RuntimeError(f"sample {index} got no command back from the brain")
        if index >= 2:
            samples.append(value)
    return samples


def plan_samples(port: int, log: Path, plan: Path, count: int) -> list[float]:
    from drishti.capture.backends import make_backend
    from drishti.capture.displays import pick_display

    brain = start_brain(port, log, plan)
    try:
        if not wait_for_port(port, brain):
            text = log.read_text(encoding="utf-8", errors="replace")[-2000:] if log.exists() else ""
            raise RuntimeError(f"the brain never listened on {port}:\n{text}")
        display = pick_display(0)
        backend = make_backend("auto", None)
        return asyncio.run(plan_run(f"ws://127.0.0.1:{port}/v1/session", backend, display, count))
    finally:
        brain.terminate()
        try:
            brain.wait(timeout=20)
        except Exception:
            brain.kill()


# ------------------------------------------------------------------- main


def self_check() -> int:
    values = percentiles([1.0, 2.0, 3.0, 4.0, 100.0])
    assert values["n"] == 5 and values["p50"] == 3.0 and values["p95"] == 100.0, values
    assert percentiles([7.0])["p50"] == 7.0
    print("self-check ok: percentiles use nearest rank")
    return 0


def _line(label: str, stats: dict[str, float]) -> str:
    return (
        f"{label:<9} n={stats['n']:<3} p50={stats['p50']:>8.1f} ms  p95={stats['p95']:>8.1f} ms  "
        f"min={stats['min']:>8.1f}  max={stats['max']:>8.1f}"
    )


def summary(report: dict[str, Any]) -> str:
    """The numbers, one line each, with n beside them."""
    lines = [f"machine: {report['machine']['platform']} / {report['machine']['processor']} "
             f"({report['machine']['cores']} cores, {report['machine']['ram_mb']} MB), "
             f"screen {report['machine']['screen']}, python {report['machine']['python']}"]
    lines.append(_line("click", report["click"]))
    lines.append(_line("type", report["type"]))
    lines.append(_line("plan", report["plan"]))
    acc = report["accuracy"]
    lines.append(
        f"accuracy  {acc['hits']} of {acc['targets']} named controls ran their own handler; "
        f"{len(acc['absent_clicked'])} of {acc['absent']} absent names clicked anything"
    )
    return "\n".join(lines)


def markdown(report: dict[str, Any]) -> str:
    """The same numbers as a table for docs/MEASURED.md, so nothing is retyped."""
    rows = [
        ("click", report["click"]),
        ("type", report["type"]),
        ("capture to plan", report["plan"]),
    ]
    out = [
        f"Measured {report['measured_at']} on {report['machine']['platform']}, "
        f"{report['machine']['processor']}, {report['machine']['cores']} cores, "
        f"{report['machine']['ram_mb']} MB RAM, screen {report['machine']['screen']}, "
        f"python {report['machine']['python']}. Offline: the provider is scripted and every socket is loopback.",
        "",
        "| what | p50 | p95 | n |",
        "|---|---|---|---|",
    ]
    for label, stats in rows:
        out.append(f"| {label} | {stats['p50']:.1f} ms | {stats['p95']:.1f} ms | {stats['n']} |")
    acc = report["accuracy"]
    out.append(
        f"| by-name targeting | {acc['hits']} of {acc['targets']} | - | {acc['targets']} |"
    )
    out += ["", "| the parts, each measured on its own call | p50 | p95 | n |", "|---|---|---|---|"]
    out.append(f"| click: element tree read and match | {report['click']['aim']['p50']:.1f} ms | {report['click']['aim']['p95']:.1f} ms | {report['click']['aim']['n']} |")
    out.append(f"| click: send and pointer read-back | {report['click']['send']['p50']:.1f} ms | {report['click']['send']['p95']:.1f} ms | {report['click']['send']['n']} |")
    for part in ("focus", "keys", "readback"):
        stats = report["type_parts"][part]
        out.append(f"| type: {part} | {stats['p50']:.1f} ms | {stats['p95']:.1f} ms | {stats['n']} |")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="latency.json")
    parser.add_argument("--click-samples", type=int, default=30)
    parser.add_argument("--type-samples", type=int, default=30)
    parser.add_argument("--plan-samples", type=int, default=10)
    parser.add_argument("--port", type=int, default=8796)
    parser.add_argument("--self-check", action="store_true")
    args = parser.parse_args(argv)
    if args.self_check:
        return self_check()
    if sys.platform != "win32":
        print("this measures a real Windows desktop; this is not one", file=sys.stderr)
        return 2

    folder = Path(tempfile.mkdtemp(prefix="drishti-latency-"))
    report: dict[str, Any] = {"machine": machine(), "measured_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    problems: list[str] = []

    print(f"machine: {report['machine']}", flush=True)
    window, clicks = start_window(folder)
    try:
        time.sleep(4.0)  # the form has to be up and in front before the reader looks
        report["accuracy"] = accuracy(clicks)
        acc = report["accuracy"]
        print(
            f"accuracy  {acc['hits']} of {acc['targets']} named controls ran their own handler; "
            f"{len(acc['absent_clicked'])} of {acc['absent']} absent names clicked anything",
            flush=True,
        )
        totals: list[float] = []
        aims: list[float] = []
        sends: list[float] = []
        for _ in range(args.click_samples):
            result = click_once("Save")
            if not result["found"] or not result.get("landed"):
                problems.append(f"a click sample did not land: {result}")
                continue
            totals.append(result["ms"])
            aims.append(result["aim_ms"])
            sends.append(result["click_ms"])
        if totals:
            report["click"] = {**percentiles(totals), "aim": percentiles(aims), "send": percentiles(sends)}
            print(_line("click", report["click"]), flush=True)
            print(_line("  aim", report["click"]["aim"]), flush=True)
            print(_line("  send", report["click"]["send"]), flush=True)
    finally:
        window.terminate()
        try:
            window.wait(timeout=10)
        except Exception:
            window.kill()

    from drishti.actor import DesktopActor

    actor = DesktopActor()
    actor.run({"line": 'open "Notepad"'})
    time.sleep(0.5)
    typed = [type_once(actor, TYPED_LINE.format(n=index + 1)) for index in range(args.type_samples)]
    report["type"] = percentiles([row["total"] for row in typed])
    report["type_parts"] = {part: percentiles([row[part] for row in typed]) for part in ("focus", "keys", "readback")}
    print(_line("type", report["type"]), flush=True)
    for part, stats in report["type_parts"].items():
        print(_line(f"  {part}", stats), flush=True)

    try:
        plan = plan_samples(args.port, folder / "brain.log", folder / "plan.txt", args.plan_samples)
    except Exception as exc:
        report["plan_error"] = f"{type(exc).__name__}: {exc}"
        Path(args.out).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"capture to plan could not be measured: {report['plan_error']}", file=sys.stderr)
        return 1
    report["plan"] = percentiles(plan)
    print(_line("plan", report["plan"]), flush=True)

    report["problems"] = problems
    Path(args.out).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(summary(report))
    print()
    print(markdown(report))
    print(f"\nfull record: {args.out}")
    if problems:
        print(f"{len(problems)} click samples did not land", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
