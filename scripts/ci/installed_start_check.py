"""What a person sees when they click Start Drishti.

The installer's own step started the exe, slept six seconds, printed whether it had
exited, and passed either way. That proves a process existed. It does not prove a
person saw anything, and until tonight nobody had checked: a bare launch is
background mode with no app named, `Client.open` refuses that pair in words, and a
windowed build shows that sentence in a modal box and exits 1. Every person who
installed v0.1.2 met an error box first.

So this asserts the thing the product claims, through the door a person uses:

* the Start menu shortcut is launched the way Explorer launches it, with no
  arguments, because that is the part that was wrong;
* a visible top-level window whose title is the first-run page's title appears
  within the timeout, and the client is still running while it is there;
* the screen before and after are different pictures, kept as the evidence a
  person can look at.

When it fails it says which of those was missing. A client that exits gets a second
launch, directly and with a log, so the failure carries the exit code and the last
lines of what it said instead of "no window".

Windows only: the shortcut, the window enumeration and the screen grab are Windows.
"""

from __future__ import annotations

import argparse
import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

PAGE_TITLE = "Drishti: first run"
CLIENT = "drishti-client.exe"


def windows() -> list[tuple[int, str]]:
    """Every visible top-level window, as (handle, title)."""
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    found: list[tuple[int, str]] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)  # type: ignore[misc]
    def each(hwnd: int, _param: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length:
            buffer = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buffer, length + 1)
            found.append((int(hwnd), buffer.value))
        return True

    user32.EnumWindows(each, 0)
    return found


def titled(part: str) -> list[str]:
    return [title for _handle, title in windows() if part.lower() in title.lower()]


def client_running() -> bool:
    """Whether the client process is alive, by name, without a handle to it."""
    finished = subprocess.run(
        ["tasklist", "/FI", f"IMAGENAME eq {CLIENT}", "/NH"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    return CLIENT.lower() in (finished.stdout or "").lower()


def shortcut() -> Path:
    """The Start menu entry the installer created, found rather than assumed."""
    programs = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    named = list(programs.rglob("Drishti.lnk"))
    if named:
        return named[0]
    any_named = [path for path in programs.rglob("*.lnk") if "drishti" in path.name.lower()]
    if any_named:
        return any_named[0]
    raise SystemExit(f"no Drishti shortcut under {programs}; the installer did not create one")


def grab(path: Path) -> None:
    from PIL import ImageGrab

    path.parent.mkdir(parents=True, exist_ok=True)
    ImageGrab.grab().save(path)


def direct_launch(out: Path) -> int:
    """The failure path: run the exe with a log and hand back what it said."""
    install = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Drishti"
    exe = install / CLIENT
    if not exe.is_file():
        print(f"the installed client is not at {exe}")
        return 1
    log = out / "client-direct.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    finished = subprocess.run([str(exe), "--log", str(log), "--seconds", "8"], timeout=120)
    print(f"a direct launch exited {finished.returncode}")
    if log.is_file():
        lines = log.read_text(encoding="utf-8", errors="replace").strip().splitlines()
        for line in lines[-6:]:
            print(f"  client: {line}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="installed-start", help="folder for the screenshots")
    parser.add_argument("--timeout", type=float, default=60.0, help="how long to wait for the page")
    args = parser.parse_args(argv)
    if sys.platform != "win32":
        print("SKIP: the shortcut, the window enumeration and the screen grab are Windows")
        return 0
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    entry = shortcut()
    print(f"shortcut: {entry}")
    grab(out / "0-before.png")
    os.startfile(str(entry))  # type: ignore[attr-defined]  # what Explorer does with a double-click

    deadline = time.monotonic() + args.timeout
    seen: list[str] = []
    while time.monotonic() < deadline:
        seen = titled("Drishti")
        if any(PAGE_TITLE.lower() in title.lower() for title in seen):
            break
        time.sleep(1.0)
    time.sleep(1.5)
    grab(out / "1-after.png")

    page = [title for title in seen if PAGE_TITLE.lower() in title.lower()]
    if not page:
        print(f"FAIL: no window titled {PAGE_TITLE!r} appeared in {args.timeout:.0f} s")
        print(f"  windows with Drishti in the title: {seen or 'none'}")
        print(f"  the client process is {'alive' if client_running() else 'gone'}")
        direct_launch(out)
        return 1
    if not client_running():
        print("FAIL: the page window is there but no client process is running behind it")
        direct_launch(out)
        return 1
    before = (out / "0-before.png").read_bytes()
    after = (out / "1-after.png").read_bytes()
    if before == after:
        print("FAIL: the screen did not change, so nothing was actually put in front of the person")
        return 1
    print(f"PASS: the shortcut opened {page[0]!r}, the client is running, and the screen changed")
    print(f"screenshots: {out / '0-before.png'} and {out / '1-after.png'}")
    subprocess.run(["taskkill", "/IM", CLIENT, "/F"], capture_output=True, timeout=30)
    return 0


if __name__ == "__main__":
    sys.exit(main())
