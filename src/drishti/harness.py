"""A client that exists only to prove the brain works.

It speaks the vendored protocol (`protocol/drishti-protocol.v1.json`) over
loopback WebSocket and does what a real client does: create a session, stream
frames, hand over an instruction, answer the commands the brain sends back, and
report what the brain said. It runs on Linux with no screen and no Windows, so
the brain's task queue can be proven end to end in CI.

Frame framing, from `server/session.py`: `>BdI` (kind, client timestamp, seq)
followed by JPEG bytes, kind 1.
"""

from __future__ import annotations

import asyncio
import json
import struct
import time
from dataclasses import dataclass, field
from io import BytesIO
from typing import Any, Callable, Iterable, cast

from PIL import Image

from .client.desktop import on_the_desktop

HEADER = struct.Struct(">BdI")
FRAME_KIND = 1


def jpeg_bytes(shade: int = 200, size: tuple[int, int] = (640, 360)) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", size, (shade, shade, shade)).save(buffer, format="JPEG", quality=70)
    return buffer.getvalue()


@dataclass
class HarnessResult:
    session: dict[str, Any] = field(default_factory=dict)
    tasks: list[dict[str, Any]] = field(default_factory=list)
    commands: list[dict[str, Any]] = field(default_factory=list)
    labels: list[str] = field(default_factory=list)
    said: list[str] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)
    other: list[str] = field(default_factory=list)
    # Every command the client carried out, in order, with what it did and what
    # it said back. Task states and lines alone cannot say where a run stalled.
    steps: list[dict[str, Any]] = field(default_factory=list)
    # A plan the engine showed before acting: the steps, and whether anything ran
    # before the user's go.
    plans: list[dict[str, Any]] = field(default_factory=list)

    @property
    def done_titles(self) -> list[str]:
        return [t["title"] for t in self.tasks if t.get("state") == "done"]

    @property
    def states(self) -> list[tuple[str, str]]:
        return [(t["title"], str(t.get("state"))) for t in self.tasks]


