"""The published download, downloaded back, unpacked and run: does it start itself?

The runner check proves the folder it built works. This proves the thing a person
actually gets: it downloads the published zip, checks its size and sha256 against what
the release notes claim, unpacks it, asserts the layout the client needs, and then - on
Windows - runs the client with nothing listening and no Python installed, and asserts
three things:

1. the client starts its own brain (the port comes up while only the client runs),
2. the first-run line says it planned and did not act,
3. nothing survives the client: the port is closed and no `drishti` process remains.

That last one is the second of the two things the runner check could not prove: whether
the folder that ships is the folder that was tested. A zip whose client sits somewhere
else than `drishti-client.exe` beside `drishti/drishti.exe` would pass every other check
and still do nothing on a laptop.

The download, the hash and the layout are checked on any platform; the run is Windows
only and says so instead of pretending.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
RELEASE = "https://github.com/Samrudh2006/drishti/releases/download/v0.1.0"
ZIP = "drishti-windows-x64.zip"
CLIENT = "drishti-client.exe"
BRAIN = "drishti/drishti.exe"
PLANNED = "planned"


def fetch(url: str, to: Path) -> dict[str, Any]:
    with urllib.request.urlopen(url, timeout=300) as response, to.open("wb") as handle:
        digest = hashlib.sha256()
        size = 0
        while True:
            chunk = response.read(1 << 20)
            if not chunk:
                break
            handle.write(chunk)
            digest.update(chunk)
            size += len(chunk)
    return {"url": url, "bytes": size, "sha256": digest.hexdigest()}


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def listening(port: int) -> bool:
    with socket.socket() as sock:
        sock.settimeout(0.3)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=f"{RELEASE}/{ZIP}")
    parser.add_argument("--expect-bytes", type=int, default=0, help="the size the release notes claim")
    parser.add_argument("--expect-sha256", default="", help="the hash the release notes claim")
    parser.add_argument("--out", default="release-check")
    parser.add_argument("--seconds", type=float, default=90.0)
    args = parser.parse_args(argv)

    out = ROOT / args.out
    out.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {"download": None, "layout": {}, "run": {}}
    problems: list[str] = []

    with tempfile.TemporaryDirectory() as temp:
        archive = Path(temp) / ZIP
        try:
            report["download"] = fetch(args.url, archive)
        except Exception as exc:
            report["failed"] = f"the download did not arrive: {type(exc).__name__}: {exc}"
            (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
            print(json.dumps(report, indent=2))
            return 2
        got = report["download"]
        if args.expect_bytes and got["bytes"] != args.expect_bytes:
            problems.append(f"the download is {got['bytes']} bytes, the notes claim {args.expect_bytes}")
        if args.expect_sha256 and got["sha256"] != args.expect_sha256:
            problems.append(f"the download hashes to {got['sha256']}, the notes claim {args.expect_sha256}")

        folder = Path(temp) / "unpacked"
        with zipfile.ZipFile(archive) as bundle:
            bundle.extractall(folder)
        roots = {p.name for p in folder.iterdir()}
        base = folder / sorted(roots)[0] if len(roots) == 1 else folder
        client = base / CLIENT
        brain = base / BRAIN
        report["layout"] = {
            "root": base.name,
            "client": client.is_file(),
            "client_bytes": client.stat().st_size if client.is_file() else 0,
            "brain": brain.is_file(),
            "brain_bytes": brain.stat().st_size if brain.is_file() else 0,
        }
        if not client.is_file():
            problems.append(f"no {CLIENT} in the archive")
        if not brain.is_file():
            problems.append(f"no {BRAIN} beside the client, so the spawn has nothing to start")

        if client.is_file() and brain.is_file() and not problems:
            report["run"] = run_client(client, base, args.seconds, problems)

    report["problems"] = problems
    (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if not problems else 1


def run_client(client: Path, base: Path, seconds: float, problems: list[str]) -> dict[str, Any]:
    """Start the downloaded client with nothing listening, and judge what it did."""
    if sys.platform != "win32":
        return {"skipped": "the run needs Windows; the download, hash and layout above were checked here"}
    port = free_port()
    if listening(port):
        problems.append("something is already listening on the port, so this would prove nothing")
        return {"port": port}
    log = base / "check.log"
    address = f"ws://127.0.0.1:{port}/v1/session"
    # --mode dry-run, named: a bare client now refuses ("Background mode acts on one app
    # and none was named"), which is the product being right and not a broken download.
    # What this check is for is the path that matters - the client starts its own brain,
    # says the run is planned, exits 0, and leaves nothing behind - so it asks for the
    # mode that carries that out instead of depending on what the default happens to be.
    process = subprocess.Popen(
        [
            str(client),
            "--url",
            address,
            "--mode",
            "dry-run",
            "--seconds",
            str(int(seconds)),
            "--log",
            str(log),
        ],
        cwd=str(base),
    )
    deadline = time.monotonic() + 60
    came_up = False
    while time.monotonic() < deadline:
        if listening(port):
            came_up = True
            break
        if process.poll() is not None:
            break
        time.sleep(0.5)
    code = process.wait(timeout=seconds + 60)
    text = log.read_text(encoding="utf-8", errors="replace") if log.is_file() else ""
    time.sleep(3.0)
    survivors = subprocess.run(["tasklist", "/FI", "IMAGENAME eq drishti.exe"], capture_output=True, text=True)
    result = {
        "port": port,
        "brain_started": came_up,
        "exit_code": code,
        "said_planned": PLANNED in text,
        "port_closed_after": not listening(port),
        "drishti_running_after": "drishti.exe" in survivors.stdout,
        "log_tail": text[-800:],
    }
    if not came_up:
        problems.append("the client did not start its own brain: the port never opened")
    if not result["said_planned"]:
        problems.append("the first run did not say it planned and did not act")
    if code != 0:
        problems.append(f"the client exited {code}")
    if not result["port_closed_after"]:
        problems.append("the port is still open after the client exited")
    if result["drishti_running_after"]:
        problems.append("a drishti process survived the client")
    return result


if __name__ == "__main__":
    sys.exit(main())
