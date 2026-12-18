"""Exercise the released Windows phone tunnel with a disposable session."""

from __future__ import annotations

import asyncio
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from types import FrameType
from typing import Any

from phone_tunnel_smoke import probe

PUBLIC_URL = re.compile(r"https://([a-z0-9-]+\.trycloudflare\.com)\b")


class Session:
    """Give the real Windows control server one synthetic session to observe."""

    async def call(self, *, op: str, **args: Any) -> dict[str, Any]:
        if op != "observe" or args:
            raise RuntimeError("proof may only read synthetic state")
        return {"label": "Synthetic tunnel proof", "mode": "dry-run", "seq": 1, "tasks": []}


def report_edge(line: str) -> None:
    line = line.strip()
    if line.startswith(("Checking the Quick Tunnel ", "error:")):
        print(line, flush=True)
    if not line.startswith(("phone page:", "error: Cloudflare advertised ")):
        return
    match = PUBLIC_URL.search(line)
    if match is None:
        return
    hostname = match[1]
    try:
        records = sorted({result[4][0] for result in socket.getaddrinfo(hostname, 443, type=socket.SOCK_STREAM)})
    except socket.gaierror as exc:
        print(f"Windows system DNS for {hostname}: {exc}", flush=True)
    else:
        print(f"Windows system DNS for {hostname}: {', '.join(records)}", flush=True)


def stop(child: subprocess.Popen[str]) -> None:
    if child.poll() is not None:
        return
    try:
        child.send_signal(signal.CTRL_BREAK_EVENT)
        code = child.wait(timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        result = subprocess.run(["taskkill.exe", "/PID", str(child.pid), "/T", "/F"], check=False, timeout=15)
        child.wait(timeout=10)
        raise RuntimeError(
            f"Windows process-group shutdown failed; forced teardown returned {result.returncode}"
        ) from None
    if code != 0:
        raise RuntimeError(f"the Drishti tunnel did not stop cleanly (exit {code})")
    print("Windows tunnel process exited cleanly after CTRL_BREAK", flush=True)


def interrupt(_signal: int, _frame: FrameType | None) -> None:
    raise KeyboardInterrupt


def run_cli(port: int) -> None:
    # Install a console handler in the child before invoking the unmodified
    # release CLI. GitHub Actions has no interactive terminal for Ctrl+C.
    boot = (
        "import signal, sys; "
        "from phone_tunnel_windows_smoke import interrupt; "
        "signal.signal(signal.SIGBREAK, interrupt); "
        "from drishti.cli import main; sys.exit(main())"
    )
    cwd = Path(__file__).resolve().parent
    with subprocess.Popen(
        [sys.executable, "-u", "-c", boot, "tunnel", "--brain-port", str(port), "--consent-port", "0"],
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
    ) as child:
        try:
            probe(child, on_output=report_edge)
        finally:
            stop(child)


async def prove() -> None:
    from drishti.config import Config
    from drishti.phone.control import endpoint
    from drishti.server import Hub, _start_windows_control

    async def accept_ready(_reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writer.close()
        await writer.wait_closed()

    async with await asyncio.start_server(accept_ready, "127.0.0.1", 0) as brain:
        port = brain.sockets[0].getsockname()[1]
        hub = Hub(Config())
        hub.sessions.add(Session())
        path = endpoint(port)
        path.parent.mkdir(mode=0o700, exist_ok=True)
        async with await _start_windows_control(hub, path):
            await asyncio.to_thread(run_cli, port)
        if path.exists():
            raise RuntimeError("Windows control endpoint file was not removed")


def main() -> None:
    if sys.platform != "win32":
        raise SystemExit("This proof must run on Windows")
    with tempfile.TemporaryDirectory(prefix="drishti-win-tunnel-proof-") as home:
        # pathlib uses USERPROFILE on Windows; never read or write the runner's
        # actual Drishti data or model keys.
        os.environ.update(USERPROFILE=home, HOME=home, DRISHTI_HOME=home, DRISHTI_DATA_DIR=home)
        asyncio.run(prove())


if __name__ == "__main__":
    main()
