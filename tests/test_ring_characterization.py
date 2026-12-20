"""The frame ring's waiting and counting, pinned before it is rewritten.

`tests/test_engine_capture.py` pins the ring's shape: newest last, capped, numbered,
changes counted, the first changed frame after a time, a waiter woken by a push, and
what a client's own clock does to `shows_after`. What it does not touch is the other
half of the waiting: a reader that has to be woken without a new frame arriving
(`notify`), a predicate that can become true without a push (the `poll` path), and the
waiter set itself, which is the thing that leaks if a rewrite gets the locking wrong.

Concurrency is where a rewrite of this module would go quietly wrong, so these are
written against the module as it stands and run on a real event loop.
"""

from __future__ import annotations

import asyncio

from drishti.capture.ring import FrameRing, shows_after
from drishti.engine.types import Frame


def frame(t: float = 1.0, *, changed: bool = False, meta: dict | None = None) -> Frame:
    return Frame(jpeg=b"\xff\xd8\xff\xd9", width=800, height=600, t=t, changed=changed, meta=dict(meta or {}))


def test_a_push_numbers_the_frame_it_was_given() -> None:
    ring = FrameRing()
    pushed = frame()
    returned = ring.push(pushed)
    assert returned is pushed
    assert (pushed.seq, ring.seq) == (1, 1)


def test_the_ring_keeps_no_more_than_its_size_and_gives_the_newest_last() -> None:
    ring = FrameRing(size=2)
    for i in range(4):
        ring.push(frame(t=float(i)))
    assert [f.t for f in ring.latest(2)] == [2.0, 3.0]
    assert [f.t for f in ring.latest(99)] == [2.0, 3.0], "asking for more than it holds is not an error"
    assert ring.latest(0) == []
    assert ring.latest(-1) == []


def test_the_list_it_hands_back_is_a_copy() -> None:
    ring = FrameRing()
    ring.push(frame(t=1.0))
    got = ring.latest(1)
    got.clear()
    assert ring.newest() is not None, "emptying the answer does not empty the ring"


def test_a_waiter_is_woken_without_a_new_frame() -> None:
    """The pixels arrive with one push and the metadata with another; `notify` is how
    a reader is told the frame it is holding now matches."""

    async def go() -> Frame | None:
        ring = FrameRing()
        held = frame(t=1.0, changed=True)
        ring.push(held)

        async def later() -> None:
            await asyncio.sleep(0.02)
            held.meta["ready"] = True
            ring.notify()

        task = asyncio.ensure_future(later())
        got = await ring.wait_for(lambda f: bool(f.meta.get("ready")), timeout=1.0)
        await task
        return got

    assert asyncio.run(go()) is not None


def test_a_predicate_that_becomes_true_without_a_push_is_polled() -> None:
    async def go() -> Frame | None:
        ring = FrameRing()
        held = frame(t=1.0)
        ring.push(held)

        async def later() -> None:
            await asyncio.sleep(0.02)
            held.meta["ready"] = True

        task = asyncio.ensure_future(later())
        got = await ring.wait_for(lambda f: bool(f.meta.get("ready")), timeout=1.0, poll=0.005)
        await task
        return got

    assert asyncio.run(go()) is not None


def test_a_polled_wait_still_times_out() -> None:
    async def go() -> Frame | None:
        ring = FrameRing()
        ring.push(frame(t=1.0))
        return await ring.wait_for(lambda f: False, timeout=0.05, poll=0.01)

    assert asyncio.run(go()) is None


def test_a_waiter_that_found_its_frame_leaves_nothing_registered() -> None:
    async def go() -> int:
        ring = FrameRing()
        asyncio.get_running_loop().call_later(0.01, ring.push, frame(t=2.0))
        await ring.wait_first(1.0)
        return len(ring._waiters)

    assert asyncio.run(go()) == 0, "a waiter that returns must not stay in the set"


def test_a_wait_that_times_out_leaves_nothing_registered() -> None:
    async def go() -> int:
        ring = FrameRing()
        await ring.wait_first(0.02)
        return len(ring._waiters)

    assert asyncio.run(go()) == 0


def test_a_burst_of_pushes_wakes_the_waiter_once_and_leaves_the_set_empty() -> None:
    async def go() -> tuple[int, int]:
        ring = FrameRing()
        loop = asyncio.get_running_loop()
        for i in range(5):
            loop.call_later(0.01 + i * 0.001, ring.push, frame(t=float(i), changed=True))
        got = await ring.wait_change_after(0.5, timeout=1.0)
        await asyncio.sleep(0.02)
        return (0 if got is None else 1), len(ring._waiters)

    found, registered = asyncio.run(go())
    assert (found, registered) == (1, 0)


def test_wait_change_after_ignores_an_unchanged_frame() -> None:
    async def go() -> Frame | None:
        ring = FrameRing()
        loop = asyncio.get_running_loop()
        loop.call_later(0.01, ring.push, frame(t=9.0, changed=False))
        loop.call_later(0.02, ring.push, frame(t=10.0, changed=True))
        return await ring.wait_change_after(5.0, timeout=1.0)

    got = asyncio.run(go())
    assert got is not None and got.t == 10.0


def test_a_captured_stamp_of_the_wrong_type_falls_back_to_session_time() -> None:
    late = frame(t=11.0, changed=True, meta={"captured": "7.0"})
    assert shows_after(late, t=10.0, client_t=6.0) is True, "a string is not a clock reading"


# -- the run of frames the client's own gate says are the same picture -------


def test_a_frame_inside_the_run_of_matching_frames_was_held_still() -> None:
    ring = FrameRing(size=8)
    ring.unchanged_run(True, 100.0)
    ring.unchanged_run(True, 101.0)
    ring.unchanged_run(True, 140.0)
    assert ring.held_still_at(100.0) == 140.0, "a frame from the start of the run was not covered"
    assert ring.held_still_at(139.0) == 140.0


def test_a_frame_taken_before_the_run_began_was_not_held_still() -> None:
    ring = FrameRing(size=8)
    ring.unchanged_run(True, 101.0)
    ring.unchanged_run(True, 140.0)
    assert ring.held_still_at(100.0) is None, "a screen that changed after the frame was called still"


def test_a_changed_frame_breaks_the_run() -> None:
    ring = FrameRing(size=8)
    ring.unchanged_run(True, 100.0)
    ring.unchanged_run(True, 101.0)
    ring.unchanged_run(False, 102.0)
    ring.unchanged_run(True, 103.0)
    assert ring.held_still_at(100.0) is None
    assert ring.held_still_at(102.5) is None, "the frame before the break is still covered"
    assert ring.held_still_at(103.0) == 103.0


def test_no_answer_is_not_an_answer() -> None:
    ring = FrameRing(size=8)
    ring.unchanged_run(True, 100.0)
    ring.unchanged_run(False, 101.0)  # what a frame with no answer does
    assert ring.held_still_at(100.0) is None


def test_a_run_that_begins_covers_the_frame_that_matched_it() -> None:
    """The first frame of a session is inside the run its successor opened.

    Measured on the real lane: the run started at the arriving frame, so the frame the
    model was shown for the first task - the frame before it - was outside the run and
    the line was refused for its age on a screen that had not moved at all.
    """
    ring = FrameRing(size=8)
    ring.unchanged_run(True, 101.0, from_t=100.0)
    assert ring.held_still_at(100.0) == 101.0, "the frame the run was opened by was not covered"
