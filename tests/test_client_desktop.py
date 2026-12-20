"""The desktop has one thread, and the loop that serves the session never waits on it.

The defect these hold: a line was carried out on the event loop, so for as long as the
desktop took - a focus, `SendInput`, a poll until the window held the text - the loop
answered nothing, including the session's keepalive. The connection closed mid-line with
`1011 keepalive ping timeout` and a line that was half done was lost. Moving the call to
a pool thread kept the loop free and took the packaged client's desktop away with it,
because a COM apartment answers only on the thread that owns it.

So the property is two-sided, and both sides are asserted here: the loop keeps running
while a desktop call is in flight, and every call - the actor included - is made on one
thread that had its apartment initialised before anything was built on it.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from typing import Any, Iterator

import pytest

from drishti.client import desktop as desktop_module
from drishti.client.desktop import DesktopStopped, DesktopThread
from drishti.client.dispatch import Dispatcher
from drishti.harness import Harness

# How long a stand-in desktop call takes. Long enough that a loop held for its whole
# duration is unmistakable, short enough that the suite does not notice it.
CALL_S = 0.3
# What counts as "the loop kept running", as a share of the operation it ran beside.
#
# The property every one of these tests holds is that the loop was not held for the
# operation's duration, so the bound is a share of that duration rather than a constant
# beside it. A fixed 100 ms said nothing about the work being measured, and on a loaded
# runner a loop that was demonstrably free measured 194 ms beside a 300 ms call and
# failed an assertion whose intent it satisfied (run 50695315496, macos job 156431743272,
# head d364d7cb) - while the same head's other macos run passed the same test.
#
# Three quarters sits below the paired test's own line for a held loop - that one needs
# the gap to be over four fifths of the call - so a loop that really was blocked still
# fails, with room between the two bounds. Every assertion below has been checked that
# way: with the operation moved onto the loop, each one fails.
FREE_SHARE = 0.75


def longest_gap(call: Any) -> tuple[Any, float]:
    """Run one desktop call while a ticker measures the longest the loop went unserved."""
    gaps: list[float] = []

    async def measure() -> Any:
        state = {"stop": False}
        last = time.monotonic()

        async def tick() -> None:
            nonlocal last
            while not state["stop"]:
                await asyncio.sleep(0.005)
                now = time.monotonic()
                gaps.append(now - last)
                last = now

        watcher = asyncio.create_task(tick())
        await asyncio.sleep(0.02)  # a baseline before the call starts
        try:
            return await call()
        finally:
            state["stop"] = True
            await watcher

    answer = asyncio.run(measure())
    return answer, max(gaps)


def test_the_measurement_notices_a_call_left_on_the_loop() -> None:
    """The contrast that makes the next test mean something: inline, the loop is held."""

    async def inline() -> None:
        time.sleep(CALL_S)

    _answer, gap = longest_gap(inline)
    assert gap > CALL_S * 0.8, "a call on the loop did not hold it, so nothing below is measured"


@pytest.fixture(scope="module")
def desktop_worker() -> Iterator[DesktopThread]:
    """The transport tests need a real worker, but not a new apartment per call."""
    worker = DesktopThread(name="test-desktop")
    worker.start()
    try:
        yield worker
    finally:
        worker.stop()


def test_a_desktop_call_does_not_hold_the_loop(desktop_worker: DesktopThread) -> None:
    thread = desktop_worker

    async def off_the_loop() -> None:
        await thread.acall(time.sleep, CALL_S)

    _answer, gap = longest_gap(off_the_loop)
    assert gap < CALL_S * FREE_SHARE, (
        f"the loop went {gap:.2f}s without running while a {CALL_S}s call was in flight"
    )


def test_every_desktop_call_lands_on_one_thread(desktop_worker: DesktopThread) -> None:
    thread = desktop_worker
    idents = {thread.call(threading.get_ident) for _ in range(5)}
    assert len(idents) == 1, f"the calls were spread over {len(idents)} threads"
    assert thread.ident in idents
    assert threading.get_ident() not in idents, "a call was made on the caller's thread"


def test_the_actor_is_built_on_the_desktop_thread(desktop_worker: DesktopThread) -> None:
    """Built where it is used: an apartment answers only on the thread that owns it."""

    class Actor:
        def __init__(self) -> None:
            self.made_on = threading.get_ident()

    thread = desktop_worker
    actor = thread.build(Actor)
    assert actor.made_on == thread.ident
    assert actor.made_on != threading.get_ident(), "the actor was built on the caller's thread"


def test_the_apartment_is_initialised_before_the_actor_is_built() -> None:
    seen: list[tuple[str, int]] = []
    thread = DesktopThread(
        name="test-desktop",
        com=lambda: (seen.append(("com", threading.get_ident())), 0)[1],
        uncom=lambda: seen.append(("uncom", threading.get_ident())),
    )

    class Actor:
        def __init__(self) -> None:
            seen.append(("build", threading.get_ident()))

    thread.build(Actor)
    thread.stop()
    kinds = [kind for kind, _ident in seen]
    assert kinds == ["com", "build", "uncom"], f"the order was {kinds}"
    assert {ident for _kind, ident in seen} == {thread.ident}, "part of it happened off the desktop thread"


def test_an_apartment_that_was_refused_is_reported_not_raised() -> None:
    thread = DesktopThread(name="test-desktop", com=lambda: -1)
    assert thread.call(lambda: thread.com) == -1
    assert thread.running, "a refused apartment killed the thread, so nothing can be reported"


def test_a_refusal_comes_back_to_the_caller_as_itself(desktop_worker: DesktopThread) -> None:
    thread = desktop_worker

    def refuse() -> None:
        raise RuntimeError("Windows took 3 of 5 key events")

    with pytest.raises(RuntimeError, match="3 of 5"):
        thread.call(refuse)

    async def await_it() -> None:
        with pytest.raises(RuntimeError, match="3 of 5"):
            await thread.acall(refuse)

    asyncio.run(await_it())


def test_calls_are_carried_out_in_the_order_they_were_made(desktop_worker: DesktopThread) -> None:
    thread = desktop_worker
    done: list[int] = []

    def work(number: int) -> None:
        time.sleep(0.005)
        done.append(number)

    futures = [thread.submit(work, number) for number in range(6)]
    for future in futures:
        future.result(5)
    assert done == list(range(6)), f"the desktop saw them out of order: {done}"


def test_a_call_from_the_desktop_thread_runs_where_it_stands(desktop_worker: DesktopThread) -> None:
    """A callback that reaches back in must not wait for the thread it is already on."""
    thread = desktop_worker
    answers: list[str] = []

    def outer() -> None:
        answers.append(thread.call(lambda: "inner"))

    thread.call(outer, timeout=5)
    assert answers == ["inner"]


def test_a_stopped_thread_refuses_instead_of_hanging() -> None:
    thread = DesktopThread(name="test-desktop")
    thread.call(lambda: None)
    thread.stop()
    with pytest.raises(DesktopStopped):
        thread.call(lambda: None, timeout=1)


def test_the_process_has_one_desktop_thread() -> None:
    desktop_module.reset()
    try:
        first = desktop_module.desktop()
        assert desktop_module.desktop() is first
        assert not first.running, "the desktop thread started before anything asked it to"
        first.call(lambda: None)
        assert first.running
    finally:
        desktop_module.reset()


class Owner:
    """A thread that claims the desktop and serves it, the way the main thread does."""

    def __init__(self, desktop_thread: DesktopThread) -> None:
        self.desktop = desktop_thread
        self.ready = threading.Event()
        self.thread = threading.Thread(target=self._run, name="test-owner", daemon=True)

    def _run(self) -> None:
        self.desktop.served_here()
        self.ready.set()
        self.desktop.serve_here()

    def __enter__(self) -> "Owner":
        self.thread.start()
        assert self.ready.wait(5), "the owning thread never claimed the desktop"
        return self

    def __exit__(self, *_exc: object) -> None:
        self.desktop.stop()
        self.thread.join(5)


def test_a_call_lands_on_the_thread_that_claimed_the_desktop() -> None:
    """The product's arrangement: the main thread owns the desktop, the loop asks it."""
    desk = DesktopThread()
    with Owner(desk):
        ident = desk.call(threading.get_ident)
        assert ident == desk.ident
        assert ident != threading.get_ident(), "the call ran on the caller's thread"


