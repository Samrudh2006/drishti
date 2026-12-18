"""The read loop says what it was doing when a session went quiet.

Run 50357706883 closed a Windows lane with `sent 1011 keepalive ping timeout` while the
client's own numbers said it had been reading for fifty seconds, had received no event for
forty-eight of them, and had never completed a ping round trip. The brain's loop-watch
wrote nothing, so the event loop was turning - which is a different question from whether
this connection was being read.

`Hub.websocket` reads with `async for msg in ws: await s.receive(msg)`, so while it answers
one message it stops consuming, the receive path backs up, the transport stops pulling from
the socket, arriving pings are never seen and no pong goes out. These two helpers are what
the watchdog uses to say that in words: where the session was waiting, and what is waiting
to be read.
"""

from __future__ import annotations

import asyncio

from drishti.server import _awaiting, _backlog


def test_awaiting_names_the_call_and_its_file() -> None:
    async def outer() -> None:
        await asyncio.sleep(5)

    async def run() -> str:
        task = asyncio.ensure_future(outer())
        await asyncio.sleep(0.05)
        try:
            return _awaiting(task)
        finally:
            task.cancel()
            with __import__("contextlib").suppress(BaseException):
                await task

    sentence = asyncio.run(run())
    assert "sleep" in sentence, sentence
    assert "(" in sentence and ":" in sentence, f"no file and line in {sentence!r}"


def test_backlog_answers_even_when_the_library_keeps_no_queue() -> None:
    class Bare:
        """A connection with nothing countable on it."""

    assert isinstance(_backlog(Bare()), str)
    assert _backlog(Bare()) != ""


def test_backlog_counts_a_queue_when_one_is_there() -> None:
    class WithQueue:
        recv_messages: list[object] = [1, 2, 3]

    assert "3 message(s)" in _backlog(WithQueue())
