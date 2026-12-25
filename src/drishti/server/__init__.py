"""WebSocket sessions and an owner-only local control channel.

POSIX uses a unix socket in ~/.drishti (0700). Windows has no asyncio unix
server, so there the control channel is a loopback TCP port; its port and a
random per-run token go to ~/.drishti/control-<port>.json, protected by the
user profile's ACLs, and every request must carry that token.

The guarantee the wire keeps, and the tests in `tests/test_stop_keeps_what_was_sent.py`
hold: **every instruction a person sends either becomes a task or comes back with a
sentence saying it was not taken. Nothing is accepted and then disappears.** The one
place that used to break it is a stop: it drains the queue of ordinary messages that
have not been read yet, and it used to throw them away. It now admits each one as a
queued task - queued, not started, because the person just stopped.
"""

import asyncio
import hmac
import json
import logging
import os
import secrets
import struct
import sys
import tempfile
import time
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import Any

from websockets.asyncio.server import serve as listen
from websockets.exceptions import ConnectionClosed, InvalidMessage, InvalidUpgrade

from drishti.server.dispatch import ConsentNeeded, DryRunOnly, MissingKey
from drishti.audio.utterance import is_stop
from drishti.server.session import Session


def socket_path(port: Any) -> Any:
    directory = Path.home() / ".drishti"
    # The same rule every store under this folder uses, in one place: tighten when the
    # folder is ours and only readable by others, refuse when it is not ours or writable
    # by others. The socket used to be the only caller that checked at all, which is how
    # a notes store could sit in a folder the socket would have refused.
    #
    # Windows is not exempt. This folder holds the port and the token a client drives the
    # brain with, and the plain mkdir that used to be here left it with whatever DACL the
    # profile directory handed down - never checked, never tightened.
    from drishti.private_dir import ensure_private

    ensure_private(directory)
    if sys.platform == "win32":
        return directory / f"control-{port}.json"
    return directory / f"control-{port}.sock"


def _wire_priority(msg: str | bytes) -> tuple[bool, bool]:
    """(needed while work waits, stops that work); not a second event validator."""
    if isinstance(msg, bytes):
        return True, False  # screen frames and push-to-talk PCM
    try:
        event = json.loads(msg)
        kind, data = event["type"], event["data"]
    except (ValueError, KeyError, TypeError, RecursionError):
        return False, False
    if not isinstance(data, dict):
        return False, False
    stopping = kind in ("stop", "computer.input.nack") or (
        kind == "input.text.append"
        and data.get("replay", False) is False
        and data.get("routine_only", False) is False
        and isinstance(text := data.get("text"), str)
        and is_stop(text)
    )
    return stopping or kind in (
        "consent.reply",
        "confirm.reply",
        "plan.reply",
        "computer.command.results",
        "ax.result",
        "input.audio.end",
        "media.frame.meta",
        "client.state",
    ), stopping


def _instruction(msg: str | bytes) -> str | None:
    """The instruction a message carries, or None when it is not a plain one.

    A text append that is not a replay and not a routine's own line, which is the shape
    both doors into admission take: the stop's drain and the answer a stop cancelled ask
    this same question, because a boundary with two doors is not a boundary.
    """
    if isinstance(msg, bytes):
        return None
    try:
        event = json.loads(msg)
        if event.get("type") != "input.text.append":
            return None
        data = event["data"]
        text = data.get("text")
        if not isinstance(text, str) or data.get("replay") or data.get("routine_only"):
            return None
    except Exception:  # a message that is not an instruction is not one to keep
        return None
    return text


