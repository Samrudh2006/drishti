"""DexterPointer: a fast pointer lane backed by a dexter-server.

The planner hands over one short instruction (`Click the "Apply" button`).
This client streams the target app's frames and a virtual cursor to a
dexter-server (local MLX on a Mac, or a GPU box) at the server's control rate,
asks for a step every few frames, and turns each step into a Drishti command
lines that the caller dispatches through the safety gate and the client.

Privacy: frames come only from the session ring, which the client fills with
target-app frames masked to that app's windows. The session never builds a
pointer outside Private mode (whole-screen capture). An optional guard box refuses any frame lit
outside it before it leaves the brain.

The cursor Dexter sees is virtual: the last point this lane commanded. In
background mode the real pointer never moves, so a small arrow is drawn at the
virtual point on each frame sent, like the cursor Dexter was trained to see.
"""

from __future__ import annotations

import asyncio
import ipaddress
import time
import uuid
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from io import BytesIO
from typing import Any
from urllib.parse import urlsplit

from PIL import Image, ImageDraw

from . import wire
from .gestures import Lane, classify, presses_twice, to_px
from .wire import Rect

JPEG_QUALITY = 50  # what Dexter's own client sends
LIT = 24
WARMUP_TIMEOUT_S = 240.0  # first MLX forward pass compiles kernels
STEP_TIMEOUT_S = 10.0
OPEN_TIMEOUT_S = 10.0
CURSOR = [(0, 0), (0, 17), (4, 13), (7, 20), (10, 19), (7, 12), (12, 12)]
PRESSES = ("click", "double", "drag", "scroll")


class PointerError(ValueError):
    """Bad pointer config or a dexter-server this client cannot use."""


@dataclass
class PointResult:
    status: str  # done | pressed (dry-run) | impossible | timeout | stopped | error
    detail: str = ""
    steps: int = 0
    step_ms: list[float] = field(default_factory=list)  # request sent -> step received
    inference_ms: list[float] = field(default_factory=list)  # as the server reports it
    lines: list[str] = field(default_factory=list)
    setup_ms: float = 0.0  # connect + view + warmup + session
    first_press_ms: float | None = None  # instruction -> first click-like line
    capture: Rect | None = None

    def summary(self) -> str:
        """One line for the report: what happened, how many steps, how long each took."""
        line = f"pointer {self.status}"
        if self.detail:
            line += f" ({self.detail})"
        if self.step_ms:
            line += f", {self.steps} steps, step median {_median(self.step_ms):.0f} ms, max {max(self.step_ms):.0f} ms"
        if self.inference_ms:
            line += f", inference median {_median(self.inference_ms):.0f} ms"
        line += f", setup {self.setup_ms:.0f} ms"
        if self.first_press_ms is not None:
            line += f", first press {self.first_press_ms:.0f} ms"
        return line


