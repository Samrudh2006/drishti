"""Choose the OS input backend: dry-run records events, live posts them."""

from __future__ import annotations

import sys
from typing import Any

# The dry-run backend and the macOS injector are the one part of the package left
# in the vendored tree: Quartz cannot be ported as it is (it imports pyobjc's
# Quartz, which a Windows build does not have) and deleting it is a separate
# decision. Everything that uses a backend reaches it through this module.
from vendored.act.quartz import DryRunBackend, QuartzBackend


def live_backend() -> Any:
    if sys.platform == "win32":
        from .windows import WindowsBackend

        return WindowsBackend()
    return QuartzBackend()


def make_input_backend(live: bool) -> Any:
    return live_backend() if live else DryRunBackend()
