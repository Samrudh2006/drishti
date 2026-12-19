"""Waiting for one task to end, with a deadline, for a caller that is not the brain.

A program driving this agent over MCP can ask what a task is doing and get an answer
now. Left to poll, it has to guess an interval: too short and it hammers the brain, too
long and it sleeps through the end of the task it was waiting for. This waits on the
brain's own answer instead.

A deadline that passes is not a failure. A caller waiting on a task needs to know where
the task got to, so the answer is the same status object it would have got from asking,
not an exception about its own patience.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, Awaitable, Callable

# The states that mean "not finished yet". Everything else - done, stopped, abandoned,
# or a state this build does not know - is an answer.
UNFINISHED = frozenset({"queued", "active", "running", "planned"})

# How often to look, and the longest a caller may be held: a task that ends between two
# looks is seen within a quarter second, and an hour-long wait becomes five minutes with
# the status at that moment rather than a dropped connection.
POLL_S = 0.25
MAX_WAIT_S = 300.0


async def await_task(
    call: Callable[..., Awaitable[Any]],
    task_id: int,
    timeout_s: float = 60.0,
    *,
    poll_s: float = POLL_S,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
) -> Any:
    """The task's status once it has finished, or at the deadline, whichever comes first."""
    deadline = clock() + max(0.0, min(float(timeout_s), MAX_WAIT_S))
    while True:
        value = await call("task_status", id=task_id)
        state = str(value.get("state") or "") if isinstance(value, dict) else ""
        if state not in UNFINISHED or clock() >= deadline:
            return value
        await sleep(poll_s)