class Hub:
    def __init__(self, cfg: Any, *, scripted_no_confirm: bool = False, on_paint: Any = None) -> None:
        self.cfg = cfg
        self.scripted_no_confirm = scripted_no_confirm
        self.on_paint = on_paint
        self.sessions: set[Any] = set()

    async def websocket(self, ws: Any) -> Any:
        if ws.request.path != "/v1/session":
            await ws.close(1008, "expected /v1/session")
            return
        s = Session(self.cfg, ws, scripted_no_confirm=self.scripted_no_confirm)
        s.on_paint = self.on_paint
        s.revoke_hook = self.revoke_all
        quiet: asyncio.Task[Any] | None = None
        try:
            raw = await asyncio.wait_for(ws.recv(), 10)
            if not isinstance(raw, str):
                raise ValueError
            first = json.loads(raw)
            if not isinstance(first["data"], dict) or first["type"] != "session.create":
                raise ValueError
            await s.create(first["data"])
            self.sessions.add(s)
            heard = [time.monotonic()]
            quiet = asyncio.create_task(_report_a_quiet_connection(heard, CONNECTION_QUIET_S, ws))
            await self._exchange(s, ws, heard)
        except (ValueError, TypeError, KeyError, IndexError, RecursionError, TimeoutError):
            await ws.close(1008, "invalid session.create or missing consent")
        except ConnectionClosed:
            pass
        finally:
            if quiet is not None:
                quiet.cancel()
            self.sessions.discard(s)
            await s.close()

    async def _exchange(self, s: Session, ws: Any, heard: list[float]) -> None:
        # Work starts one at a time, but the socket is also how that work gets its
        # answers (consent, confirmation, frames, and Stop). Those must never queue
        # behind the work they answer. Bound the ordinary backlog and fail closed.
        waiting: asyncio.Queue[str | bytes] = asyncio.Queue(maxsize=16)

        async def work() -> None:
            while True:
                msg = await waiting.get()
                answer = s.wire_answer = asyncio.create_task(self._answer(s, msg))
                started = time.monotonic()
                slow = asyncio.create_task(
                    _report_a_slow_answer(answer, ANSWER_QUIET_S, lambda t=started: time.monotonic() - t, ws)
                )
                try:
                    await answer
                except asyncio.CancelledError:
                    owner = asyncio.current_task()
                    if owner is None or owner.cancelling():
                        raise
                    # Stop cancelled this answer, not the worker or connection. What
                    # that answer was carrying is still the person's: an instruction
                    # it had taken out of the queue and not yet admitted would
                    # otherwise vanish with no task and no sentence, which is the one
                    # outcome the wire promises never happens.
                    await self._keep(s, msg, waiting)
                finally:
                    slow.cancel()
                    s.wire_answer = None

        async def read() -> None:
            async for msg in ws:
                heard[0] = time.monotonic()
                priority, stopping = _wire_priority(msg)
                if stopping:
                    # A stop ends the work in flight. It must not end the instructions
                    # the person already sent: one that the transport accepted either
                    # becomes a task or comes back with a sentence. Each one waiting is
                    # admitted here as a queued task - not started, because the person
                    # stopped - and anything that is not an instruction, or that could
                    # not be admitted, goes back on the queue to be handled after the
                    # stop. Nothing leaves this loop unaccounted for, whatever it raises.
                    held: list[str | bytes] = []
                    while not waiting.empty():
                        held.append(waiting.get_nowait())
                    for pending in held:
                        try:
                            taken = await self._admit(s, pending)
                        except Exception:  # a message that cannot be taken is not one to lose
                            taken = False
                        if not taken:
                            waiting.put_nowait(pending)
                if priority:
                    await self._answer(s, msg)
                else:
                    try:
                        waiting.put_nowait(msg)
                    except asyncio.QueueFull:
                        await ws.close(1013, "too many requests are waiting; reconnect and try again")
                        return
                    # Give the worker a chance to start before a burst of ordinary
                    # messages is mistaken for a stalled answer.
                    await asyncio.sleep(0)

        reader = asyncio.create_task(read())
        worker = asyncio.create_task(work())
        try:
            done, _ = await asyncio.wait((reader, worker), return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            reader.cancel()
            worker.cancel()
            await asyncio.gather(reader, worker, return_exceptions=True)

    async def _admit(self, s: Session, msg: str | bytes) -> bool:
        """Take an instruction the person sent as a queued task, without starting it.

        True when it was taken. A message that is not a plain instruction - a replay, a
        routine, a setting, a frame - is not this path's to take, and the caller puts it
        back on the queue to be handled after the stop.
        """
        text = _instruction(msg)
        if text is None:
            return False
        try:
            await s.hold(text)
            return True
        except Exception:  # a message that cannot be taken is not a message to lose
            return False

    async def _keep(self, s: Session, msg: str | bytes, waiting: "asyncio.Queue[str | bytes]") -> None:
        """An answer a stop cancelled: the instruction it was carrying is not lost.

        A stop ends the work in flight by cancelling the answer that was running it,
        which is right for a task's own dispatch. It is wrong for an instruction the
        worker had just taken off the queue: the message is out of the queue and
        nothing has admitted it, so the person's sentence would leave no task and no
        reply - the disappearance this module's docstring says cannot happen. The
        instruction becomes a queued task here, exactly as the stop's own drain admits
        the ones it has not read yet.

        Only instructions are kept. A frame, a command's result or a setting was not
        lost work: it is state, and the next one carries the newer truth.
        """
        text = _instruction(msg)
        if text is None:
            return
        try:
            if s.took(text):
                return
            await s.hold(text)
        except Exception:  # a message that cannot be taken is not one to lose
            with suppress(asyncio.QueueFull):
                waiting.put_nowait(msg)

    async def _answer(self, s: Session, msg: str | bytes) -> None:
        try:
            await s.receive(msg)
        except ConsentNeeded as exc:
            await s.emit("error", code="consent_needed", message=str(exc))
        except DryRunOnly as exc:
            await s.emit("error", code="dry_run_only", message=str(exc))
        except MissingKey as exc:
            await s.emit("error", code="missing_key", message=str(exc))
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError, OverflowError, SyntaxError,
                struct.error, OSError) as exc:
            print(f"bad_event: {type(exc).__name__}: {str(exc)[:200]}", file=sys.stderr, flush=True)
            await s.emit("error", code="bad_event", message="Invalid event or busy session")

    async def revoke_all(self) -> int:
        """Drop the drive consent on every connected session, and say how many.

        Revoke All is answered through one session - the phone's control call
        lands in whichever session the hub is holding - but it means every client
        on this brain, so the hook it calls is this one.
        """
        sessions = list(self.sessions)
        for session in sessions:
            await session.drop_consent()
        return len(sessions)

    async def control(self, reader: Any, writer: Any, *, token: Any = None) -> Any:
        try:
            req = json.loads(await asyncio.wait_for(reader.readline(), 5))
            if token is not None:  # Windows loopback port: anyone local can connect
                presented = req.pop("token", None) if isinstance(req, dict) else None
                if not isinstance(presented, str) or not hmac.compare_digest(presented, token):
                    raise ValueError("unauthorized")
            result: dict[str, Any]
            if not self.sessions:
                result = {"offline": True}
            elif len(self.sessions) > 1:
                raise ValueError("connect only one app for MCP control")
            else:
                result = {"value": await next(iter(self.sessions)).call(**req)}
        except ValueError as exc:
            result = {"error": str(exc)}
        except Exception:
            result = {"error": "control request failed"}
        try:
            writer.write(json.dumps(result).encode() + b"\n")
            await writer.drain()
        finally:
            writer.close()


