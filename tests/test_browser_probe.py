"""A machine whose browser will not start is a skip with a reason, not a red product."""

from __future__ import annotations

from drishti.browser.cdp import BrowserUnavailable
from tests.browser_probe import probe, reason_to_skip

SAID = "the browser never opened its debugging port: executable C:\\chrome.exe; --version printed nothing"


class Started:
    """Stands in for a browser that came up, and records that it was stopped."""

    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


def test_a_browser_that_will_not_start_is_a_reason_not_an_error() -> None:
    def broken() -> Started:
        raise BrowserUnavailable(SAID)

    assert probe(broken) == SAID


def test_a_browser_that_starts_is_not_a_reason_and_is_stopped() -> None:
    started = Started()

    assert probe(lambda: started) is None
    assert started.closed


def test_the_skip_names_the_browser_as_the_reason() -> None:
    reason = reason_to_skip(SAID)

    assert reason is not None
    assert "browser will not start" in reason
    assert SAID in reason
    assert reason_to_skip(None) is None
