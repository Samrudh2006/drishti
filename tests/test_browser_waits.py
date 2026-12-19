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


def test_a_control_that_is_on_its_way_is_waited_for() -> None:
    class Appearing:
        def __init__(self, after: int) -> None:
            self.after = after
            self.asked = 0

        def box_of(self, selector: str) -> Any:
            self.asked += 1
            return (0, 0, 10, 10) if self.asked > self.after else None

    page = Appearing(after=2)
    assert cdp.wait_for_box(page, "#go", seconds=2.0) == (0, 0, 10, 10)
    assert page.asked == 3


def test_a_control_that_never_arrives_is_none_after_the_deadline() -> None:
    class Never:
        def box_of(self, selector: str) -> Any:
            return None

    assert cdp.wait_for_box(Never(), "#go", seconds=0.15) is None