def _median(values: list[float]) -> float:
    """The middle of a sorted copy, the upper middle when there are two."""
    ordered = sorted(values)
    return ordered[len(ordered) // 2]


def check_url(url: str) -> str:
    """A dexter-server URL, or the reason it is not one.

    No refusal echoes the URL: it may carry a key, so the check that names no part of it
    comes first."""
    try:
        parts = urlsplit(url)
        carries_user = parts.username is not None or parts.password is not None or "@" in parts.netloc
    except ValueError:
        raise PointerError("dexter url is not a valid URL") from None
    # Asked before any other check, so no later refusal can print a URL with a key in it.
    if carries_user or "@" in url.split("/ws", 1)[0]:
        raise PointerError("dexter url must not carry a user or password; set DRISHTI_DEXTER_KEY instead")
    scheme = parts.scheme or "none"
    if parts.scheme not in ("ws", "wss") or not parts.hostname:
        raise PointerError(f"dexter url must be ws:// or wss://host:port/ws (got scheme {scheme!r})")
    if parts.path != "/ws" or parts.query or parts.fragment:
        raise PointerError("dexter-server speaks on the /ws path only")
    return url


def is_loopback(host: str | None) -> bool:
    """Whether `host` is this machine: the loopback addresses and the name localhost. Any
    other name may resolve somewhere else, so it is not this machine."""
    if not host:
        return False
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


async def probe(
    url: str, key: str | None = None, timeout: float = 3.0, connect: Callable[..., Any] | None = None
) -> str:
    """One config handshake, no frames. Returns a plain status line."""
    pointer = DexterPointer(url, key=key, connect=connect)
    t0 = time.perf_counter()
    try:
        ws = await asyncio.wait_for(pointer._open(), timeout)
    except Exception as exc:
        raise PointerError(f"cannot reach {url} ({type(exc).__name__})") from exc
    try:
        await ws.send(wire.config(pointer.package_version))
        _, cfg = await pointer._expect(ws, {"server_config"}, timeout)
    except PointerError:
        raise
    except Exception as exc:
        raise PointerError(
            f"{url} answered but not as a dexter-server ({type(exc).__name__}: {str(exc)[:120]})"
        ) from exc
    finally:
        try:
            await ws.close()
        except Exception:
            pass
    ms = (time.perf_counter() - t0) * 1000
    return f"model {cfg.model or 'unnamed'}, {cfg.control_hz} Hz, handshake {ms:.0f} ms"


def cleartext_remote(url: str) -> bool:
    """ws:// to a host other than this machine: the frames would cross the network in
    clear, so the caller has to say so before connecting."""
    parts = urlsplit(url)
    return parts.scheme == "ws" and not is_loopback(parts.hostname)


def lit_bbox(img: Image.Image) -> tuple[int, int, int, int] | None:
    """Where the bright pixels are: the box around everything brighter than LIT, or None
    when nothing is."""
    lit = img.convert("L").point(lambda value: 255 if value > LIT else 0)
    return lit.getbbox()


@dataclass
class _Steps:
    """Request pacing, ported from Dexter's step player."""

    stride: int
    last_request: int | None = None
    awaiting: bool = False
    request_after: int = 0
    steps_end: int = 0
    rows: deque[tuple[int, tuple[float, ...]]] = field(default_factory=deque)  # (frame_id, row) to report as state

    def due(self, frame: int) -> bool:
        """Whether this frame should carry a new request: nothing sent yet, nothing in
        flight, past the frame the last answer asked for, and a full stride since."""
        if self.last_request is None:
            return True
        if self.awaiting:
            return False
        return frame >= self.request_after and frame - self.last_request >= self.stride

    def requested(self, frame: int) -> None:
        self.last_request = frame
        self.awaiting = True

    def take(self, actions: wire.Actions, frame: int) -> None:
        """Book a server answer: its steps run from the frame they land on, and the next
        request is due when the answer's own rows ask for it - at the end of the steps
        when one of them presses twice, because a repeat waits for the second press."""
        start = max(frame, self.steps_end)
        self.steps_end = start + len(actions.rows)
        self.awaiting = False
        if presses_twice(actions.rows):
            self.request_after = self.steps_end
        else:
            offset = actions.first_frame_id - actions.read_frame_id
            self.request_after = start + max(1, len(actions.rows) - offset)
        self.rows.extend((start + index, row) for index, row in enumerate(actions.rows))


class DexterPointer:
    name = "dexter"

    def __init__(
        self,
        url: str,
        *,
        key: str | None = None,
        max_seconds: float = 20.0,
        guard: Callable[[bytes], None] | None = None,
        draw_cursor: bool = True,
        package_version: str = "drishti",
        connect: Callable[..., Any] | None = None,
        max_presses: int = 2,
        max_scrolls: int = 10,
    ):
        self.url = check_url(url)
        self.key = key
        self.max_seconds = max_seconds
        self.max_presses = max_presses  # clicks, double clicks, right clicks, drags per instruction
        self.max_scrolls = max_scrolls
        self.guard = guard
        self.draw_cursor = draw_cursor
        self.package_version = package_version
        self._connect = connect

    # ------------------------------------------------------------ frames
    def _source(self, frame: Any) -> Image.Image:
        """One ring frame as an image, after the guard has seen its bytes. The guard runs
        first on purpose: it is the last place a frame can be refused before it leaves."""
        if self.guard is not None:
            self.guard(frame.jpeg)
        with Image.open(BytesIO(frame.jpeg), formats=["JPEG"]) as opened:
            opened.load()
            return opened.convert("RGB")

    def _encode(self, img: Image.Image, capture: Rect, cursor: tuple[int, int] | None) -> bytes:
        """The capture rect of `img` as the JPEG the server expects, with the cursor drawn
        in when it is asked for and the server said where it is."""
        crop = img.crop((capture.x, capture.y, capture.x + capture.w, capture.y + capture.h))
        if self.draw_cursor and cursor is not None:
            _draw_cursor(crop, cursor[0] - capture.x, cursor[1] - capture.y)
        out = BytesIO()
        crop.save(out, "JPEG", quality=JPEG_QUALITY)
        return out.getvalue()

    # ------------------------------------------------------------ socket
    async def _open(self) -> Any:
        if self._connect is not None:
            return await self._connect(self.url)
        from websockets.asyncio.client import connect

        headers = {"Authorization": f"Bearer {self.key}"} if self.key else None
        return await connect(
            self.url,
            additional_headers=headers,
            compression=None,
            max_size=1 << 20,
            open_timeout=OPEN_TIMEOUT_S,
            proxy=None,
        )

    @staticmethod
    async def _expect(ws: Any, kinds: set[str], timeout: float) -> tuple[str, Any]:
        deadline = time.monotonic() + timeout
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise PointerError(f"no {'/'.join(sorted(kinds))} from dexter-server in {timeout:.0f} s")
            kind, value = wire.decode(await asyncio.wait_for(ws.recv(), left))
            if kind in kinds:
                return kind, value
            if kind not in ("obs_ack", "keepalive", "actions"):
                raise PointerError(f"unexpected {kind} from dexter-server")

    # ------------------------------------------------------------ run
    async def point(
        self,
        instruction: str,
        *,
        frames: Any,
        dispatch: Callable[[str], Awaitable[bool]],
        should_stop: Callable[[], bool] = lambda: False,
        stop_after_press: bool = False,
    ) -> PointResult:
        """Run one instruction to done, impossible, timeout or a stop.

        stop_after_press: end with status "pressed" once the first click,
        double click, right click, drag or scroll line ran. Dry-run uses it:
        nothing changes on screen there, so Dexter would never see "done".
        """
        self._stop_after_press = stop_after_press
        if not instruction.strip():
            return PointResult("error", "empty instruction")
        t_start = time.perf_counter()
        frame = frames.newest()
        if frame is None:
            return PointResult("error", "no frame")
        try:
            img = self._source(frame)
        except Exception as exc:
            return PointResult("error", f"frame guard: {exc}")
        try:
            ws = await self._open()
        except Exception as exc:
            return PointResult("error", f"cannot reach dexter-server at {self.url}: {type(exc).__name__}")
        try:
            return await self._session(ws, instruction, frames, frame, img, dispatch, should_stop, t_start)
        except (PointerError, wire.WireError) as exc:
            return PointResult("error", str(exc)[:300])
        except (OSError, TimeoutError) as exc:
            return PointResult("error", f"dexter-server connection: {type(exc).__name__}")
        except Exception as exc:  # websockets.ConnectionClosed and friends
            return PointResult("error", f"dexter-server: {type(exc).__name__}: {str(exc)[:200]}")
        finally:
            try:
                await ws.close()
            except Exception:
                pass

    async def _handshake(self, ws: Any, frame: Any, img: Any) -> tuple[Any, Any, str]:
        """Config, view, warmup and session begin: everything that has to happen before a
        single observation, and every refusal that ends the session here rather than
        halfway through a click.

        The view is the lit region of the frame when there is one - that is the part
        Dexter watches - and the whole frame when there is not. A server that refuses the
        small view gets one more try with the whole frame, and a second refusal is the
        server saying it will not serve this screen."""
        await ws.send(wire.config(self.package_version))
        _, cfg = await self._expect(ws, {"server_config"}, OPEN_TIMEOUT_S)
        if not cfg.image_on_every_capture or cfg.combine != "play_steps":
            raise PointerError("this dexter-server does not serve a step model")
        size = (frame.width, frame.height)
        display = Rect(0, 0, *size)
        box = lit_bbox(img)
        wanted = Rect(box[0], box[1], box[2] - box[0], box[3] - box[1]) if box else display
        await ws.send(wire.view(display, wanted))
        kind, value = await self._expect(ws, {"view_set", "view_refused"}, OPEN_TIMEOUT_S)
        if kind == "view_refused" and wanted != display:
            await ws.send(wire.view(display, display))
            kind, value = await self._expect(ws, {"view_set", "view_refused"}, OPEN_TIMEOUT_S)
        if kind == "view_refused":
            raise PointerError(f"dexter-server refused the {size[0]}x{size[1]} frame: {value}")
        capture: Rect = value
        if capture.x < 0 or capture.y < 0 or capture.x + capture.w > size[0] or capture.y + capture.h > size[1]:
            raise PointerError(f"dexter-server set a view {capture} outside the {size[0]}x{size[1]} frame")
        lane = Lane(capture, cursor=(capture.x + capture.w // 2, capture.y + capture.h // 2))
        await ws.send(wire.warmup(self._encode(img, capture, lane.cursor)))
        await self._expect(ws, {"warmup_done"}, WARMUP_TIMEOUT_S)
        sid = "ff_" + uuid.uuid4().hex[:20]
        await ws.send(wire.session("session_begin", sid))
        await self._expect(ws, {"session_ready"}, OPEN_TIMEOUT_S)
        return cfg, lane, sid

    async def _session(
        self,
        ws: Any,
        instruction: str,
        frames: Any,
        frame: Any,
        img: Any,
        dispatch: Any,
        should_stop: Any,
        t_start: float,
    ) -> PointResult:
        """One instruction over an open socket: the handshake, then the step loop, then the
        session end whether the loop ended or raised."""
        cfg, lane, sid = await self._handshake(ws, frame, img)
        result = PointResult("timeout", capture=lane.capture)
        result.setup_ms = (time.perf_counter() - t_start) * 1000
        try:
            await self._play(ws, sid, cfg, instruction, frames, frame, img, lane, dispatch, should_stop, result)
        finally:
            result.lines = list(lane.sent)
            try:
                await ws.send(wire.session("session_end", sid))
                await self._expect(ws, {"session_ended"}, 2.0)
            except Exception:
                pass
        return result

    async def _play(
        self,
        ws: Any,
        sid: str,
        cfg: Any,
        instruction: str,
        frames: Any,
        frame: Any,
        img: Any,
        lane: Any,
        dispatch: Any,
        should_stop: Any,
        result: PointResult,
    ) -> Any:
        hz = cfg.control_hz
        steps = _Steps(cfg.request_stride)
        queue: asyncio.Queue[str | None] = asyncio.Queue()
        failed: list[str] = []
        requested_at: dict[int, float] = {}
        state = [0.5, 0.5, 0.0, 0.0, 0.0]
        cx, cy = lane.cursor
        state[0], state[1] = (cx - lane.capture.x) / lane.capture.w, (cy - lane.capture.y) / lane.capture.h
        t0 = time.perf_counter()
        ending: list[str] = []
        used = {False: 0, True: 0}  # click-like presses, scrolls
        dropped: list[str] = []

        def drop(reason: str) -> None:
            """End with an error and send none of the lines still queued."""
            dropped.append(reason)
            result.status, result.detail = "error", reason
            while not queue.empty():
                queue.get_nowait()

        def frame_now() -> int:
            return int((time.perf_counter() - t0) * hz)

        async def sender() -> None:
            # In order, one at a time: each line waits for the gate and the client.
            while True:
                line = await queue.get()
                if line is None or dropped:
                    return
                try:
                    ok = await dispatch(line)
                except Exception as exc:
                    ok = False
                    failed.append(f"{line}: {type(exc).__name__}")
                if not ok:
                    failed.append(line)
                    return
                if result.first_press_ms is None and line.split()[0] in PRESSES:
                    result.first_press_ms = (time.perf_counter() - t0) * 1000
                    if self._stop_after_press:
                        ending.append("pressed")
                        return

        async def receiver() -> None:
            while True:
                kind, value = wire.decode(await ws.recv())
                if kind != "actions":
                    if kind in ("obs_ack", "keepalive"):
                        continue
                    raise PointerError(f"unexpected {kind} during a session")
                if value.session_id != sid:
                    raise PointerError("actions for another session")
                sent = requested_at.pop(value.read_frame_id, None)
                if sent is not None:
                    result.step_ms.append((time.perf_counter() - sent) * 1000)
                result.inference_ms.append(value.inference_ms)
                result.steps += 1
                steps.take(value, frame_now())
                if value.step_status in ("complete", "impossible"):
                    ending.append("done" if value.step_status == "complete" else "impossible")
                    return
                g = classify(value.rows, lane.held, cfg.button_threshold, cfg.scroll_threshold, cfg.scroll_gain)
                for line in lane.lines(g):
                    verb = line.split()[0]
                    used[verb == "scroll"] += verb in PRESSES
                    if used[False] > self.max_presses or used[True] > self.max_scrolls:
                        # The screen did not show the effect Dexter wanted, so it
                        # presses again. Never repeat a click without limit.
                        result.detail = f"press limit ({self.max_presses} clicks, {self.max_scrolls} scrolls) reached"
                        ending.append("stopped")
                        return
                    queue.put_nowait(line)

        await ws.send(wire.instruction(sid, instruction, 0))
        send_task = asyncio.create_task(sender())
        recv_task = asyncio.create_task(receiver())
        seq = frame.seq
        cached: tuple[Any, bytes] = (None, b"")
        last_frame_id = -1
        try:
            while True:
                if ending:
                    result.status = ending[0]
                    break
                if recv_task.done():
                    recv_task.result()  # raises what broke the stream
                    result.status = ending[0] if ending else "error"
                    break
                if failed or send_task.done():
                    result.status, result.detail = "stopped", f"command not run: {failed[0] if failed else '?'}"
                    break
                await asyncio.sleep(0)  # let the sender and receiver run between ticks
                if should_stop():
                    result.status, result.detail = "stopped", "interrupted"
                    break
                if time.perf_counter() - t0 > self.max_seconds:
                    result.status, result.detail = "timeout", f"no done after {self.max_seconds:.0f} s"
                    break
                fid = frame_now()
                if fid <= last_frame_id:
                    await asyncio.sleep((last_frame_id + 1) / hz - (time.perf_counter() - t0))
                    continue
                last_frame_id = fid
                newest = frames.newest()
                if newest is not None and newest.seq != seq:
                    if (newest.width, newest.height) != (frame.width, frame.height):
                        # The app crop changed (window resized or moved to
                        # another display): pending points are in the old frame.
                        drop("frame size changed")
                        break
                    try:
                        img = self._source(newest)  # guard every new frame
                    except Exception as exc:
                        drop(f"frame guard refused a frame mid-run: {str(exc)[:200]}")
                        break
                    seq = newest.seq
                while steps.rows and steps.rows[0][0] <= fid:
                    _, row = steps.rows.popleft()
                    state = _row_state(row, cfg)
                request = steps.due(fid)
                if request:
                    steps.requested(fid)
                    requested_at[fid] = time.perf_counter()
                key = (seq, _cursor_px(state, lane.capture))
                if key != cached[0]:
                    cached = (key, self._encode(img, lane.capture, key[1]))
                jpeg = cached[1]
                await ws.send(wire.obs(sid, jpeg, tuple(state), fid, fid / hz, request))
                state[4] = 0.0  # a scroll is reported once
        finally:
            recv_task.cancel()
            queue.put_nowait(None)
            await asyncio.gather(recv_task, return_exceptions=True)
            # Let lines already decided finish: they are short and gated.
            try:
                await asyncio.wait_for(send_task, STEP_TIMEOUT_S)
            except (TimeoutError, asyncio.TimeoutError):
                send_task.cancel()
            if failed and result.status not in ("stopped", "error"):
                result.status, result.detail = "stopped", f"command not run: {failed[0]}"


def _row_state(row: tuple[float, ...], cfg: Any) -> list[float]:
    """One row of a server answer as the state an observation carries: where the pointer
    is, each button as 0 or 1 past the threshold, and a scroll only when it is big enough
    to be a scroll rather than a wobble."""
    return [
        row[0],
        row[1],
        float(row[2] > cfg.button_threshold),
        float(row[3] > cfg.button_threshold),
        row[4] if abs(row[4]) >= cfg.scroll_threshold else 0.0,
    ]


def _draw_cursor(crop: Image.Image, x: int, y: int) -> None:
    """The pointer, drawn where the server says it is: the same arrow Dexter's client
    draws, white with a dark outline so it reads on any background."""
    points = [(x + dx, y + dy) for dx, dy in CURSOR]
    ImageDraw.Draw(crop).polygon(points, fill=(255, 255, 255), outline=(0, 0, 0))


def _cursor_px(state: Any, capture: Rect) -> tuple[int, int]:
    """The cursor the server reports, as pixels inside the captured frame."""
    return to_px(state[0], state[1], capture)
