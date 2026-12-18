"""Prove the installed console executable and installed brain, with synthetic input."""

from __future__ import annotations

import io
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from PIL import Image
from websockets.sync.client import connect

from phone_tunnel_smoke import probe
from phone_tunnel_windows_smoke import report_edge


@contextmanager
def running(command: list[str], *, stdout: int | None = subprocess.PIPE, cwd: Path):
    child = subprocess.Popen(
        command,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=stdout,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    try:
        yield child
    finally:
        if child.poll() is None:
            print(f"Stopping installed process tree (PID {child.pid})", flush=True)
            subprocess.run(["taskkill.exe", "/PID", str(child.pid), "/T", "/F"], check=True, timeout=15)
        child.wait(timeout=10)
        if child.stdout is not None:
            child.stdout.close()


def wait_for_brain(log: Path, process: subprocess.Popen[str], home: Path) -> int:
    deadline = time.monotonic() + 30
    text = ""
    while time.monotonic() < deadline:
        text = log.read_text(encoding="utf-8", errors="replace")
        found = re.search(r"brain listening on ws://127\.0\.0\.1:(\d+)/v1/session", text)
        if found and (home / ".drishti" / f"control-{found[1]}.json").is_file():
            return int(found[1])
        if process.poll() is not None:
            break
        time.sleep(0.2)
    raise RuntimeError(f"installed brain did not publish its local control endpoint: {text[-2000:]}")


def prove(exe: Path, home: Path) -> None:
    brain_cmd = [str(exe), "serve", "--host", "127.0.0.1", "--port", "0", "--decider", "local"]
    log = home / "brain.log"
    with log.open("wb") as output, running(brain_cmd, stdout=output.fileno(), cwd=home) as brain:
        port = wait_for_brain(log, brain, home)
        with connect(f"ws://127.0.0.1:{port}/v1/session", proxy=None, open_timeout=6) as session:
            # A dry-run client supplies one synthetic JPEG and sends no actions,
            # audio, input grants, real desktop screenshots, or tasks.
            session.send(json.dumps({"type": "session.create", "data": {"mode": "dry-run", "app_notes": False}}))
            if json.loads(session.recv(timeout=6))["type"] != "session.created":
                raise RuntimeError("the installed brain did not accept the synthetic dry-run client")
            jpeg = io.BytesIO()
            Image.new("RGB", (96, 72), "#447799").save(jpeg, "JPEG")
            session.send(struct.pack(">BdI", 1, time.time(), 37) + jpeg.getvalue())
            command = [str(exe), "tunnel", "--brain-port", str(port), "--consent-port", "0"]
            with running(command, cwd=home) as tunnel:
                probe(tunnel, on_output=report_edge, expected_state={"mode": "dry-run", "seq": 37})


def main() -> None:
    if sys.platform != "win32":
        raise SystemExit("The installed-build proof needs Windows")
    exe = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Drishti" / "drishti" / "drishti.exe"
    if not exe.is_file():
        raise SystemExit(f"The release installer did not put the console entry point at {exe}")
    with tempfile.TemporaryDirectory(prefix="drishti-installed-tunnel-") as directory:
        home = Path(directory)
        # Isolate the installed brain's config, control token and task database.
        os.environ.update(USERPROFILE=directory, HOME=directory, DRISHTI_HOME=directory, DRISHTI_DATA_DIR=directory)
        prove(exe, home)


if __name__ == "__main__":
    main()
