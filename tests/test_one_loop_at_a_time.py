"""The per-test guard finds a thread that is inside an event loop.

`tests/conftest.py`'s `one_event_loop_at_a_time` joins such a thread and fails the test when
the join times out, so the next test cannot create a loop that overlaps one still closing.
Two proactors alive at once is what killed the Windows lane in `ProactorEventLoop._poll`.

The failure path itself cannot be a passing test - it fails on purpose - so this pins the
half that can be checked in a green run: the detection. The failure path was exercised by
hand: a thread sleeping 30 s inside `asyncio.run` makes the fixture wait its 10 s timeout and
end the test with "stubborn-loop (daemon=True)".
"""

from __future__ import annotations

import asyncio
import threading

from tests.conftest import _threads_in_an_event_loop


def test_a_thread_inside_an_event_loop_is_found() -> None:
    before = set(threading.enumerate())
    ready = threading.Event()

    def body() -> None:
        async def hold() -> None:
            ready.set()
            await asyncio.sleep(2.0)

        asyncio.run(hold())

    thread = threading.Thread(target=body, name="looping", daemon=True)
    thread.start()
    assert ready.wait(5.0), "the thread never reached its loop"
    try:
        assert thread in _threads_in_an_event_loop(before), "a thread inside asyncio must be found"
    finally:
        thread.join(timeout=5.0)
    assert not thread.is_alive(), "this test must leave no thread behind for the guard to join"


def test_a_thread_outside_an_event_loop_is_not_found() -> None:
    before = set(threading.enumerate())
    ready = threading.Event()
    done = threading.Event()

    def body() -> None:
        ready.set()
        done.wait(2.0)

    thread = threading.Thread(target=body, name="sleeping", daemon=True)
    thread.start()
    assert ready.wait(5.0)
    try:
        assert thread not in _threads_in_an_event_loop(before), "only asyncio threads are the guard's business"
    finally:
        done.set()
        thread.join(timeout=5.0)
