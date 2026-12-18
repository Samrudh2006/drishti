"""A desktop line that never returns is named, not waited on.

Run 50355215878 on `fix/loop-off-main-thread` failed all three long `windows-engine`
lanes with `sent 1011 (internal error) keepalive ping timeout; no close frame
received`, which reads as the brain having gone silent. It had not: the brain's own
log carries no `loop:` gap at all, so its event loop never stalled. What stopped was
the client - the harness - which was waiting on a desktop call that had not come
back, and the socket's keepalive closed the connection twenty seconds later and
blamed the server.

The harness had no bound on that call, so the failure could only ever appear as a
keepalive timeout with no verb in it. This is the instrument that names the verb. It
is deliberately not a fix and deliberately not a pass: the sentence it raises fails
the lane, because a lane that read a hang as an ordinary refusal would go green on
the one failure that tells us nothing.
"""

from __future__ import annotations

import asyncio
import threading

import pytest

from drishti.client import desktop
from drishti.harness import Harness


class Stuck:
    """An actor whose line never comes back, the way a blocked UIA call does not."""

    def __init__(self) -> None:
        self.started = threading.Event()
        # The line does not come back until the test lets go of it. A plain sleep would be
        # the same line from the harness's side, and a thread the test cannot release: the
        # desktop thread stayed in it for thirty seconds after the test had finished, which
        # is one of the threads the suite was carrying into the next test.
        self.released = threading.Event()

    def run(self, cmd: dict[str, object]) -> dict[str, object]:
        self.started.set()
        self.released.wait(30.0)
        return {"via": "harness-actor", "did": "never"}


def test_a_desktop_line_that_never_returns_is_named_rather_than_waited_on() -> None:
    desktop.reset()
    actor = Stuck()
    harness = Harness(
        "ws://127.0.0.1:9/v1/session",
        mode="background",
        actor=actor,
        line_budget=0.2,
    )
    try:
        with pytest.raises(RuntimeError) as caught:
            asyncio.run(harness._answer({"line": 'open "Notepad"', "cmd_id": "1"}))
        sentence = str(caught.value)
        assert actor.started.wait(timeout=5.0), "the desktop call was never made"
        assert "the desktop call for 'open' did not return after" in sentence
        assert "the client side of the line" in sentence
    finally:
        # The call is still holding the desktop thread when the harness gives up on it.
        # Release it first, so `reset()` can join a thread that has actually returned
        # instead of leaving one running past the end of the test.
        actor.released.set()
        desktop.reset()


def test_without_a_budget_the_harness_waits_as_it_always_did() -> None:
    """The bound is opt-in, so every caller that predates it behaves the same."""
    desktop.reset()
    harness = Harness("ws://127.0.0.1:9/v1/session", mode="background")
    assert harness.line_budget is None
    desktop.reset()