def test_the_loop_stays_free_while_the_owning_thread_works() -> None:
    desk = DesktopThread()
    with Owner(desk):

        async def off_the_loop() -> None:
            await desk.acall(time.sleep, CALL_S)

        _answer, gap = longest_gap(off_the_loop)
    assert gap < CALL_S * FREE_SHARE, (
        f"the loop went {gap:.2f}s without running while a {CALL_S}s call was in flight"
    )


def test_the_actor_is_built_on_the_owning_thread() -> None:
    class Actor:
        def __init__(self) -> None:
            self.made_on = threading.get_ident()

    desk = DesktopThread()
    with Owner(desk):
        actor = desk.build(Actor)
        assert actor.made_on == desk.ident
        assert actor.made_on != threading.get_ident()


def test_a_line_is_carried_out_off_the_loop_on_the_desktop_thread() -> None:
    """The dispatcher's own path: one line, and the loop keeps running through it."""

    class SlowActor:
        def __init__(self) -> None:
            self.on: int | None = None
            self.ran: list[dict[str, Any]] = []

        def run(self, cmd: dict[str, Any]) -> dict[str, Any]:
            self.on = threading.get_ident()
            time.sleep(CALL_S)
            self.ran.append(cmd)
            return {"via": "slow-actor", "did": f"ran {cmd['line']}"}

    actor = SlowActor()
    dispatcher = Dispatcher(actor=actor, mode="drive", beat_ms=0)

    async def carry() -> Any:
        return await dispatcher.run({"cmd_id": "1", "line": 'type "hello"', "mode": "drive"})

    outcome, gap = longest_gap(carry)
    assert outcome.ok and outcome.via == "slow-actor"
    assert actor.ran, "the line never reached the desktop"
    assert gap < CALL_S * FREE_SHARE, (
        f"the loop went {gap:.2f}s without running while a line was carried out"
    )
    assert actor.on is not None and actor.on != threading.get_ident()


