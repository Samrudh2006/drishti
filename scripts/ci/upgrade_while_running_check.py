"""An upgrade must refuse while Drishti is running, and succeed once it is not.

Why this is a check and not a comment: installing over a running Drishti replaces the
files of a program that has them open. The brain keeps its port and its session and is
then talking to a file that changed underneath it, and the person is told the install
succeeded. Nothing on the Linux box can see this - a named mutex is a Windows object and
Inno Setup is the only program that reads it - so this runs where both exist, against the
installer the release would actually ship.

Both directions, in one run, because a refusal that also happens when nothing is running
is not a guard, it is an installer that never installs:

* start the installed client, wait for the mutex the installer checks to appear;
* run the same installer silently: it must exit non-zero and the client's bytes must be
  the same bytes afterwards;
* stop the client, wait for the mutex to go, run the installer again: it must succeed.

Exit codes name the failure, so a workflow step can say which one it was:
  20 the running client never held the mutex (the guard is not there, or the client did
     not start)
  21 the installer exited 0 while Drishti was running
  22 the installer refused when nothing was running
  23 the installer changed the installed file while it was refusing
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

CLIENT = "drishti-client.exe"
MUTEX = "Local\\Drishti"
SYNCHRONIZE = 0x00100000

EXIT_NO_MUTEX = 20
EXIT_INSTALLED_ANYWAY = 21
EXIT_REFUSED_WHEN_IDLE = 22
EXIT_FILE_CHANGED = 23


def mutex_open() -> bool:
    """True when some process holds the name the installer refuses over."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    kernel32.OpenMutexW.restype = ctypes.c_void_p
    kernel32.OpenMutexW.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_wchar_p]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel32.OpenMutexW(SYNCHRONIZE, 0, MUTEX)
    if not handle:
        return False
    kernel32.CloseHandle(handle)
    return True


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_installer(setup: Path, log: Path) -> int:
    done = subprocess.run(
        [str(setup), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", f"/LOG={log}"],
        capture_output=True,
        text=True,
        timeout=900,
    )
    return done.returncode


def wait_for(condition: object, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():  # type: ignore[operator]
            return True
        time.sleep(0.5)
    return bool(condition())  # type: ignore[operator]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--setup", required=True, help="the installer to run")
    parser.add_argument("--install-dir", help="default: %%LOCALAPPDATA%%\\Programs\\Drishti")
    parser.add_argument("--out", help="folder for the summary json")
    args = parser.parse_args()

    install_dir = Path(args.install_dir or Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Drishti")
    client = install_dir / CLIENT
    setup = Path(args.setup)
    if not client.exists():
        print(f"check: fail, there is no installed client at {client}")
        return EXIT_NO_MUTEX
    if not setup.exists():
        print(f"check: fail, there is no installer at {setup}")
        return EXIT_INSTALLED_ANYWAY

    before = sha256(client)
    print(f"check: installed client {client} sha256 {before[:16]}")
    print(f"check: installer {setup}")

    running = subprocess.Popen([str(client)], cwd=str(install_dir))
    summary: dict[str, object] = {"client": str(client), "setup": str(setup), "sha_before": before}
    try:
        if not wait_for(mutex_open, 120):
            print(f"check: fail, the running client never held {MUTEX} (exit {EXIT_NO_MUTEX})")
            return EXIT_NO_MUTEX
        print(f"check: the running client holds {MUTEX}")

        log = Path("upgrade-while-running.log")
        code = run_installer(setup, log)
        summary["while_running_exit"] = code
        print(f"check: the installer exited {code} while Drishti was running")
        if code == 0:
            print(f"check: fail, the installer replaced a running install (exit {EXIT_INSTALLED_ANYWAY})")
            return EXIT_INSTALLED_ANYWAY
        after = sha256(client)
        summary["sha_after_refusal"] = after
        if after != before:
            print(f"check: fail, the installed client changed while the installer was refusing (exit {EXIT_FILE_CHANGED})")
            return EXIT_FILE_CHANGED
        if log.exists():
            lines = [line for line in log.read_text(encoding="utf-8", errors="replace").splitlines() if "running" in line.lower()]
            for line in lines[-5:]:
                print(f"check: the installer said: {line.strip()}")
    finally:
        running.terminate()
        try:
            running.wait(timeout=30)
        except subprocess.TimeoutExpired:
            running.kill()
        summary["client_stopped"] = True

    if not wait_for(lambda: not mutex_open(), 60):
        print("check: fail, the mutex outlived the client, so nothing could ever install")
        return EXIT_REFUSED_WHEN_IDLE
    print(f"check: nothing holds {MUTEX} now")

    code = run_installer(setup, Path("upgrade-when-quit.log"))
    summary["when_quit_exit"] = code
    print(f"check: the installer exited {code} with Drishti quit")
    if code != 0:
        print(f"check: fail, the installer refuses when nothing is running (exit {EXIT_REFUSED_WHEN_IDLE})")
        return EXIT_REFUSED_WHEN_IDLE

    summary["result"] = "ok"
    if args.out:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "upgrade-while-running.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("check: ok, refused while running and installed once quit")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
