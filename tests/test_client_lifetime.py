"""How long the client stays open, and why the first-run page does not get to decide.

The defect these hold shut: a fresh install ran with `args.seconds = 1800` because the
session existed to keep the first-run page alive, so the client - and the floating icon
that is the app's face - disappeared half an hour after install, while the same install
on its next launch disappeared after thirty seconds. The lifetime belongs to the client.

What is tested here, and each of these fails on the code before the change:

* the installed program, launched with no deadline, has none;
* a run from a checkout still ends on its own, because a check that never ends is a
  hung job;
* a deadline somebody gave is kept, installed or not;
* a client with no deadline arms no watchdog and does not close itself with "time";
* a client that has a deadline still does, so the second test would catch a change that
  simply removed the clock.
"""

from __future__ import annotations

import asyncio

from drishti.client import __main__ as entry
from drishti.client.app import Client


def test_the_installed_program_stays_open_until_the_person_closes_it() -> None:
    assert entry.lifetime(entry.parse([]), installed=True) is None


def test_a_run_from_a_checkout_still_ends_on_its_own() -> None:
    assert entry.lifetime(entry.parse([]), installed=False) == entry.DEFAULT_SECONDS


def test_a_deadline_somebody_gave_is_kept() -> None:
    given = entry.parse(["--seconds", "5"])
    assert entry.lifetime(given, installed=True) == 5.0
    assert entry.lifetime(given, installed=False) == 5.0


def test_the_first_run_does_not_set_the_lifetime() -> None:
    """The page used to stretch the run to 1800 s. No page may set the clock at all."""
    assert not hasattr(entry, "SETUP_SECONDS")
    assert entry.parse([]).seconds is None


class Never:
    """A socket that has nothing to say, which is what an idle session looks like."""

    async def __call__(self) -> None:
        await asyncio.sleep(30.0)


def _client(seconds: float | None) -> Client:
    client = Client("ws://127.0.0.1:1/v1/session", seconds=seconds)
    client._next = Never()  # type: ignore[method-assign]
    return client


def test_a_client_with_no_deadline_arms_no_watchdog() -> None:
    """The watchdog exits the process. One armed for a deadline nobody set would end a
    session the person was still using."""
    assert _client(None).arm_deadline() is None
    assert _client(None)._deadline_timer is None


def test_a_client_with_no_deadline_does_not_close_itself() -> None:
    async def pump_for(seconds: float | None, watch: float) -> str:
        client = _client(seconds)
        try:
            await asyncio.wait_for(client._pump(), watch)
        except asyncio.TimeoutError:
            return "still running"
        return client.report.closed

    # Half a second is twenty-five times the deadline below, so a client that still
    # closes with "time" on the old rule would be caught, not raced.
    assert asyncio.run(pump_for(0.02, 0.5)) == "time"
    assert asyncio.run(pump_for(None, 0.5)) == "still running"
