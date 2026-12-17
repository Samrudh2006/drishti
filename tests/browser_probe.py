"""Whether this machine's browser can actually be started, and what it says if not.

A runner can have Chrome on disk and still not be able to run it: no display, a
policy that kills the process, a port it will not open. `available()` only asks
whether the executable exists, so a machine like that reaches the launch and
errors once per test. That is the runner's condition and says nothing about the
product, so the browser tests ask this first and skip with the browser's own
words instead.
"""

from __future__ import annotations

from typing import Callable, Protocol


class Stoppable(Protocol):
    """What a started browser has to be able to do here: stop."""

    def close(self) -> None: ...


def probe(launch: Callable[[], Stoppable]) -> str | None:
    """None when the browser starts and stops again; otherwise why it would not."""
    from drishti.browser.cdp import BrowserUnavailable

    try:
        started = launch()
    except BrowserUnavailable as exc:
        return str(exc)
    started.close()
    return None


def reason_to_skip(says: str | None) -> str | None:
    """The sentence the browser tests skip with, or None when there is nothing to say."""
    if says is None:
        return None
    return f"this machine's browser will not start: {says}"
