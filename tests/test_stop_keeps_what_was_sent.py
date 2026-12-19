"""A stop ends the work in flight, and never the instructions the person already sent.

The wire reader keeps ordinary messages on a bounded queue and answers the ones work
waits on - a stop, a confirmation, a frame - straight away. A stop used to drain that
queue and throw it away: two instructions sent while a task ran, then a stop, and the
second of them simply never existed. Nothing was reported, because nothing had been
read yet.

The guarantee this file holds: **every instruction a person sends either becomes a task
or comes back with a sentence saying it was not taken. Nothing is accepted and then
disappears.** On a stop, an instruction still waiting is admitted as a queued task - not
started, because the person stopped - and anything that is not an instruction goes back
on the queue for after the stop.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any

from drishti.server import Hub


class Wire:
    """A client connection that says these messages, then waits to be closed."""

    def __init__(self, messages: list[str], finished: asyncio.Event, *, before_stop: float = 0.0) -> None:
        self._messages = list(messages)
        self._finished = finished
        self._before_stop = before_stop
        self.closed = False

    def __aiter__(self) -> "Wire":
        return self

    async def __anext__(self) -> str:
        if self._messages:
            message = self._messages.pop(0)
            # A person who presses Stop a moment after typing: the instructions are on
            # the wire, and the brain has already taken the last of them when the stop
            # lands. Without the pause the reader outruns the worker and every
            # instruction is still in the queue when the stop is read, which is the
            # other race and not this one.
            if self._before_stop and message == stop():
                await asyncio.sleep(self._before_stop)
            return message
        await self._finished.wait()
        # A real connection stays open after a stop, so the worker gets to answer
        # whatever went back on the queue. Closing the moment the stop is seen would
        # cancel that work and make this fake stricter than the product.
        await asyncio.sleep(0.15)
        raise StopAsyncIteration

    async def close(self, *_args: Any) -> None:
        self.closed = True


class FakeSession:
    """What the reader asks of a session: take a message, or hold an instruction."""

    def __init__(self, *, busy_for: float = 0.0, cancel_text: str | None = None) -> None:
        self.started: list[str] = []
        self.admitted: list[str] = []
        self.held: list[str] = []
        self.stops = 0
        self.finished = asyncio.Event()
        self._busy_for = busy_for
        # An instruction whose answer a stop cancels, the way `Session.stop()` cancels
        # the answer that is in flight: the answer is still inside the instruction when
        # the stop lands, and the cancel is what ends it.
        self._cancel_text = cancel_text
        self._stop_seen = asyncio.Event()
        # A store that refuses to take a task: the reader must not lose the message
        # because the attempt failed.
        self.hold_raises = False

    async def receive(self, msg: str | bytes) -> None:
        event = json.loads(msg)
        kind = event["type"]
        if kind == "stop":
            self.stops += 1
            self._stop_seen.set()
            self.finished.set()
            return
        if kind == "input.text.append":
            text = str(event["data"]["text"])
            if text.strip().lower() == "stop":
                # A spoken stop takes the same path as the Stop key.
                self.stops += 1
                self._stop_seen.set()
                self.finished.set()
                return
            # Recorded before the wait: the message is taken the moment it is read, and
            # a stop may cancel the work that follows it without un-taking it.
            self.started.append(text)
            if text == self._cancel_text:
                await self._stop_seen.wait()
                raise asyncio.CancelledError
            if self._busy_for:
                await asyncio.sleep(self._busy_for)
            self.admitted.append(text)

    def took(self, text: str) -> bool:
        """Whether this session already holds a task for the instruction."""
        return text in self.admitted

    async def hold(self, text: str) -> None:
        if self.hold_raises:
            raise RuntimeError("the store would not take it")
        self.held.append(text)

    async def emit(self, *_args: Any, **_kwargs: Any) -> None:
        return None


def text(value: str) -> str:
    return json.dumps({"type": "input.text.append", "data": {"text": value}})


def stop() -> str:
    return json.dumps({"type": "stop", "data": {}})


def drive(messages: list[str], session: FakeSession, *, before_stop: float = 0.0) -> None:
    hub = Hub(SimpleNamespace())
    wire = Wire(messages, session.finished, before_stop=before_stop)
    asyncio.run(hub._exchange(session, wire, [0.0]))  # type: ignore[arg-type]


def test_the_sequence_the_suite_found_loses_no_instruction() -> None:
    """Three instructions then a stop, with no pause: all three are accounted for.

    This is the regression: on Linux and on Windows the same run ended with two tasks,
    `open Notepad` stopped and `type hello` queued, and `open Calculator` nowhere.
    """
    session = FakeSession(busy_for=0.05)
    drive([text("open Notepad"), text("type hello"), text("open Calculator"), stop()], session)
    assert session.stops == 1
    assert session.started == ["open Notepad"], session.started
    assert session.held == ["type hello", "open Calculator"], session.held


def test_a_spoken_stop_keeps_them_too() -> None:
    """The person saying "stop" is the same path as pressing Stop, so it keeps them too."""
    session = FakeSession(busy_for=0.05)
    drive([text("open Notepad"), text("type hello"), text("stop")], session)
    assert session.stops == 1
    assert session.held == ["type hello"], session.held


def test_a_burst_of_instructions_and_stops_accounts_for_every_one() -> None:
    """The invariant, over a burst: sent == started + held, with nothing in between.

    A race between reading an instruction and processing a stop is what the first test
    reproduces once. This one sends many of both, interleaved, and holds the count - a
    single-pass race proves nothing, which is why it is a burst rather than a pair.
    """
    sent: list[str] = []
    messages: list[str] = []
    for index in range(40):
        instruction = f"task {index}"
        sent.append(instruction)
        messages.append(text(instruction))
        if index % 8 == 7:
            messages.append(stop())
    session = FakeSession(busy_for=0.002)
    drive(messages, session)
    accounted = [*session.started, *session.held]
    assert sorted(accounted) == sorted(sent), (
        f"{len(sent)} sent, {len(session.started)} started and {len(session.held)} held: "
        f"missing {sorted(set(sent) - set(accounted))}"
    )
    assert session.stops == 5, session.stops


def test_an_instruction_the_worker_had_taken_is_still_accounted_for() -> None:
    """The instruction a stop's cancel lands inside is still the person's instruction.

    `Session.stop()` ends the work in flight by cancelling the answer that is running it.
    When that answer is an instruction the worker had just taken off the queue, the
    message is out of the queue and nothing has admitted it: no task and no sentence,
    which is the disappearance this file exists to prevent. The fix is the stop's own
    rule applied to one more message - it becomes a queued task - and the fake raises the
    same CancelledError at the same point `stop()` does.

    This is not the same race as the first test. There the stop is read before the
    instruction is, and the drain catches it. Here the instruction is already inside an
    answer when the cancel lands, which is what a loaded runner makes likelier: the
    worker takes the message and is still inside it when the stop arrives.
    """
    session = FakeSession(cancel_text="open Calculator")
    drive([text("open Notepad"), text("type hello"), text("open Calculator"), stop()], session, before_stop=0.1)
    accounted = [*session.admitted, *session.held]
    assert "open Calculator" in accounted, (
        f"sent, taken and then cancelled with nothing to show for it: started "
        f"{session.started}, admitted {session.admitted}, held {session.held}"
    )


def test_an_instruction_that_cannot_be_held_is_still_not_lost() -> None:
    """A refusal to queue is not a licence to drop: the message goes back and runs.

    The one path that could lose an instruction without a sentence is an exception
    while taking it. The reader puts the message back on the queue instead, so the
    worker answers it after the stop and the person's sentence becomes a task.
    """
    session = FakeSession(busy_for=0.02)
    session.hold_raises = True
    drive([text("open Notepad"), text("type hello"), stop()], session)
    accounted = [*session.started, *session.held]
    assert "type hello" in accounted, accounted