class Harness:
    """A minimal conforming client."""

    def __init__(
        self,
        url: str,
        *,
        mode: str = "dry-run",
        platform: str = "windows",
        client: str = "drishti-harness/0.1",
        size: tuple[int, int] = (640, 360),
        actor: Any = None,
        target_app: str = "",
        approve: bool = True,
        recapture: Callable[[], bytes | None] | None = None,
        line_budget: float | None = None,
    ) -> None:
        self.url = url
        self.mode = mode
        self.platform = platform
        self.client_name = client
        self.size = size
        self.result = HarnessResult()
        # With an actor the harness carries the commands out instead of only
        # acknowledging them, which is what makes a run end-to-end.
        self.actor = actor
        self.target_app = target_app
        # A real client shows a confirmation and the user answers it. The
        # harness answers, so a run that needs one is not a run that hangs.
        self.approve = approve
        # How to photograph the screen right now, when this stand-in is meant to
        # behave like the shipped client. The shipped client's capture thread sends
        # pictures continuously while it works; a stand-in that sends frames only
        # before the task leaves every change check with nothing newer to read, and
        # a run whose work actually happened ends "done with an unreadable screen".
        # None means this harness photographs nothing, which is the older behaviour
        # the protocol tests that predate this rely on.
        self.recapture = recapture
        # How long one desktop line may take before this stand-in says so. None means
        # no bound, which is what every caller had before run 50355215878: the
        # harness awaited `actor.run` with nothing timing it out, so a desktop call
        # that never returned stopped the session silently and twenty seconds later
        # the socket's own keepalive closed the connection and reported the server
        # as silent. The server was answering; the client was waiting on a call that
        # had not come back. This is an instrument, not a fix: it names the verb and
        # keeps the run red rather than turning a hang into a refusal that passes.
        self.line_budget = line_budget
        # Two numbers that separate "this stand-in starved its own keepalive" from
        # "the server really went quiet", because run 50356744665 could not tell them
        # apart: how many times the pump cancelled its read, and when the last event
        # arrived. Nothing here changes behaviour; it only counts.
        self.recv_cancels = 0
        self.last_event_at: float | None = None
        self.opened_at: float | None = None
        # The client's half of the same report: what it sent, what completed, what is
        # still pending, and how many connections this stand-in ever opened - because a
        # client that reads one socket and writes another would explain both logs at once.
        self.sends_started = 0
        self.sends_done = 0
        self.sends_pending = 0
        self.last_send_at: float | None = None
        self.last_send_kind = ""
        self.connections_opened = 0
        self.connection_id = ""
        # The read discipline. The shipped client reads its socket continuously and never
        # cancels a read; this stand-in used to call recv() inside a half-second wait_for,
        # so it cancelled the read twice a second for a whole session. Runs 50358696609,
        # 50359998778 and 50361024749 all closed with `sent 1011 keepalive ping timeout`
        # while the packaged client's own session (ours-through-the-client) was green on
        # the same runner with the same brain. So the reader runs on its own, the same way
        # the real client's does, and everything else drains what it brings.
        self._inbox: asyncio.Queue[Any] = asyncio.Queue()
        self._reader: asyncio.Task[Any] | None = None
        self._reader_error: BaseException | None = None
        self._ws: Any = None
        self._seq = 0
        self._standin: tuple[bytes, float] | None = None
        self._cmd_seq = 0

    def close_report(self) -> str:
        """What the stand-in's own numbers say when a session ends badly.

        Run 50356744665 failed with a keepalive close and nothing else: the bound on a
        desktop line never fired, so the hang was somewhere else, and the log could not
        say whether this reader had starved its own pong handling or the server had
        gone quiet. These four numbers answer that, and the sentence says which side it
        is talking about so a reader does not take it as a verdict on the product.
        """
        now = time.monotonic()
        age = "unknown" if self.opened_at is None else f"{now - self.opened_at:.1f}s"
        since = "never" if self.last_event_at is None else f"{now - self.last_event_at:.1f}s"
        latency = getattr(self._ws, "latency", None)
        sent_since = "never" if self.last_send_at is None else f"{now - self.last_send_at:.1f}s"
        return (
            f"harness report, about this stand-in client and not the product: the session was open "
            f"for {age}; the last event arrived {since} before the close; the pump cancelled its "
            f"read {self.recv_cancels} time(s) (pump slices, not socket reads - the reader "
            f"is a task of its own since 8e174e4); the socket's own latency reading was "
            f"{latency if latency is not None else 'not available'}. Sent: {self.sends_started} "
            f"message(s) started, {self.sends_done} completed, {self.sends_pending} still pending, "
            f"the last a {self.last_send_kind!r} {sent_since} before the close. Connections opened: "
            f"{self.connections_opened}, this one {self.connection_id or 'none'}"
        )

    # ------------------------------------------------------------- lifecycle
    async def open(self, timeout: float = 10.0) -> dict[str, Any]:
        import websockets

        self._ws = await asyncio.wait_for(websockets.connect(self.url, max_size=8 << 20), timeout)
        self.connections_opened += 1
        self.connection_id = f"0x{id(self._ws):x}"
        self._reader = asyncio.create_task(self._read_forever())
        await self.send(
            "session.create",
            {
                "mode": self.mode,
                "modes": ["dry-run", "background", "guide"],
                "client": self.client_name,
                "platform": self.platform,
                "capture": "screen",
                **({"target_app": self.target_app} if self.target_app else {}),
                "capabilities": ["frames", "ax", "commands"],
                "displays": [
                    {
                        "id": 1,
                        "width_pt": self.size[0],
                        "height_pt": self.size[1],
                        "scale": 1,
                        "origin": [0, 0],
                    }
                ],
            },
        )
        event = await asyncio.wait_for(self._next_json(), timeout)
        if event.get("type") != "session.created":
            raise RuntimeError(f"expected session.created, got {event.get('type')!r}")
        data = event.get("data", {})
        if not isinstance(data, dict):
            raise RuntimeError(
                f"expected session.created data to be an object, got {type(data).__name__}"
            )
        self.result.session = data
        self.opened_at = time.monotonic()
        return self.result.session

    async def close(self) -> None:
        if self._reader is not None:
            self._reader.cancel()
            with __import__("contextlib").suppress(BaseException):
                await self._reader
            self._reader = None
        if self._ws is not None:
            await self._ws.close()
            self._ws = None

    # ---------------------------------------------------------------- sending
    async def send(self, kind: str, data: dict[str, Any]) -> None:
        """Send one message, counting it and saying whether it ever completed.

        The server's log for run 50358696609 shows four client frames and never a fifth,
        while this client read for fifty seconds and heard nothing for forty-eight of them.
        Those two logs together cannot say whether the fifth frame was never written or was
        written and never arrived - so every send is counted, and the count is in the
        report. A send that is still pending when the session closes is the one number that
        separates a client that stopped talking from a transport that stopped delivering.
        """
        self.sends_started += 1
        self.sends_pending += 1
        self.last_send_kind = kind
        try:
            await self._ws.send(json.dumps({"type": kind, "data": data}))
        finally:
            self.sends_pending -= 1
        self.sends_done += 1
        self.last_send_at = time.monotonic()

    async def frame(
        self,
        jpeg: bytes | None = None,
        *,
        changed_rect: Iterable[int] | None = None,
        captured: float | None = None,
        unchanged: bool | None = None,
    ) -> int:
        """Send one frame, stamped with when the picture was taken.

        The stand-in screen is made once and resent; a fresh stamp on every resend made
        the same picture look like a new capture each time, which is the one thing the
        brain must not be told when it is ordering frames by capture time.
        """
        if jpeg is None:
            if self._standin is None:
                self._standin = (jpeg_bytes(), time.time())
            jpeg, made_at = self._standin
            ts = made_at if captured is None else float(captured)
        else:
            ts = time.time() if captured is None else float(captured)
        self._seq += 1
        await self._ws.send(HEADER.pack(FRAME_KIND, ts, self._seq) + jpeg)
        meta: dict[str, Any] = {
            "seq": self._seq,
            "width": self.size[0],
            "height": self.size[1],
            "display": 1,
            "captured": ts,
            "windows": 1,
        }
        if changed_rect is not None:
            meta["changed_rect"] = list(changed_rect)
        # The client's own answer to "are these the pixels you sent last time?". The
        # shipped client sends it (`client/app.py`), and the brain uses it to know a
        # still screen is still the screen: without it, a frame that arrives with the
        # same pixels looks like a new picture of a screen nobody has re-read, and a
        # line read from one seconds ago is refused as stale while nothing has moved.
        # A stand-in that leaves it out is not neutral - it makes the brain behave as
        # if the screen were never re-read.
        if unchanged is not None:
            meta["unchanged"] = bool(unchanged)
        await self.send("media.frame.meta", meta)
        return self._seq

    async def say(self, text: str) -> None:
        await self.send("input.text.append", {"text": text})

    async def approve_plan(self, *, approved: bool = True) -> None:
        """Answer a shown plan: the go, or a no."""
        await self.send("plan.reply", {"approved": approved})

    async def audio(self, pcm: bytes) -> None:
        """Push one block of PCM16 as the client's microphone would."""
        self._seq += 1
        await self._ws.send(HEADER.pack(2, time.time(), self._seq) + pcm)

    async def audio_end(self, *, speech_end: float | None = None) -> None:
        """The push-to-talk key was released: transcribe what arrived.

        `speech_end` is when the person stopped talking, as the shipped client stamps it.
        A stand-in that leaves it out is timed from the brain's receipt instead, which is
        the same number only when the audio was already on the socket.
        """
        await self.send(
            "input.audio.end", {} if speech_end is None else {"speech_end": float(speech_end)}
        )

    async def stop(self) -> None:
        """The user stops: end the running task now, leave the queue alone."""
        await self.send("stop", {})

    # ---------------------------------------------------------------- reading
    async def _read_forever(self) -> None:
        """Read the socket continuously, the way the shipped client does.

        Nothing here cancels a read: the loop runs until the connection ends, and what it
        receives is queued for whoever is pumping. That is the difference the packaged
        client proved on the same runner - its transport held where this one closed.
        """
        try:
            while True:
                message = await self._ws.recv()
                await self._inbox.put(message)
        except asyncio.CancelledError:
            raise
        except BaseException as exc:  # the close is delivered to whoever is pumping
            self._reader_error = exc
            await self._inbox.put(None)

    async def _next_json(self) -> dict[str, Any]:
        while True:
            message = await self._inbox.get()
            if message is None:  # the reader ended: hand its reason to the caller
                raise self._reader_error or RuntimeError("the connection ended")
            if isinstance(message, bytes):
                continue
            return cast("dict[str, Any]", json.loads(message))

    async def pump(self, *, seconds: float, stop_when: Any = None) -> HarnessResult:
        """Read events until the condition holds or the time is up."""
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            try:
                event = await asyncio.wait_for(self._next_json(), max(0.05, deadline - time.monotonic()))
            except asyncio.TimeoutError:
                self.recv_cancels += 1
                break
            await self._handle(event)
            if stop_when is not None and stop_when(self.result):
                break
        return self.result

    async def _handle(self, event: dict[str, Any]) -> None:
        self.last_event_at = time.monotonic()
        kind = event.get("type")
        data = event.get("data") or {}
        if kind == "task.updated":
            entry = {
                "task_id": data.get("task_id"),
                "state": data.get("state"),
                "title": data.get("title", ""),
            }
            self.result.tasks.append(entry)
        elif kind == "computer.commands":
            for cmd in data.get("cmds", []):
                self.result.commands.append(cmd)
                await self._answer(cmd)
        elif kind == "confirm.request":
            await self.send("confirm.reply", {"confirm_id": data.get("confirm_id"), "approved": self.approve})
        elif kind == "computer.label.updated":
            self.result.labels.append(str(data.get("label", "")))
        elif kind == "computer.plan":
            self.result.plans.append(dict(data))
        elif kind == "say":
            self.result.said.append(str(data.get("text", "")))
        elif kind == "error":
            self.result.errors.append(data)
        else:
            self.result.other.append(str(kind))

    async def _answer(self, cmd: dict[str, Any]) -> None:
        self._cmd_seq += 1
        started = time.time()
        ok = True
        observed: dict[str, Any] = {"via": "harness", "planned": [cmd.get("line", "")]}
        if self.actor is not None and cmd.get("mode") != "dry-run":
            # The client's job: carry the line out, then say what was done. Off the
            # loop, on the one thread that owns the desktop: a line takes as long as
            # the desktop takes, and this loop is the one answering the session.
            verb = str(cmd.get("line", "")).partition(" ")[0].strip()
            started = time.monotonic()
            try:
                if self.line_budget is None:
                    done = await on_the_desktop(self.actor.run, cmd)
                else:
                    done = await asyncio.wait_for(on_the_desktop(self.actor.run, cmd), self.line_budget)
                observed = dict(done)
            except asyncio.TimeoutError:
                # Said as a failure, not sent as a refusal: a lane that reads this as
                # an ordinary refusal would go green on a desktop call that never
                # came back, which is the one outcome that would tell us nothing.
                elapsed = time.monotonic() - started
                raise RuntimeError(
                    f"the desktop call for {verb!r} did not return after {elapsed:.1f}s "
                    f"(budget {self.line_budget:.0f}s); the session was still open and the "
                    "brain was still answering, so this is the client side of the line"
                ) from None
            except Exception as exc:  # a refused command is a refusal, not a success
                ok = False
                observed = {"via": "harness-actor", "error": f"{type(exc).__name__}: {exc}"}
        self.result.steps.append(
            {
                "line": str(cmd.get("line", "")),
                "ok": ok,
                "did": str(observed.get("did", "")),
                "via": str(observed.get("via", "")),
                "error": str(observed.get("error", "")),
                "notes": [str(n) for n in observed.get("notes", []) or []],
            }
        )
        await self.send(
            "computer.command.results",
            {
                "results": [
                    {
                        "cmd_id": cmd.get("cmd_id", str(self._cmd_seq)),
                        "ok": ok,
                        "at": time.time(),
                        # When this client began to carry the line out, on the wall clock
                        # the brain times a spoken turn with (the shipped client sends it too).
                        "started": started,
                        "observed": observed,
                        # The brain reports a refusal's words from here; without
                        # it every refusal reads as "no acknowledgement".
                        **({"error": observed["error"]} if not ok and "error" in observed else {}),
                    }
                ]
            },
        )
        # Then a picture of the screen as it is now, because the brain's next
        # question is what that line did. Never a synthesized change: the bytes are
        # a fresh capture or there is no frame at all, and a capture that fails or
        # raises sends nothing, so the brain's answer stays "cannot tell" rather
        # than becoming a change this client invented.
        if self.recapture is not None:
            try:
                fresh = await on_the_desktop(self.recapture)
            except Exception:
                fresh = None
            if fresh:
                await self.frame(fresh)


async def run_utterance(
    url: str,
    utterance: str,
    *,
    seconds: float = 12.0,
    frames: int = 3,
    mode: str = "dry-run",
    expect_tasks: int | None = None,
) -> HarnessResult:
    """Create a session, stream a few frames, say one thing, and collect what happened."""
    harness = Harness(url, mode=mode)
    await harness.open()
    try:
        for index in range(frames):
            await harness.frame(jpeg_bytes(200 - index * 20))
            await asyncio.sleep(0.02)
        await harness.say(utterance)

        def settled(result: HarnessResult) -> bool:
            done = [t for t in result.tasks if t.get("state") in ("done", "stopped")]
            if expect_tasks is None:
                return bool(done)
            return len({t["task_id"] for t in done}) >= expect_tasks

        await harness.pump(seconds=seconds, stop_when=settled)
    finally:
        await harness.close()
    return harness.result