class _WindowsControl:
    """Loopback control server plus its endpoint file, removed on exit."""

    def __init__(self, server: Any, path: Any) -> None:
        self.server = server
        self.path = path

    async def __aenter__(self) -> Any:
        return self

    async def __aexit__(self, *exc: Any) -> Any:
        self.path.unlink(missing_ok=True)
        self.server.close()
        await self.server.wait_closed()
        return False


async def _start_windows_control(hub: Any, path: Any) -> Any:
    token = secrets.token_hex(32)
    server = await asyncio.start_server(lambda r, w: hub.control(r, w, token=token), "127.0.0.1", 0, limit=256 << 10)
    path = Path(path)
    tmp = None
    try:
        fd, name = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
        tmp = Path(name)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"port": server.sockets[0].getsockname()[1], "token": token}))
        os.replace(tmp, path)
    except BaseException:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
        server.close()
        await server.wait_closed()
        raise
    return _WindowsControl(server, path)


class _ProbeFilter(logging.Filter):
    """Drop websockets' "opening handshake failed" traceback when the peer was
    only checking the port: the macOS app connects and closes to see whether a
    brain is listening, and plain HTTP clients send `Connection: close`. Any
    other handshake failure keeps its traceback."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.getMessage() != "opening handshake failed" or not record.exc_info:
            return True
        exc = record.exc_info[1]
        probe = isinstance(exc, InvalidUpgrade) or (
            isinstance(exc, InvalidMessage) and isinstance(exc.__cause__, EOFError)
        )
        return not probe


def ws_logger() -> logging.Logger:
    log = logging.getLogger("drishti.server.ws")
    if not any(isinstance(f, _ProbeFilter) for f in log.filters):
        log.addFilter(_ProbeFilter())
    return log


# How long this loop may go unserved before it is written to the log. The session's
# keepalive is answered from this loop, so a gap longer than the keepalive's own window is
# the difference between a live session and a client that closes it with 1011. One second
# is far below any keepalive window and far above the cost of an ordinary turn, so a line
# here is a block, not noise.
LOOP_GAP_S = 1.0


async def _watch_the_loop(gap_s: float = LOOP_GAP_S) -> None:
    """Write a line whenever this loop goes unserved for longer than `gap_s`.

    The three Windows lanes that fail with `1011 keepalive ping timeout` have been blamed
    on the client, on the desktop and on COM, and none of it could be checked: a blocked
    loop leaves no trace of itself. This does. A gap here means the brain could not answer
    a ping while it was inside something, and the number says how long - which is the one
    fact that tells a blocked brain from a client that closed a healthy connection.
    """
    from .session import log

    last = time.monotonic()
    while True:
        await asyncio.sleep(0.05)
        now = time.monotonic()
        gap = now - last
        last = now
        if gap >= gap_s:
            log(f"loop: the brain's event loop went {gap:.1f}s without running; nothing on it answered a ping in that time")


# How long one message may take to answer before logging the wait. The reader still
# accepts replies and stops while a work request is waiting.
ANSWER_QUIET_S = 5.0
# How long a connection may hear nothing before it says so. Twenty seconds is the window a
# client's keepalive gives a server to answer a ping, so silence this long is exactly the
# condition that ends a session with 1011 - and far longer than the gap between two
# ordinary messages, so a line here is a fact and not the shape of a normal turn.
CONNECTION_QUIET_S = 20.0


def _awaiting(task: Any) -> str:
    """Where a task is waiting, in words a person can act on: the call, then its file."""
    try:
        coro = task.get_coro()
    except Exception:  # a task that cannot be read is still worth reporting
        return "somewhere this could not read"
    frames: list[str] = []
    while coro is not None and len(frames) < 6:
        frame = getattr(coro, "cr_frame", None)
        if frame is not None:
            frames.append(f"{frame.f_code.co_name} ({Path(frame.f_code.co_filename).name}:{frame.f_lineno})")
        coro = getattr(coro, "cr_await", None)
    if not frames:
        return "no frame was readable"
    return " -> ".join(frames[-3:])


def _backlog(ws: Any) -> str:
    """What is waiting to be read, in the library's own queue, when that is readable."""
    try:
        for name in ("recv_messages", "messages"):
            queue = getattr(ws, name, None)
            if queue is not None:
                try:
                    return f"{len(queue)} message(s) waiting to be read"
                except TypeError:  # an async iterator is not a queue: nothing to count
                    continue
        protocol = getattr(ws, "protocol", None)
        for name in ("messages", "recv_queue"):
            queue = getattr(protocol, name, None) if protocol is not None else None
            if queue is not None:
                try:
                    return f"{len(queue)} message(s) waiting to be read"
                except TypeError:
                    continue
    except Exception as exc:  # a library that raises here must not silence the line
        return f"not readable ({type(exc).__name__})"
    return "not readable on this library build"


