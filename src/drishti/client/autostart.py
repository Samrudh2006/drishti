"""Start Drishti when the person signs in, on each platform's own mechanism.

Why this is part of the product and not a shortcut in a folder: the pill and the chord
are the way back to a screen the model has covered, and a program the person has to
remember to start after every reboot is not there at the moment the chord is pressed.
An app that has to be launched first is a step between the problem and the fix.

Three mechanisms, because there is no shared one:

* Windows keeps it in `HKCU\\...\\CurrentVersion\\Run`, per user, which is the same place
  the installer's own task writes, under the same value name, so the two routes do not
  disagree and either can turn the other's on.
* Linux desktops read `$XDG_CONFIG_HOME/autostart/*.desktop`. Written here rather than
  by a package, because the client is shipped as a program as well as a package.
* macOS reads a LaunchAgent plist in `~/Library/LaunchAgents`. Written and never run:
  there is no Mac here, and the test that covers it says so in its skip reason instead
  of passing.

Everything here is per user and reversible by the same command that turned it on.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "Drishti"
LABEL = "dev.drishti.client"


def command() -> list[str]:
    """The program to start at sign-in: this one, however this one was started."""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    return [sys.executable, "-m", "drishti.client"]


def _quoted(parts: list[str]) -> str:
    return " ".join(f'"{part}"' if " " in part else part for part in parts)


def desktop_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "autostart" / "drishti.desktop"


def plist_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def desktop_entry() -> str:
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Drishti\n"
        "Comment=the panel behind Ctrl Alt Space\n"
        f"Exec={_quoted(command())}\n"
        "Terminal=false\n"
        "X-GNOME-Autostart-enabled=true\n"
    )


def plist() -> str:
    arguments = "".join(f"        <string>{part}</string>\n" for part in command())
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
        '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
        '<plist version="1.0">\n'
        "<dict>\n"
        f"    <key>Label</key>\n    <string>{LABEL}</string>\n"
        "    <key>ProgramArguments</key>\n    <array>\n"
        f"{arguments}"
        "    </array>\n"
        "    <key>RunAtLoad</key>\n    <true/>\n"
        "</dict>\n"
        "</plist>\n"
    )


def _registry() -> Any:
    """The registry module, typed loosely: its names only exist on Windows."""
    import winreg

    return winreg


def _windows_value() -> str | None:
    winreg: Any = _registry()
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value, _ = winreg.QueryValueEx(key, VALUE_NAME)
    except OSError:
        return None
    return str(value)


def is_enabled() -> bool:
    if os.name == "nt":
        try:
            return _windows_value() is not None
        except Exception:
            return False
    if sys.platform == "darwin":
        return plist_path().exists()
    return desktop_path().exists()


def enable() -> bool:
    """True when Drishti will start at the next sign-in. Never raises."""
    try:
        if os.name == "nt":
            winreg: Any = _registry()
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, _quoted(command()))
            return True
        if sys.platform == "darwin":
            target = plist_path()
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(plist(), encoding="utf-8")
            return True
        target = desktop_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(desktop_entry(), encoding="utf-8")
        return True
    except OSError:
        return False


def disable() -> bool:
    """True when nothing will start at sign-in. True when there was nothing to remove."""
    try:
        if os.name == "nt":
            winreg: Any = _registry()
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                    winreg.DeleteValue(key, VALUE_NAME)
            except FileNotFoundError:
                return True
            return True
        if sys.platform == "darwin":
            plist_path().unlink(missing_ok=True)
            return True
        desktop_path().unlink(missing_ok=True)
        return True
    except OSError:
        return False


def sentence() -> str:
    """What a person reads after asking, in the words of what actually happened."""
    if is_enabled():
        return "Drishti starts when you sign in."
    return "Drishti does not start when you sign in."
