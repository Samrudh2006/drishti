"""A windowed client with a dead brain: one sentence on screen, and status 4.

The sentence and the status are tested through a stream on Linux, which proves the
wording and the number but not the thing a person actually meets: a build with no
console, a message box in front of them, and a status a shortcut can read. This script
is that proof, and it is the only place it can happen, because it needs a real windowed
exe on a real Windows desktop.

What it asserts, in order:
1. Nothing is listening at the address, so the client cannot reach a brain.
2. A dialog appears that belongs to the client's own process, and exactly one: two
   failures each saying their piece would stack two boxes, and the second is behind the
   first, which reads to a person as a hang.
3. The dialog's text is the sentence: it names the address and says what to try, and it
   carries no type name and no traceback.
4. Dismissing it leaves the process with status 4.

A windowed exe started from PowerShell does not set $LASTEXITCODE, which is why this is
a Python check that reads the process's own exit code rather than a shell line that
looks at a variable.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import re
import socket
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DIALOG_CLASS = "#32770"  # the class Windows gives a message box


def carries_class_name(text: str) -> bool:
    """Whether the sentence reads like a stack trace rather than a message.

    Any exception class name counts, not only the two we have seen: the narrow check
    let "ConnectionRefusedError" through on run 50036665589. The OS's own code words are
    not class names - "WinError 1225" is the diagnostic a person quotes to whoever helps
    them, and run 50037279200 failed because this check called it a class name.
    """
    if "Traceback" in text:
        return True
    for found in re.finditer(r"\b[A-Z][A-Za-z]*(?:Error|Exception)\b", text):
        if found.group(0) not in {"WinError"}:
            return True
    return False


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def descendants(pid: int) -> set[int]:
    """The pid and every process it started.

    A PyInstaller one-file build is a bootloader that re-executes itself: the window
    belongs to the child, not to the process the checker launched. Run 50035005125
    printed "decided" then "box-opening" and never "box-returned", and no dialog was
    found, because the checker was asking about the bootloader's pid and the box was on
    its child's.
    """
    TH32CS_SNAPPROCESS = 0x00000002

    class PROCESSENTRY32(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", ctypes.c_char * 260),
        ]

    kernel32 = ctypes.windll.kernel32
    snapshot = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    parents: dict[int, int] = {}
    try:
        entry = PROCESSENTRY32()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32)
        more = kernel32.Process32First(snapshot, ctypes.byref(entry))
        while more:
            parents[int(entry.th32ProcessID)] = int(entry.th32ParentProcessID)
            more = kernel32.Process32Next(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)
    family = {pid}
    changed = True
    while changed:
        changed = False
        for child, parent in parents.items():
            if parent in family and child not in family:
                family.add(child)
                changed = True
    return family


def dialogs_of(pid: int) -> list[tuple[int, str]]:
    """Every top-level dialog this process or a process it started owns."""
    user32 = ctypes.windll.user32
    family = descendants(pid)
    found: list[tuple[int, str]] = []

    def callback(hwnd: Any, _param: Any) -> bool:
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value not in family:
            return True
        name = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, name, 64)
        if name.value != DIALOG_CLASS:
            return True
        text: list[str] = []

        def child(handle: Any, _p: Any) -> bool:
            length = user32.GetWindowTextLengthW(handle)
            if length:
                buffer = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(handle, buffer, length + 1)
                if buffer.value.strip():
                    text.append(buffer.value.strip())
            return True

        user32.EnumChildWindows(hwnd, ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(child), 0)
        found.append((int(hwnd), " ".join(text)))
        return True

    user32.EnumWindows(ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(callback), 0)
    return found


def dismiss(hwnd: int) -> None:
    """Close the box the way a person does: the window's own close."""
    WM_CLOSE = 0x0010
    ctypes.windll.user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", default="dist/drishti-client.exe")
    parser.add_argument("--out", default="dead-brain", help="folder for the report")
    parser.add_argument("--wait", type=float, default=60.0, help="how long to wait for the box")
    args = parser.parse_args(argv)

    if sys.platform != "win32":
        print("this check drives a real windowed exe on Windows; there is nothing to do here")
        return 0

    exe = ROOT / args.exe
    out = ROOT / args.out
    out.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {"exe": str(exe), "exe_exists": exe.is_file()}
    if not exe.is_file():
        report["failed"] = "no packaged client at that path"
        (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report, indent=2))
        return 2

    port = free_port()
    address = f"ws://127.0.0.1:{port}/v1/session"
    report["address"] = address
    if _listening(port):
        report["failed"] = "something is listening on the port, so the brain is not dead"
        (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report, indent=2))
        return 2

    # No --log on purpose: a windowed build has no streams, so the sentence has to reach
    # a person through the box. That is the path this check exists for.
    # The markers say which of three bugs this is when no box is found: the failure path
    # never ran, the box call failed or blocked, or the box exists and cannot be
    # enumerated. They are printed in the report whatever happens.
    markers_path = out / "markers.txt"
    if markers_path.exists():
        markers_path.unlink()
    environment = dict(os.environ, DRISHTI_CLIENT_MARKER=str(markers_path))
    # --mode dry-run on purpose: without it a runner that cannot drive a desktop is
    # refused on its mode before the socket is ever opened, so the dead-brain sentence is
    # never reached. Run 50035997652 found exactly that box - "Drishti cannot do that on
    # this machine" - which the bare-run step already covers. This check is about the
    # brain that is not there, so the mode has to be one this machine offers.
    # DETACHED_PROCESS | CREATE_NO_WINDOW: the child gets no console, so a windowed build's
    # sys.stdout is None and the box path is the one that runs. Without this the child
    # inherits the runner's console, prints the sentence into it, and returns before the
    # box - so the check asserted a box that its own launch made unreachable, and reported
    # "no dialog appeared at all" while the product was doing exactly what it should.
    DETACHED_PROCESS = 0x00000008
    CREATE_NO_WINDOW = 0x08000000
    process = subprocess.Popen(
        [str(exe), "--mode", "dry-run", "--url", address, "--seconds", "5"],
        env=environment,
        creationflags=DETACHED_PROCESS | CREATE_NO_WINDOW,
        close_fds=True,
    )
    report["pid"] = process.pid
    deadline = time.monotonic() + args.wait
    seen: list[tuple[int, str]] = []
    while time.monotonic() < deadline:
        seen = dialogs_of(process.pid)
        if seen:
            break
        if process.poll() is not None:
            break
        time.sleep(0.5)
    report["dialogs"] = [{"hwnd": hwnd, "text": text} for hwnd, text in seen]
    report["dialog_count"] = len(seen)

    problems: list[str] = []
    if not seen:
        problems.append("no dialog appeared at all, which is the silent window this check is for")
    if len(seen) > 1:
        problems.append(f"{len(seen)} dialogs stacked; a person would dismiss one and think it had hung")
    text = " ".join(t for _, t in seen)
    if seen:
        if address not in text:
            problems.append("the sentence did not name the address")
        if "drishti serve" not in text:
            problems.append("the sentence did not say what to try")
        if carries_class_name(text):
            problems.append("the sentence carried an exception class name or a traceback")

    for hwnd, _ in seen:
        dismiss(hwnd)
    try:
        code = process.wait(timeout=30)
    except subprocess.TimeoutExpired:
        process.kill()
        code = None
        problems.append("the client did not exit after the box was dismissed")
    report["exit_code"] = code
    if code != 4:
        problems.append(f"the client exited {code}, not 4")

    try:
        report["markers"] = markers_path.read_text(encoding="utf-8").splitlines()
    except Exception:
        report["markers"] = []
    if not report["markers"]:
        problems.append("the client wrote no marker at all, so the failure path never ran")

    report["problems"] = problems
    (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if not problems else 1


def _listening(port: int) -> bool:
    with socket.socket() as sock:
        sock.settimeout(0.3)
        return sock.connect_ex(("127.0.0.1", port)) == 0


if __name__ == "__main__":
    sys.exit(main())
