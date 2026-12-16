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
    """The backend that really moves the pointer and types, on the platform we ship.

    There is one: SendInput on Windows. Live input on another platform has no
    backend here, and saying so is better than reaching for one that cannot load.
    """
    if sys.platform != "win32":
        raise RuntimeError(f"live input is Windows only; this is {sys.platform}")
    from .windows import WindowsBackend

    return WindowsBackend()


def make_input_backend(live: bool) -> Any:
    return live_backend() if live else DryRunBackend()
