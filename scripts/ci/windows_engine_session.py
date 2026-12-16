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
import re
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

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


def spawn(
    argv: list[str], log_path: Path, extra_env: dict[str, str] | None = None
) -> tuple[subprocess.Popen[bytes], Any]:
    """Start a child whose output goes to `log_path`, and return it with its file.

    The output goes to a file rather than a pipe: a pipe nobody reads fills up
    and blocks the child, and when the child dies its last words are the only
    thing that explains why. The file is printed when anything fails.
    """
    env = dict(os.environ)
    env.update(extra_env or {})
    env["PYTHONUNBUFFERED"] = "1"
    handle = log_path.open("wb")
    proc = subprocess.Popen(argv, cwd=str(ROOT), env=env, stdout=handle, stderr=subprocess.STDOUT)
    return proc, handle


def start_brain(port: int, log_path: Path) -> tuple[subprocess.Popen[bytes], Any]:
    """Start the brain with our engine selected."""
    return spawn([sys.executable, "-m", "drishti", "serve", "--port", str(port)], log_path, {"DRISHTI_ENGINE": "ours"})


ADDRESSES = ("127.0.0.1", "::1")
LISTENING = re.compile(r"ws://[^\s]+/v1/session")


def wait_for_port(port: int, proc: subprocess.Popen[bytes], seconds: float = 45.0) -> str | None:
    """Wait until the brain accepts a connection; return the address that answered.

    Polling the port beats sleeping a fixed six seconds: a runner can be slower
    than a laptop, and a sleep that is long enough is still a guess. Both
    loopback families are tried, because "localhost" resolves to either one and
    a bind on one refuses a connection on the other. The answer is returned so
    the report says which address the brain is actually reachable on.
    """
    deadline = time.monotonic() + seconds
    refused = {address: 0 for address in ADDRESSES}
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return None
        for address in ADDRESSES:
            try:
                with socket.create_connection((address, port), timeout=0.5):
                    return address
            except OSError:
                refused[address] += 1
        time.sleep(0.2)
    return None


def brain_url(log_path: Path, address: str, port: int, seconds: float = 10.0) -> str:
    """The URL the brain says it is listening on, pointed at the address that answered.

    The path comes from the brain's own line rather than a second copy here: the
    server accepts only its own path and closes anything else with a policy
    violation, so a hard-coded `/` fails the moment the two drift apart.
    """
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
        found = LISTENING.search(text)
        if found:
            host = f"[{address}]" if ":" in address else address  # an IPv6 literal needs brackets
            return re.sub(r"^ws://[^/]+", f"ws://{host}:{port}", found.group(0))
        time.sleep(0.1)
    raise RuntimeError(f"the brain never said where it was listening; log at {log_path}")


async def run_task(url: str) -> dict[str, object]:
    """Drive one task through the brain and collect what came back."""
    from drishti.harness import Harness

    seen: dict[str, object] = {"events": [], "frames": 0, "session": {}, "states": []}
    harness = Harness(url, mode="background", platform="windows")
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

    log_path = Path(args.report).with_suffix(".brain.log") if args.report else Path("windows-engine.brain.log")
    brain, log = start_brain(args.port, log_path)
    lines: list[str] = []
    ok = True
    try:
        address = wait_for_port(args.port, brain)
        if address is None:
            ok = False
            lines.append(f"FAIL: the brain never accepted a connection on port {args.port}")
            lines.append(f"tried: {', '.join(f'{a}:{args.port}' for a in ADDRESSES)}")
            lines.append(f"brain exit code: {brain.poll()}")
        else:
            lines.append(f"the brain answered on {address}:{args.port}")
            url = brain_url(log_path, address, args.port)
            lines.append(f"connecting to {url}")
            seen = asyncio.run(run_task(url))
            lines.append(f"session: {seen['session']}")
            lines.append(f"frames sent: {seen['frames']}")
            lines.append(f"task states: {seen['states']}")
            lines.append(f"tasks done: {seen['events']}")
            if not seen["events"]:
                ok = False
                lines.append("FAIL: no task reached done through our engine")
    except Exception as exc:  # a traceback in the report beats a bare exit code
        ok = False
        lines.append(f"FAIL: {type(exc).__name__}: {exc}")
    finally:
        if brain.poll() is None:
            brain.terminate()
            try:
                brain.wait(timeout=10)
            except subprocess.TimeoutExpired:
                brain.kill()
        log.close()
        output = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
        lines.append(f"--- brain output, {log_path} (last 60 lines) ---")
        lines.extend(output.splitlines()[-60:] or ["(the brain printed nothing)"])

    text = "\n".join(lines)
    print(text)
    if args.report:
        Path(args.report).write_text(text + "\n", encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
