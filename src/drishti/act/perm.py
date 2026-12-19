"""Asking macOS for the permissions we report.

The doctor could always say what was missing and never asked for it, so a person
read "Post events: MISSING" and had to find the pane in System Settings by hand.
macOS has a request call for each of the four panes that matter here, and each one
shows the system's own prompt the first time the app asks for it.

Asking is neither blocking nor fatal. A declined prompt leaves the same row
MISSING, the doctor line still says which pane and which settings URL, and the app
opens: a person who does not want to grant a permission should still be able to run
it and read what it cannot do.
"""

from __future__ import annotations

import sys
from typing import Any, Callable

# The four panes the doctor reports that macOS can be asked about, in the order
# they are worth asking for: without capture nothing is seen, without the tap a
# person cannot interrupt, without posting nothing is typed, and Accessibility is
# what lets a control be read and pressed by name.
ASKABLE = ("Screen Recording", "Input Monitoring", "Post events", "Accessibility")


def _bindings() -> dict[str, Callable[[], Any]]:
    """The system calls that ask, keyed by the row they answer.

    One function so a test can stand in for macOS, because the calls themselves are
    the only part of this that cannot run on a Linux box. A symbol the running macOS
    does not have (the listen and post requests are 10.15 and later) is left out
    rather than stubbed: the preflight the doctor reads still reports it.
    """
    if sys.platform != "darwin":
        return {}
    calls: dict[str, Callable[[], Any]] = {}
    try:
        import Quartz

        calls["Screen Recording"] = Quartz.CGRequestScreenCaptureAccess
        calls["Input Monitoring"] = Quartz.CGRequestListenEventAccess
        calls["Post events"] = Quartz.CGRequestPostEventAccess
    except Exception:
        pass
    try:
        import ApplicationServices

        def accessibility() -> bool:
            # The prompt variant of the trust check: the plain one only reads the
            # answer, and the answer stays "no" for ever if nobody ever asks.
            return bool(
                ApplicationServices.AXIsProcessTrustedWithOptions(
                    {ApplicationServices.kAXTrustedCheckOptionPrompt: True}
                )
            )

        calls["Accessibility"] = accessibility
    except Exception:
        pass
    return calls


def ask() -> list[str]:
    """Ask for every permission this app can ask for. Returns the ones it asked.

    Idempotent from the system's side: once a pane has been granted or refused, the
    request returns the decision instead of prompting again, so calling this on each
    start is not a nag. A call that raises is skipped and the rest are still asked.
    """
    asked: list[str] = []
    for name, call in _bindings().items():
        try:
            call()
        except Exception:
            continue
        asked.append(name)
    return asked
