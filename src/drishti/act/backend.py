"""Choose the OS input backend: dry-run records events, live posts them."""

from __future__ import annotations

import sys
from typing import Any

from .events import OSEvent


class DryRunBackend:
    """Records events instead of posting them. Injects nothing."""

    name = "dry-run"

    def __init__(self) -> None:
        self.posted: list[OSEvent] = []

    def post(self, e: OSEvent) -> None:
        self.posted.append(e)


def live_backend() -> Any:
    """The backend that really moves the pointer and types, on each platform we ship.

    Windows posts SendInput. Linux asks the X server to synthesize the event
    through XTest, which is the only way an X client can produce a click a
    toolkit sees as real; a Wayland session has no X server to extend, so it is
    refused in words rather than half-working. macOS posts a CGEvent to the HID
    event tap, which needs the Accessibility grant - macOS accepts the event
    without it and drops it, so a session that has not been granted it is refused
    here with the pane to open rather than posting into nothing.
    """
    if sys.platform.startswith("linux"):
        from .linux import LinuxBackend, available as linux_available

        if not linux_available():
            raise RuntimeError(
                "live input on Linux needs an X server with the XTest extension; "
                "this session has no DISPLAY, or it is Wayland without one"
            )
        return LinuxBackend()
    if sys.platform == "darwin":
        from .macos import REFUSAL, QuartzBackend, available as mac_available

        if not mac_available():
            raise RuntimeError(REFUSAL)
        return QuartzBackend()
    if sys.platform != "win32":
        raise RuntimeError(f"live input has no backend on {sys.platform} yet")
    from .windows import WindowsBackend

    return WindowsBackend()


def make_input_backend(live: bool) -> Any:
    return live_backend() if live else DryRunBackend()
