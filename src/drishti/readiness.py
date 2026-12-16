"""What this machine can actually do, piece by piece.

`drishti doctor` already reports the engine's own health. This reports the pieces
*our* client needs, each with the honest answer for the machine it runs on, so a
missing microphone library or a missing Windows is a sentence rather than a
traceback at the moment the user holds the key.
"""

from __future__ import annotations

import importlib.util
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


def pieces() -> list[Piece]:
    """Every piece the live loop needs, in the order it uses them."""
    windows = sys.platform == "win32"
    found: list[Piece] = []

    found.append(
        Piece(
            "keyboard hold",
            windows,
            "WH_KEYBOARD_LL hook" if windows else "needs Windows",
        )
    )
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
    found.append(Piece("listening pill", windows, "layered window" if windows else "needs Windows"))
    found.append(
        Piece(
            "element tree (UIA)",
            windows and _has("uiautomation"),
            # UIAutomation is a Windows API. Off Windows the honest answer is the
            # platform, not an extra to install: pip cannot make it work here.
            "uiautomation"
            if windows and _has("uiautomation")
            else ("needs Windows" if not windows else "install the 'uia' extra (uiautomation)"),
        )
    )
    found.append(Piece("screen capture", windows, "capture ladder" if windows else "needs Windows"))
    found.append(
        Piece(
            # Reading the tree and acting on it are different abilities: a machine
            # can list elements and still have to move the pointer to press one.
            "element actions (UIA patterns)",
            windows and _has("uiautomation"),
            "Invoke, SetValue, Select: the pointer stays put"
            if windows and _has("uiautomation")
            else ("needs Windows" if not windows else "install the 'uia' extra (uiautomation)"),
        )
    )
    return found


def missing() -> list[Piece]:
    return [piece for piece in pieces() if not piece.ok]


def ready() -> bool:
    return not missing()