def test_the_stand_in_client_answers_off_the_loop_too() -> None:
    """The harness is the client the Windows lanes drive; it had the same call on the loop."""

    class SlowActor:
        def run(self, cmd: dict[str, Any]) -> dict[str, Any]:
            time.sleep(CALL_S)
            return {"via": "slow-actor", "did": f"ran {cmd['line']}"}

    harness = Harness("ws://127.0.0.1:1", mode="drive", actor=SlowActor())
    sent: list[dict[str, Any]] = []

    class Socket:
        async def send(self, message: str) -> None:
            sent.append(dict(json.loads(message)))

    harness._ws = Socket()

    async def answer() -> None:
        await harness._answer({"cmd_id": "1", "line": 'type "hello"', "mode": "drive"})

    _answer, gap = longest_gap(answer)
    assert harness.result.steps and harness.result.steps[0]["ok"]
    assert sent and sent[-1]["type"] == "computer.command.results"
    assert gap < CALL_S * FREE_SHARE, (
        f"the loop went {gap:.2f}s without running while the harness answered"
    )


def test_a_refused_line_is_written_to_the_log_with_its_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    """A windowed build has no console, so a non-zero exit has to say why in its log."""
    from drishti.client import __main__ as entry
    from drishti.client.app import ClientReport

    lines: list[str] = []
    monkeypatch.setattr("drishti.client.applog.write", lines.append)
    report = ClientReport(url="ws://127.0.0.1:1")
    report.closed = "time (a command was still in flight)"
    report.commands.append({"line": 'open "Notepad"', "ok": False, "error": "bad_command: no window"})
    entry._log_exit(report)
    joined = "\n".join(lines)
    assert "exit 1" in joined
    assert "a command was still in flight" in joined
    assert 'open "Notepad"' in joined
    assert "no window" in joined


def test_a_clean_run_says_only_how_it_ended(monkeypatch: pytest.MonkeyPatch) -> None:
    from drishti.client import __main__ as entry
    from drishti.client.app import ClientReport

    lines: list[str] = []
    monkeypatch.setattr("drishti.client.applog.write", lines.append)
    report = ClientReport(url="ws://127.0.0.1:1")
    report.closed = "done"
    entry._log_exit(report)
    assert lines == ["exit 0: done"]


def test_a_line_that_is_still_running_is_named_in_the_log(monkeypatch: pytest.MonkeyPatch) -> None:
    """The instrument that names the verb when the call never comes back at all."""
    from drishti.client import dispatch as dispatch_module

    lines: list[str] = []
    monkeypatch.setattr("drishti.client.applog.write", lines.append)
    monkeypatch.setattr(dispatch_module, "SLOW_LINE_S", 0.01)

    class Stuck:
        def run(self, cmd: dict[str, Any]) -> dict[str, Any]:
            time.sleep(0.1)
            return {"via": "stuck", "did": "opened"}

    dispatcher = Dispatcher(actor=Stuck(), mode="drive", beat_ms=0)
    outcome = asyncio.run(dispatcher.run({"cmd_id": "1", "line": 'open "Notepad"', "mode": "drive"}))
    assert outcome.ok
    assert lines and "still running after" in lines[0] and 'open "Notepad"' in lines[0]
