"""Which tasks go to an API and which go to the screen.

The claim this file exists for is the one that shapes the product: Drishti's value is
where there is no API. Everywhere else an API is better, and the proof is that a task
a provider serves never reaches the screen at all.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from drishti import capabilities, deliver


@pytest.fixture(autouse=True)
def _no_providers() -> Any:
    """Each test starts from the build's own state: no provider is wired."""
    capabilities.clear()
    yield
    capabilities.clear()


def test_with_no_provider_nothing_is_routed_to_an_api() -> None:
    """An empty table is the honest state of a capability with no implementation."""
    assert capabilities.route_for("add a row to my google sheet") is None
    # Where it went before this change is where it still goes: the screen/artifact
    # split is not this module's business, and the API route does not exist yet.
    assert deliver.route("add a row to my google sheet") != "api"


def test_a_served_topic_never_reaches_the_screen() -> None:
    capabilities.register("google_sheets", "fake-sheets")
    assert capabilities.route_for("add a row to my google sheet") is not None
    assert deliver.route("add a row to my google sheet") == "api"


def test_an_instruction_that_names_a_screen_verb_is_not_an_api_call() -> None:
    """`click the save button in google sheets` is a click, not an API call."""
    capabilities.register("google_sheets", "fake-sheets")
    assert capabilities.route_for("click the save button in google sheets") is None
    assert deliver.route("click the save button in google sheets") != "api"


def test_a_file_the_person_asked_to_be_built_is_still_built_here() -> None:
    """A provider for sheets does not turn "make me a spreadsheet" into an API call."""
    capabilities.register("google_sheets", "fake-sheets")
    assert deliver.route("make me a spreadsheet of the numbers") == "artifact"


def test_an_instruction_that_names_a_click_never_builds_a_file() -> None:
    """The misroute: "sheets" is a file noun, so a click used to become an artifact."""
    assert deliver.route("click the save button in google sheets") == "screen"
    assert deliver.route("type the total into the google sheet") == "screen"
    assert deliver.route("scroll down the google doc") == "screen"
    # And the file the person actually asked for is still a file.
    assert deliver.route("make me a spreadsheet of the numbers") == "artifact"


def test_a_topic_nobody_listed_cannot_be_registered() -> None:
    with pytest.raises(ValueError, match="not a topic"):
        capabilities.register("frobnicate", "fake")


class FakeSession:
    """Enough of the engine session to ask it what it would do with a task."""

    config = SimpleNamespace(direct_tools=True)

    def __init__(self) -> None:
        self.said: list[str] = []

    async def _say_line(self, text: str) -> bool:
        self.said.append(text)
        return True

    def _undelivered(self, summary: str, *, what: str) -> Any:
        raise AssertionError(f"nothing should have been undelivered: {what}")

    def frontmost_app(self) -> str:
        return ""


def test_an_api_able_task_is_answered_without_a_single_command() -> None:
    """The whole point: the screen is not touched, and the person is told why."""
    from drishti.engine.session import SessionOurBrain

    capabilities.register("google_sheets", "fake-sheets")
    session = FakeSession()
    result = asyncio.run(SessionOurBrain.direct_api(session, "add a row to my google sheet"))
    assert result is not None
    assert result.status == "error"
    assert result.commands == 0
    assert "nothing was clicked" in result.summary
    assert "fake-sheets" in result.summary
    assert session.said == [result.summary]


def test_a_task_no_provider_serves_is_left_to_the_screen() -> None:
    from drishti.engine.session import SessionOurBrain

    session = FakeSession()
    assert asyncio.run(SessionOurBrain.direct_api(session, "add a row to my google sheet")) is None
    assert session.said == []
