"""A page is read only after it says it has loaded.

The tab is created with its address and the browser answers with a WebSocket before the
document is parsed. Three failures in one night came from reading at that moment: the
Docs body, the Sheets cell box, and the brain's "listening" line printed before the port
was bound. This pins the one wait every caller now gets.
"""

from __future__ import annotations

from typing import Any

from drishti.browser import cdp


class Slow:
    """A page that answers `document.readyState` with the states in order."""

    def __init__(self, states: list[str]) -> None:
        self.states = states
        self.asked = 0

    def evaluate(self, expression: str, **_kwargs: Any) -> str:
        assert expression == "document.readyState"
        self.asked += 1
        return self.states[min(self.asked - 1, len(self.states) - 1)]


def test_a_page_that_is_still_loading_is_waited_for() -> None:
    page = Slow(["loading", "interactive", "complete"])
    assert cdp.wait_loaded(page, seconds=2.0) is True
    assert page.asked == 3


def test_a_page_that_never_finishes_does_not_hang_the_caller() -> None:
    page = Slow(["loading"])
    assert cdp.wait_loaded(page, seconds=0.2) is False


def test_a_page_whose_read_raises_is_not_waited_for_forever() -> None:
    class Broken:
        def evaluate(self, expression: str, **_kwargs: Any) -> str:
            raise cdp.CdpError("the page went away")

    assert cdp.wait_loaded(Broken(), seconds=0.2) is False
