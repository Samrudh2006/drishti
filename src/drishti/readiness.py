"""What this machine can actually do, piece by piece.

`drishti doctor` already reports the engine's own health. This reports the pieces
*our* client needs, each with the honest answer for the machine it runs on, so a
missing microphone library or a missing Windows is a sentence rather than a
traceback at the moment the user holds the key.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import sys
from dataclasses import dataclass


@dataclass(frozen=True)
class Piece:
    name: str
    ok: bool
    detail: str

    def line(self) -> str:
        return f"{'ok  ' if self.ok else 'MISS'} {self.name}: {self.detail}"


def _has(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except Exception:
        return False


def _linux_has_bus() -> bool:
    """Whether this session has an accessibility bus to read the tree from.

    `gdbus` is how the AT-SPI calls are made, and `DBUS_SESSION_BUS_ADDRESS` is the
    session the desktop's applications registered on. Both are needed; either one
    missing is a sentence rather than a traceback.
    """
    return shutil.which("gdbus") is not None and bool(os.environ.get("DBUS_SESSION_BUS_ADDRESS"))


def _linux_display() -> str:
    """`x11`, `wayland`, or empty when this session has no display at all."""
    if os.environ.get("DISPLAY"):
        return "x11"
    if os.environ.get("WAYLAND_DISPLAY"):
        return "wayland"
    return ""


def pieces() -> list[Piece]:
    """Every piece the live loop needs, in the order it uses them.

    One list for every desktop, with the honest answer for the machine it is running
    on. Linux used to get "needs Windows" for five pieces that work there - a first
    run that told a Linux user to install Windows is worse than no first run, because
    it is confidently wrong. What Linux cannot do yet is said as what it is: the talk
    chord and the pill draw on X11 but this build's client does not open the voice
    loop with them, so they are reported missing rather than promised.
    """
    windows = sys.platform == "win32"
    linux = sys.platform.startswith("linux")
    found: list[Piece] = []

    if windows:
        found.append(Piece("keyboard hold", True, "WH_KEYBOARD_LL hook"))
    elif linux:
        found.append(
            Piece(
                "keyboard hold",
                False,
                "Ctrl+Alt+Space can be grabbed on X11 (XGrabKey), but this build's client "
                "does not open the talk loop with it yet; typing and click-by-name work without it",
            )
        )
    else:
        found.append(Piece("keyboard hold", False, "needs Windows or an X11 desktop"))
    found.append(
        Piece(
            "microphone",
            _has("sounddevice"),
            "sounddevice installed" if _has("sounddevice") else "install the 'voice' extra (sounddevice)",
        )
    )
    speech = "faster_whisper" if _has("faster_whisper") else ""
    found.append(
        Piece(
            "speech recognition",
            bool(speech) or shutil.which("whisper") is not None,
            "faster-whisper" if speech else "no local recogniser; set a command backend or install faster-whisper",
        )
    )
    if windows:
        found.append(Piece("listening pill", True, "layered window"))
    elif linux:
        found.append(
            Piece(
                "listening pill",
                False,
                "draws on X11 as a depth-32 window, but this build's client does not open it yet",
            )
        )
    else:
        found.append(Piece("listening pill", False, "needs Windows or an X11 desktop"))
    if windows:
        has_uia = _has("uiautomation")
        found.append(
            Piece(
                "element tree",
                has_uia,
                "uiautomation" if has_uia else "install the 'uia' extra (uiautomation)",
            )
        )
    elif linux:
        found.append(
            Piece(
                "element tree",
                _linux_has_bus(),
                "AT-SPI over gdbus"
                if _linux_has_bus()
                else "install gdbus and at-spi2-core (apt install libglib2.0-bin at-spi2-core), "
                "and start the client inside the desktop session",
            )
        )
    else:
        found.append(Piece("element tree", False, "needs Windows (UI Automation) or Linux (AT-SPI)"))
    if windows:
        found.append(Piece("screen capture", True, "capture ladder"))
    elif linux:
        display = _linux_display()
        found.append(
            Piece(
                "screen capture",
                bool(display),
                {
                    "x11": "X11 capture (mss)",
                    "wayland": "Wayland: the desktop portal, one monitor at a time",
                }.get(display, "no DISPLAY or WAYLAND_DISPLAY: start the client inside the desktop session"),
            )
        )
    else:
        found.append(Piece("screen capture", False, "needs Windows or an X11 desktop"))
    if windows:
        has_uia = _has("uiautomation")
        found.append(
            Piece(
                # Reading the tree and acting on it are different abilities: a machine
                # can list elements and still have to move the pointer to press one.
                "element actions",
                has_uia,
                "Invoke, SetValue, Select: the pointer stays put"
                if has_uia
                else "install the 'uia' extra (uiautomation)",
            )
        )
    elif linux:
        found.append(
            Piece(
                "element actions",
                _linux_has_bus(),
                "the pointer goes to the element's box (XTest)"
                if _linux_has_bus()
                else "needs the AT-SPI tree above; the press itself is XTest and needs no extra",
            )
        )
    else:
        found.append(Piece("element actions", False, "needs Windows (UI Automation) or Linux (AT-SPI)"))
    return found


def missing() -> list[Piece]:
    return [piece for piece in pieces() if not piece.ok]


def ready() -> bool:
    return not missing()
