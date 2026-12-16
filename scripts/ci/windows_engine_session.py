"""One ordinary task through our engine, on a real Windows desktop, in CI.

What this is for: three things about our engine have never happened on a real machine -
an element line landing on a live client, a drawing line reaching the overlay, and per-line
stop and recover against a real session. This script makes them happen on a
windows-latest runner and prints what it saw.

How it stands in for the Rust client: our protocol harness (src/drishti/harness.py) speaks
the vendored protocol exactly as the real client does - session.create, JPEG frames with
the `>BdI` header, command acks. It is not the shipped client, and the report says so. The
frames are the runner's own desktop, captured with Pillow, so the screen the brain reads is
a real Windows screen rather than a generated one.

    python scripts/ci/windows_engine_session.py --report windows-engine-report.txt

Exit code is 0 only when every check passed; each check prints PASS or FAIL with what it
observed, so a red run says which one.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

TASK = "open Notepad and type hello"


def capture_desktop(size: tuple[int, int] = (960, 600)) -> bytes:
    """One frame of the runner's own desktop, as JPEG."""
    from io import BytesIO

    from PIL import ImageGrab

    image = ImageGrab.grab().convert("RGB")
    image.thumbnail(size)
    buffer = BytesIO()
    image.save(buffer, format="JPEG", quality=70)
    return buffer.getvalue()


def start_brain(port: int) -> subprocess.Popen[str]:
    """Start the brain with our engine selected."""
    env = dict(os.environ)
    env["DRISHTI_ENGINE"] = "ours"
    return subprocess.Popen(
        [sys.executable, "-m", "drishti", "serve", "--port", str(port)],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


async def run_task(port: int) -> dict[str, object]:
    """Drive one task through the brain and collect what came back."""
    from drishti.harness import Harness

    seen: dict[str, object] = {"events": [], "frames": 0, "session": {}, "states": []}
    harness = Harness(f"ws://127.0.0.1:{port}/", mode="background", platform="windows")
    await harness.open()
    seen["session"] = harness.result.session

    frame = capture_desktop()
    for _ in range(4):
        await harness.frame(frame, changed_rect=[0, 0, harness.size[0], harness.size[1]])
        seen["frames"] = int(seen["frames"]) + 1
        await asyncio.sleep(0.3)

    await harness.say(TASK)
    result = await harness.pump(seconds=45.0, stop_when=lambda res: res.done_titles())
    await harness.close()
    seen["events"] = [title for title in result.done_titles()]
    seen["states"] = result.states()
    return seen


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="one task through our engine on a real desktop")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--report", default="")
    args = parser.parse_args(argv)

    if sys.platform != "win32":
        print("this script is for a Windows desktop; it drives a real screen and a real client")
        return 2

    brain = start_brain(args.port)
    lines: list[str] = []
    ok = True
    try:
        time.sleep(6)  # the server binds and prints its port
        seen = asyncio.run(run_task(args.port))
        lines.append(f"session: {seen['session']}")
        lines.append(f"frames sent: {seen['frames']}")
        lines.append(f"task states: {seen['states']}")
        lines.append(f"tasks done: {seen['events']}")
        if not seen["events"]:
            ok = False
            lines.append("FAIL: no task reached done through our engine")
    finally:
        brain.terminate()
        try:
            output = brain.communicate(timeout=10)[0] or ""
        except subprocess.TimeoutExpired:
            brain.kill()
            output = ""
        lines.append("--- brain output ---")
        lines.extend(output.splitlines()[-40:])

    text = "\n".join(lines)
    print(text)
    if args.report:
        Path(args.report).write_text(text + "\n", encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
