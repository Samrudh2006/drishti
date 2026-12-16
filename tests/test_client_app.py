"""Our client, against a real brain, over the protocol's own socket.

The brain here is the real one (`drishti serve`) with a scripted model, and the
client is the one a person launches. What this proves: the client creates a
session the brain accepts, offers only the modes it can carry out, answers every
line it is sent, and the task reaches done. A dry run is used on purpose - this
box has no desktop, and a test that claimed to have typed into Notepad from Linux
would be a lie.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
LISTENING = re.compile(r"ws://127\.0\.0\.1:(\d+)/v1/session")
PLAN = 'open "Notepad"\ntype "hello"\ndone "opened Notepad and typed hello"\n'


def start(tmp_path: Path) -> tuple[subprocess.Popen[bytes], Path, object]:
    log = tmp_path / "brain.log"
    script = tmp_path / "plan.txt"
    script.write_text(PLAN, encoding="utf-8")
    env = dict(os.environ)
    env["DRISHTI_ENGINE"] = "ours"
    env["FREEFALL_FAKE_SCRIPT_FILE"] = str(script)
    path = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(SRC) + (os.pathsep + path if path else "")
    handle = log.open("wb")
    proc = subprocess.Popen(
        [sys.executable, "-m", "drishti", "serve", "--port", "0", "--provider", "fake:"],
        cwd=str(ROOT),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=handle,
        stderr=subprocess.STDOUT,
    )
    return proc, log, handle


def url_from(log: Path, seconds: float = 45.0) -> str | None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
        found = LISTENING.search(text)
        if found:
            return f"ws://127.0.0.1:{found.group(1)}/v1/session"
        time.sleep(0.1)
    return None


def stop(proc: subprocess.Popen[bytes], handle: object) -> None:
    proc.terminate()
    try:
        proc.wait(timeout=20)
    except subprocess.TimeoutExpired:
        proc.kill()
    handle.close()  # type: ignore[attr-defined]


def a_picture(tmp_path: Path) -> str:
    """A frame to send: the brain will not plan without one, and this box has no screen."""
    from PIL import Image

    path = tmp_path / "screen.png"
    Image.new("RGB", (640, 360), (200, 200, 200)).save(path)
    return str(path)


def client_json(url: str, *extra: str, seconds: float = 45.0) -> dict[str, object]:
    env = dict(os.environ)
    path = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(SRC) + (os.pathsep + path if path else "")
    done = subprocess.run(
        [sys.executable, "-m", "drishti", "client", "--url", url, "--json", *extra],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=seconds,
    )
    assert done.returncode == 0, f"exit {done.returncode}\nstdout={done.stdout[-2000:]}\nstderr={done.stderr[-2000:]}"
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_the_client_carries_the_session_and_answers_every_line(tmp_path: Path) -> None:
    proc, log, handle = start(tmp_path)
    try:
        url = url_from(log)
        assert url is not None, log.read_text(encoding="utf-8", errors="replace")[-2000:]
        report = client_json(
            url, "--mode", "dry-run", "--frames", a_picture(tmp_path), "--utterance", "open Notepad", "--exit-when-done"
        )
        lines = [str(command["line"]) for command in report["commands"]]  # type: ignore[union-attr]
        # The brain sends the lines it decides on, and this run decided one. What
        # this asserts is the client's side of the contract: every line it was sent
        # was carried out and acknowledged, none was dropped.
        assert lines == ['open "Notepad"'], report
        assert all(command["ok"] for command in report["commands"]), report  # type: ignore[union-attr]
        assert all(command["via"] == "dry-run" for command in report["commands"]), report  # type: ignore[union-attr]
        titles = [task["title"] for task in report["tasks"] if task["state"] == "done"]  # type: ignore[union-attr]
        assert titles == ["open Notepad"], report
        assert report["closed"] == "done", report
        # It offered only what it can do on this machine: no desktop, so no drive.
        assert report["modes"] == ["dry-run"], report
        assert report["capabilities"] == [], report
    finally:
        stop(proc, handle)


def test_the_client_will_not_offer_a_mode_it_cannot_carry_out(tmp_path: Path) -> None:
    """A drive session on a box with no desktop: said before the socket opens."""
    proc, log, handle = start(tmp_path)
    try:
        url = url_from(log)
        assert url is not None, log.read_text(encoding="utf-8", errors="replace")[-2000:]
        env = dict(os.environ)
        path = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = str(SRC) + (os.pathsep + path if path else "")
        done = subprocess.run(
            [sys.executable, "-m", "drishti", "client", "--url", url, "--mode", "drive", "--json"],
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert done.returncode == 1, f"stdout={done.stdout[-2000:]}\nstderr={done.stderr[-2000:]}"
        assert "cannot offer 'drive'" in done.stdout, done.stdout
        assert "dry-run" in done.stdout, done.stdout
    finally:
        stop(proc, handle)
