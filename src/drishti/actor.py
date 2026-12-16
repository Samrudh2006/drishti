"""A harness client that carries out the commands it is sent, on Windows.

The harness answers every command with an acknowledgement, which proves the
protocol and proves nothing about the desktop. This actor is what turns a
harness run into a real end-to-end one: it opens the app, moves the pointer,
types the text, and then the frame captured afterwards is a genuine picture of
this software driving a real machine.

Only three verbs act, because those are the three the CI plan uses. Anything
else is acknowledged as unsupported rather than silently pretended: a fake
success is the failure this module exists to avoid.
"""

from __future__ import annotations

import os
import subprocess
import sys
from typing import Any

__all__ = ["DesktopActor", "Unsupported"]

# Only these are carried out. A wider verb set belongs with the real client,
# not with the stand-in that exists to prove the path.
SUPPORTED = ("open", "type", "move", "click")


class Unsupported(RuntimeError):
    """The command is one this actor will not carry out."""


class DesktopActor:
    """Carries out `open`, `type`, `move` and `click` on a real desktop."""

    def __init__(self, platform: str | None = None) -> None:
        if (platform or sys.platform) != "win32":
            raise RuntimeError("the desktop actor drives a real Windows desktop; this is not one")

    def run(self, cmd: dict[str, Any]) -> dict[str, Any]:
        """Carry out one command. Returns what was done, for the acknowledgement."""
        line = str(cmd.get("line", ""))
        verb, _, rest = line.partition(" ")
        verb = verb.strip()
        if verb not in SUPPORTED:
            raise Unsupported(f"the harness actor does not carry out {verb!r}")
        if verb == "open":
            target = rest.strip().strip('"')
            self._open(target)
            return {"via": "harness-actor", "did": f"open {target}"}
        if verb == "type":
            text = rest.strip().strip('"')
            self._type(text)
            return {"via": "harness-actor", "did": f"type {len(text)} chars"}
        numbers = [int(part) for part in rest.split() if part.lstrip("-").isdigit()]
        if len(numbers) < 2:
            raise Unsupported(f"{verb} needs a point: {line!r}")
        self._point(numbers[0], numbers[1])
        if verb == "click":
            self._click()
        return {"via": "harness-actor", "did": f"{verb} {numbers[0]} {numbers[1]}"}

    # -- the OS calls -------------------------------------------------------

    def _open(self, target: str) -> None:
        """Start an app by name, the way the Start menu would."""
        exe = {"notepad": "notepad.exe", "calculator": "calc.exe", "paint": "mspaint.exe"}.get(
            target.strip().lower(), target
        )
        subprocess.Popen([exe], close_fds=True)  # noqa: S603 - a fixed name or the plan's own text
        # Give the window a moment to appear: the next frame is the evidence.
        import time

        time.sleep(1.5)

    def _type(self, text: str) -> None:
        """Type text as unicode key events, so nothing depends on a keyboard layout."""
        import ctypes

        KEYEVENTF_UNICODE = 0x0004
        KEYEVENTF_KEYUP = 0x0002

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [
                ("wVk", ctypes.c_ushort),
                ("wScan", ctypes.c_ushort),
                ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
            ]

        class INPUT(ctypes.Structure):
            _fields_ = [("type", ctypes.c_ulong), ("ki", KEYBDINPUT)]

        user32 = ctypes.windll.user32  # type: ignore[attr-defined]  # Windows only
        for char in text:
            for flags in (KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP):
                record = INPUT(type=1, ki=KEYBDINPUT(0, ord(char), flags, 0, None))
                user32.SendInput(1, ctypes.byref(record), ctypes.sizeof(INPUT))
            import time

            time.sleep(0.01)

    def _point(self, x: int, y: int) -> None:
        import ctypes

        ctypes.windll.user32.SetCursorPos(int(x), int(y))  # type: ignore[attr-defined]

    def _click(self) -> None:
        import ctypes

        MOUSEEVENTF_LEFTDOWN = 0x0002
        MOUSEEVENTF_LEFTUP = 0x0004
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)


def actor_for_platform(platform: str) -> DesktopActor | None:
    """An actor on a Windows desktop, None anywhere else."""
    if platform == "win32" and os.name == "nt":
        return DesktopActor()
    return None