async def _report_a_slow_answer(task: Any, seconds: float, since_read: Any, ws: Any) -> None:
    """One line when answering a message has taken long enough to stop the pings.

    A report, not a verdict. It answers two questions that lead to different repairs:
    what the session is awaiting (a future that never completes is one bug), and whether
    this connection is still reading at all (a session that must keep consuming while a
    task runs is another). The second one is the mechanism the keepalive lane proposed:
    `async for msg in ws: await s.receive(msg)` stops consuming while it answers, the
    receive path backs up, the transport stops pulling from the socket, arriving pings are
    never seen, no pong goes out, and the client closes with 1011 - all while this loop
    keeps turning and the loop-watch writes nothing.
    """
    from .session import log

    await asyncio.sleep(seconds)
    if task.done():
        return
    try:
        _say_how_long_one_message_took(task, seconds, since_read, ws, log)
    except Exception as exc:  # an instrument that can die silently is worse than none
        log(f"read loop quiet, a report and not a verdict: the report itself failed ({type(exc).__name__}); the session is still answering one message")


def _say_how_long_one_message_took(task: Any, seconds: float, since_read: Any, ws: Any, log: Any) -> None:
    log(
        "read loop quiet, a report and not a verdict: one message has been answered for "
        f"{seconds:.0f}s, so nothing else on this connection is being read - not even a "
        f"keepalive. Still reading: no, this coroutine has not returned since it took that "
        f"message {since_read():.1f}s ago. Backlog: {_backlog(ws)}. The session is awaiting "
        f"{_awaiting(task)}"
    )


