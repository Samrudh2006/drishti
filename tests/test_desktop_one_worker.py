"""One desktop worker for the process, started once, not one per reset.

Every stack we have of the Windows `0x80000003` abort is a garbage collection inside a thread
that is entering or leaving: `arm_deadline` on `2df1eb88`, `desktop.py:189` on `0ac42228`,
`initialise_com` on `d0501e1`, and the loop thread closing on `cc7febb5`. Four call sites,
one shape. `reset()` used to stop the thread and clear the object, so a suite that resets
between tests started and tore down one desktop thread per test - a bootstrap and a teardown
each time, which is exactly the window the crash lives in.

What is asserted here is the property, not the rate: a reset keeps the worker that is still
running, and a reset after a stop still gives a fresh one. The rate is judged over runs.
"""

from __future__ import annotations

import pytest

from drishti.client import desktop


@pytest.fixture(autouse=True)
def _clean() -> None:
    desktop.reset()
    yield
    desktop.reset()


def test_a_reset_keeps_the_worker_that_is_still_running() -> None:
    first = desktop.desktop()
    first.start()
    desktop.reset()
    assert desktop.desktop() is first, "a reset threw away a running desktop and started another"


def test_a_reset_after_a_stop_gives_a_fresh_worker() -> None:
    first = desktop.desktop()
    first.start()
    first.stop()
    desktop.reset()
    assert desktop.desktop() is not first, "a stopped desktop was handed back out"


def test_the_first_call_still_makes_a_worker() -> None:
    assert desktop.desktop() is not None
