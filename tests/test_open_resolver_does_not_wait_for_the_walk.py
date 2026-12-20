"""The gate's resolver answers from the index it has, and never waits for the walk.

`_resolve_open` runs inside the gate's decision on an `open` line. It used to end in
`await self.app_index_built()`, which on a cold machine is an 8.3 s filesystem walk - and the
frame the *next* line is checked against aged past its bound while a decision about an `open`
was being made. On the Windows runner that was `open "Notepad"` succeeding and the `type`
after it refused as stale.

An index that has not been built is the third answer, not a reason to wait: "I could not
finish looking" asks, exactly as "I cannot tell what this is" does. The walk is still started,
so the next `open` has it.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

from drishti.server.session import Session


def resolver_session(*, apps: Any, started: list[int], waited: list[int]) -> SimpleNamespace:
    """Only the attributes `_resolve_open` touches."""

    async def app_index_built() -> Any:
        waited.append(1)
        return apps

    def _start_app_index(quick: bool = False) -> Any:
        # The gate starts the quick list; the argument is part of the call it makes.
        started.append(1 if quick else 0)
        return None

    return SimpleNamespace(
        same_machine=True,
        _apps=apps,
        app_index_built=app_index_built,
        _start_app_index=_start_app_index,
    )


def test_an_unbuilt_index_asks_instead_of_waiting_for_the_walk() -> None:
    started: list[int] = []
    waited: list[int] = []
    fake = resolver_session(apps=None, started=started, waited=waited)
    resolved = asyncio.run(Session._resolve_open(fake, "Notepad"))
    assert resolved is None, "an index that is not built cannot answer, so the gate asks"
    assert waited == [], "the resolver waited for the walk inside the gate's decision"
    assert started == [1], "the walk was not started, so the next open waits too"