async def _report_a_quiet_connection(last_message: Any, seconds: float, ws: Any) -> None:
    """One line when a connection that is open has heard nothing for a while.

    The watchdog above covers a session stuck inside one message. Run 50358696609 showed
    the other shape: the brain logged four client frames and then nothing at all, the
    session answered each of them promptly - so that watchdog never fired - and the client
    waited on a fifth message that never arrived. An open connection that has heard nothing
    is a different repair from a session stuck in a call, and only a watch on the gap
    between messages can see it.

    A report, not a verdict, and it says which of the two it is.
    """
    from .session import log

    while True:
        await asyncio.sleep(seconds)
        quiet = time.monotonic() - last_message[0]
        if quiet < seconds:
            continue
        try:
            _say_how_long_a_connection_was_quiet(quiet, ws, log)
        except Exception as exc:  # an instrument that can die silently is worse than none
            log(f"connection quiet, a report and not a verdict: the report itself failed ({type(exc).__name__}); this session has heard nothing for {quiet:.0f}s")
        return


def _say_how_long_a_connection_was_quiet(quiet: float, ws: Any, log: Any) -> None:
    log(
        "connection quiet, a report and not a verdict: this session has heard nothing for "
        f"{quiet:.0f}s and is waiting for the next message, so the session itself is not "
        f"stuck in a call - either the client stopped sending or the transport stopped "
        f"pulling from the socket. Backlog: {_backlog(ws)}"
    )


async def serve(
    host: Any,
    port: Any,
    cfg: Any,
    *,
    scripted_no_confirm: bool = False,
    on_listening: Callable[[], None] | None = None,
    on_paint: Callable[[Any], None] | None = None,
) -> Any:
    """Serve until stopped. `on_listening` runs once the port is bound.

    The line that says where the brain listens is printed from here, not before
    `serve()` is called: printed earlier it claimed a port nothing was listening on
    yet, and a client that read it and connected at once was refused (macos lane of
    run 50407607478).
    """
    hub = Hub(cfg, scripted_no_confirm=scripted_no_confirm, on_paint=on_paint)
    path = socket_path(port)
    chains = getattr(cfg, "adaptive_chains", None)
    warmup = None
    if chains:
        from .session import log

        warmup = asyncio.create_task(chains.prewarm(lambda event, **data: log(f"{event} {data}")))
    watcher: asyncio.Task[None] | None = None
    try:
        watcher = asyncio.create_task(_watch_the_loop())
        # Said once, at startup, so an artifact can be read without inference: which build
        # this process is, and that the watches are armed. Run 50361024749 had no quiet
        # line in its brain log and there was no way to tell "the watch never fired" from
        # "this process is not that build". Now the log answers it in one line.
        from .session import log

        try:
            from drishti import __version__

            version = f"drishti {__version__}"
        except Exception:
            version = "drishti unknown version"
        log(f"watches armed: loop gap at {LOOP_GAP_S:.0f}s, quiet answer at {ANSWER_QUIET_S:.0f}s, "
            f"quiet connection at {CONNECTION_QUIET_S:.0f}s; this brain is {version}")
        async with listen(hub.websocket, host, port, max_size=8 << 20, origins=[None], logger=ws_logger()):
            if on_listening is not None:
                # Bound: a client that connects from here on is answered.
                on_listening()
            if sys.platform == "win32":
                control = await _start_windows_control(hub, path)
            else:
                control = await asyncio.start_unix_server(hub.control, path)
            async with control:
                if scripted_no_confirm:
                    print(
                        "Confirmation prompts are off only for this fixed script in a declared background app; "
                        "hard denials still apply.",
                        flush=True,
                    )
                await asyncio.Future()
    finally:
        if watcher is not None:
            watcher.cancel()
            with suppress(asyncio.CancelledError):
                await watcher
        # warmup is only created inside `if chains`, so a set warmup means chains is
        # set too; the second test is what tells the checker that.
        if warmup is not None and chains is not None:
            warmup.cancel()
            await asyncio.gather(warmup, return_exceptions=True)
            await chains.aclose()
