"""Gemini Live: one persistent bidirectional WebSocket session.

Mic audio (raw 16 kHz mono PCM16LE) and change-gated JPEG frames (capped at one
per second) go up as `realtimeInput`; text comes back as it is produced, from
`outputAudioTranscription` on native-audio models and from any non-thought text
part. VAD and an explicit client barge-in cancel a turn, and both
`contextWindowCompression` and `sessionResumption` are configured so an
audio+video session survives the two-minute uncompressed limit and the
ten-minute socket lifetime.
"""

from __future__ import annotations

import asyncio
import base64
import json
import ssl
import time
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Callable, Mapping, Sequence, cast
from urllib.parse import urlparse

import certifi
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidURI

from drishti.config import ws_proxy
from drishti.redact import redact
from drishti.engine.types import Frame, Message, ToolSpec

from .base import ProviderError, StreamTiming
from .errors import BROKEN, CONFIG, NO_REPLY, REQUEST, SERVER, TIMEOUT, own_failure, socket_failure

DEFAULT_MODEL = "gemini-4-live"
DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_AUDIO_SAMPLE_RATE = 16_000
MAX_VIDEO_FPS = 1.0
RESUMPTION_HANDLE_TTL_S = 2 * 60 * 60  # 2 hours, per the Live API docs
DEFAULT_RECV_TIMEOUT_S = 60.0


def build_ws_url(base_url: str = DEFAULT_BASE_URL) -> str:
    """The BidiGenerateContent WebSocket URL for a Gemini REST base URL."""
    parsed = urlparse(base_url or DEFAULT_BASE_URL)
    if parsed.scheme in {"ws", "wss"} and "BidiGenerateContent" in parsed.path:
        return base_url
    scheme = "ws" if parsed.scheme in {"http", "ws"} else "wss"
    host = parsed.netloc or "generativelanguage.googleapis.com"
    segments = [s for s in parsed.path.split("/") if s]
    version = segments[0] if segments and segments[0].startswith("v") else "v1beta"
    return f"{scheme}://{host}/ws/google.ai.generativelanguage.{version}.GenerativeService.BidiGenerateContent"


def _decode_ws_message(raw: str | bytes | bytearray) -> dict[str, Any]:
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8")
    data = json.loads(raw)
    if not isinstance(data, dict):
        said = "Gemini Live sent a non-object WebSocket payload"
        raise ProviderError(said, failure=own_failure(NO_REPLY, said, provider="gemini-live"))
    return data


@dataclass
class LiveSessionConfig:
    """What one Live session asks the server for."""

    response_modalities: tuple[str, ...] = ("AUDIO",)
    output_audio_transcription: bool = True
    input_audio_transcription: bool = False
    audio_sample_rate: int = DEFAULT_AUDIO_SAMPLE_RATE
    max_fps: float = MAX_VIDEO_FPS
    # Context window compression keeps an audio+video session running past 2 minutes.
    enable_context_compression: bool = True
    compression_trigger_tokens: int | None = None
    compression_target_tokens: int | None = None
    # Session resumption carries the state across the ~10 minute socket rotations.
    enable_session_resumption: bool = True
    # Barge-in: START_OF_ACTIVITY_INTERRUPTS cancels generation when the user speaks.
    activity_handling: str = "START_OF_ACTIVITY_INTERRUPTS"
    disable_automatic_vad: bool = False
    silence_duration_ms: int | None = None
    prefix_padding_ms: int | None = None
    turn_coverage: str | None = None
    media_resolution: str | None = None
    thinking_level: str | None = None
    proactive_video: bool = False
    max_reconnects: int = 3
    recv_timeout_s: float = DEFAULT_RECV_TIMEOUT_S

    def clamped_min_frame_interval(self) -> float:
        fps = min(max(self.max_fps, 0.05), MAX_VIDEO_FPS)
        return 1.0 / fps


def build_setup_message(
    model: str,
    cfg: LiveSessionConfig,
    *,
    system_instruction: str = "",
    tools: Sequence[ToolSpec] = (),
    max_tokens: int | None = None,
    resumption_handle: str | None = None,
) -> dict[str, Any]:
    """The first `BidiGenerateContentSetup` message of a session."""
    model_resource = model if model.startswith("models/") else f"models/{model}"
    gen_cfg: dict[str, Any] = {
        "responseModalities": list(cfg.response_modalities),
    }
    if max_tokens is not None and max_tokens > 0:
        gen_cfg["maxOutputTokens"] = max_tokens
    if cfg.media_resolution:
        gen_cfg["mediaResolution"] = cfg.media_resolution
    if cfg.thinking_level:
        gen_cfg["thinkingConfig"] = {"thinkingLevel": cfg.thinking_level}

    setup: dict[str, Any] = {
        "model": model_resource,
        "generationConfig": gen_cfg,
    }
    if system_instruction:
        setup["systemInstruction"] = {"parts": [{"text": system_instruction}]}
    if tools:
        # Deeper thinking on gemini-4-live (LOW/MEDIUM/HIGH) needs NON_BLOCKING declarations.
        non_blocking = bool(cfg.thinking_level and cfg.thinking_level.strip().upper() in {"LOW", "MEDIUM", "HIGH"})
        setup["tools"] = [
            {
                "functionDeclarations": [
                    {
                        "name": t.name,
                        "description": t.description,
                        **({"parameters": t.parameters} if t.parameters else {}),
                        **({"behavior": "NON_BLOCKING"} if non_blocking else {}),
                    }
                    for t in tools
                ]
            }
        ]
    if cfg.output_audio_transcription:
        setup["outputAudioTranscription"] = {}
    if cfg.input_audio_transcription:
        setup["inputAudioTranscription"] = {}

    # Realtime input, and how a barge-in is signalled.
    rt_cfg: dict[str, Any] = {"activityHandling": cfg.activity_handling}
    aad: dict[str, Any] = {}
    if cfg.disable_automatic_vad:
        aad["disabled"] = True
    if cfg.silence_duration_ms is not None:
        aad["silenceDurationMs"] = int(cfg.silence_duration_ms)
    if cfg.prefix_padding_ms is not None:
        aad["prefixPaddingMs"] = int(cfg.prefix_padding_ms)
    if aad:
        rt_cfg["automaticActivityDetection"] = aad
    if cfg.turn_coverage:
        rt_cfg["turnCoverage"] = cfg.turn_coverage
    setup["realtimeInputConfig"] = rt_cfg

    if cfg.enable_context_compression:
        sliding: dict[str, Any] = {}
        if cfg.compression_target_tokens is not None:
            sliding["targetTokens"] = str(int(cfg.compression_target_tokens))
        comp: dict[str, Any] = {"slidingWindow": sliding}
        if cfg.compression_trigger_tokens is not None:
            comp["triggerTokens"] = str(int(cfg.compression_trigger_tokens))
        setup["contextWindowCompression"] = comp

    if cfg.enable_session_resumption:
        resumption: dict[str, Any] = {}
        if resumption_handle:
            resumption["handle"] = resumption_handle
        setup["sessionResumption"] = resumption

    if cfg.proactive_video:
        setup["proactivity"] = {"proactiveAudio": True, "proactiveVideo": True}

    return {"setup": setup}


@dataclass
class LiveSessionState:
    """What a caller can observe about a session: resumption, rotation, barge-in."""

    resumption_handle: str | None = None
    resumption_handle_at: float | None = None
    resumable: bool = False
    go_away_received: bool = False
    go_away_time_left: str | None = None
    reconnect_count: int = 0
    interrupted_count: int = 0
    frames_sent: int = 0
    frames_dropped_rate_limit: int = 0
    audio_bytes_sent: int = 0
    cancelled_tool_ids: list[str] = field(default_factory=list)

    def valid_handle(self, now: float | None = None) -> str | None:
        if not self.resumption_handle or self.resumption_handle_at is None:
            return None
        ts = time.monotonic() if now is None else now
        if (ts - self.resumption_handle_at) >= RESUMPTION_HANDLE_TTL_S:
            return None
        return self.resumption_handle


class GeminiLiveSession:
    """A managed Live session: one socket, one frame a second, resumption, barge-in."""

    def __init__(
        self,
        *,
        model: str,
        api_key: str,
        base_url: str = DEFAULT_BASE_URL,
        config: LiveSessionConfig | None = None,
        system_instruction: str = "",
        tools: Sequence[ToolSpec] = (),
        max_tokens: int | None = None,
        state: LiveSessionState | None = None,
        on_audio: Callable[[bytes], None] | None = None,
        on_input_transcription: Callable[[str], None] | None = None,
        on_interrupt: Callable[[], None] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.model = model.removeprefix("models/")
        self._key = api_key
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self.config = config or LiveSessionConfig()
        self.system_instruction = system_instruction
        self.tools = tuple(tools)
        self.max_tokens = max_tokens
        self.state = state if state is not None else LiveSessionState()
        self.on_audio = on_audio
        self.on_input_transcription = on_input_transcription
        self.on_interrupt = on_interrupt
        self._clock = clock

        self._ws_cm: Any = None
        self._ws: Any = None
        self._send_lock = asyncio.Lock()
        self._last_frame_at: float | None = None
        self._cancel_event = asyncio.Event()
        self._closed = False
        self.last_send_at: float | None = None

    async def __aenter__(self) -> GeminiLiveSession:
        await self.connect()
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.close()

    async def connect(self, timing: StreamTiming | None = None) -> None:
        """Open the socket, send `setup`, and wait for `setupComplete`."""
        self._closed = False
        url = build_ws_url(self.base_url)
        ssl_ctx = ssl.create_default_context(cafile=certifi.where()) if url.startswith("wss://") else None
        try:
            self._ws_cm = connect(
                url,
                ssl=ssl_ctx,
                additional_headers={"x-goog-api-key": self._key},
                proxy=cast(Any, ws_proxy(url)),
            )
            self._ws = await self._ws_cm.__aenter__()
        except (OSError, TimeoutError, asyncio.TimeoutError, ConnectionClosed, InvalidHandshake, InvalidURI) as exc:
            # The handshake is the one part of a live call that can fail before the
            # model is reached at all, and it used to leave as a bare OSError: no
            # adapter named, nothing said about a retry.
            raise self._socket_failed(exc, connecting=True) from exc
        if timing is not None:
            timing.mark_headers()

        setup_msg = build_setup_message(
            self.model,
            self.config,
            system_instruction=self.system_instruction,
            tools=self.tools,
            max_tokens=self.max_tokens,
            resumption_handle=self.state.valid_handle(self._clock()),
        )
        await self._send_json(setup_msg)
        await self._await_setup_complete()

    def _socket_failed(self, exc: BaseException, *, connecting: bool) -> ProviderError:
        """A socket failure of this adapter, named for it, with the retry answer."""
        host = urlparse(self.base_url).netloc or "the Gemini Live server"
        failure = socket_failure(exc, where=host, provider="gemini-live", model=self.model, connecting=connecting)
        return ProviderError(failure.detail, failure=failure)

    def _ws_closed_error(self, exc: ConnectionClosed) -> ProviderError:
        close = exc.rcvd or exc.sent
        code = close.code if close is not None else 1006
        reason = redact((close.reason or "").strip(), (self._key,)) if close is not None else ""
        detail = f"code={code}, reason={reason}" if reason else f"code={code}"
        said = f"Gemini Live WebSocket closed ({detail})"
        return ProviderError(said, failure=own_failure(BROKEN, said, provider="gemini-live", model=self.model))

    async def _await_setup_complete(self) -> None:
        deadline = self._clock() + self.config.recv_timeout_s
        while True:
            remaining = max(0.1, deadline - self._clock())
            try:
                raw = await asyncio.wait_for(self._ws.recv(), timeout=remaining)
            except ConnectionClosed as exc:
                raise self._ws_closed_error(exc) from exc
            except asyncio.TimeoutError as exc:
                # The socket opened and the server never finished the setup: a stall,
                # and one that has to say whose stall it was.
                raise self._socket_failed(exc, connecting=False) from exc
            msg = _decode_ws_message(raw)
            self._handle_control_fields(msg)
            if "error" in msg:
                status = msg["error"].get("status") or msg["error"].get("code") or "unknown"
                said = f"Gemini Live setup error: {redact(str(status), (self._key,))}"
                # A refused handshake is the key, the model name or the request:
                # asking again asks with the same one.
                raise ProviderError(
                    said,
                    failure=own_failure(REQUEST, said, provider="gemini-live", model=self.model, retryable=False),
                )
            if "setupComplete" in msg or "setup_complete" in msg:
                return

    async def close(self) -> None:
        self._closed = True
        cm = self._ws_cm
        self._ws_cm = None
        self._ws = None
        if cm is not None:
            try:
                await cm.__aexit__(None, None, None)
            except Exception:
                pass

    async def reconnect(self, timing: StreamTiming | None = None) -> bool:
        """Reconnect on the newest valid resumption handle, within the budget."""
        if not self.config.enable_session_resumption:
            return False
        if self.state.reconnect_count >= self.config.max_reconnects:
            return False
        if not self.state.valid_handle(self._clock()):
            return False
        await self.close()
        self.state.reconnect_count += 1
        self.state.go_away_received = False
        await self.connect(timing=timing)
        return True

    async def _send_json(self, payload: dict[str, Any]) -> None:
        if self._ws is None and not self._closed:
            # A socket rotation (goAway or a drop) is in progress: give it a
            # moment rather than failing a frame that is about to be sendable.
            for _ in range(50):
                await asyncio.sleep(0.1)
                if self._ws is not None or self._closed:
                    break
        if self._ws is None:
            raise _not_connected(self.model)
        async with self._send_lock:
            await self._ws.send(json.dumps(payload))
        self.last_send_at = self._clock()

    async def send_tool_response(self, responses: Sequence[Mapping[str, Any]]) -> None:
        """Answer `toolCall.functionCalls` (each: id, name, response)."""
        await self._send_json({"toolResponse": {"functionResponses": [dict(r) for r in responses]}})

    async def recv_message(self) -> dict[str, Any]:
        """The next server message on an always-on session (there are no turn boundaries).

        A dropped socket is reconnected on the saved handle, and a `goAway` is
        acted on before it lands, so the ten-minute socket cap never ends a session.
        """
        while True:
            if self.state.go_away_received and self.state.valid_handle(self._clock()):
                await self._rotate()
            ws = self._ws
            if ws is None:
                raise _not_connected(self.model)
            try:
                raw = await ws.recv()
            except ConnectionClosed as exc:
                if not self._closed and self.state.valid_handle(self._clock()) and await self._rotate():
                    continue
                raise self._ws_closed_error(exc) from exc
            msg = _decode_ws_message(raw)
            self._handle_control_fields(msg)
            return msg

    async def _rotate(self) -> bool:
        """A new socket on the resumption handle. Outside the reconnect budget."""
        cm = self._ws_cm
        self._ws_cm = None
        self._ws = None
        if cm is not None:
            try:
                await cm.__aexit__(None, None, None)
            except Exception:
                pass
        self.state.reconnect_count += 1
        self.state.go_away_received = False
        try:
            await self.connect()
        except Exception:
            return False
        return True

    async def send_audio(self, pcm_chunk: bytes, *, sample_rate: int | None = None) -> None:
        """One raw 16-bit little-endian mono PCM chunk."""
        if not pcm_chunk:
            return
        rate = sample_rate or self.config.audio_sample_rate
        self.state.audio_bytes_sent += len(pcm_chunk)
        await self._send_json(
            {
                "realtimeInput": {
                    "audio": {
                        "mimeType": f"audio/pcm;rate={rate}",
                        "data": base64.b64encode(pcm_chunk).decode("ascii"),
                    }
                }
            }
        )

    async def send_audio_end(self) -> None:
        """Flush cached server audio at the end of an utterance or a mic pause."""
        await self._send_json({"realtimeInput": {"audioStreamEnd": True}})

    async def send_frame(self, frame: Frame, *, wait: bool = False) -> bool:
        """One JPEG screen frame, inside the one-a-second cap.

        True when it went out, False when the cap dropped it. `wait=True` sleeps
        until the next slot instead of dropping.
        """
        min_interval = self.config.clamped_min_frame_interval()
        now = self._clock()
        if self._last_frame_at is not None:
            elapsed = now - self._last_frame_at
            if elapsed < min_interval:
                if not wait:
                    self.state.frames_dropped_rate_limit += 1
                    return False
                await asyncio.sleep(min_interval - elapsed)
                now = self._clock()

        self._last_frame_at = now
        self.state.frames_sent += 1
        await self._send_json(
            {
                "realtimeInput": {
                    "video": {
                        "mimeType": frame.mime,
                        "data": frame.b64(),
                    }
                }
            }
        )
        return True

    async def send_text(self, text: str) -> None:
        """Realtime text input."""
        if not text:
            return
        await self._send_json({"realtimeInput": {"text": text}})

    async def send_client_content(self, messages: Sequence[Message], *, turn_complete: bool = True) -> None:
        """Structured conversation turns, through `clientContent`."""
        turns: list[dict[str, Any]] = []
        for m in messages:
            if m.role == "system":
                continue
            role = "model" if m.role == "assistant" else "user"
            turns.append({"role": role, "parts": [{"text": m.content}]})
        if not turns and not turn_complete:
            return
        await self._send_json({"clientContent": {"turns": turns, "turnComplete": turn_complete}})

    async def cancel(self) -> None:
        """Barge-in: stop yielding the active turn and interrupt generation."""
        self._cancel_event.set()
        if self.on_interrupt is not None:
            self.on_interrupt()
        if self._ws is not None and not self._closed:
            try:
                if self.config.disable_automatic_vad:
                    await self._send_json({"realtimeInput": {"activityStart": {}}})
                else:
                    # Per the clientContent docs, an empty turn interrupts any
                    # in-flight model generation.
                    await self._send_json({"clientContent": {"turns": [], "turnComplete": False}})
            except Exception:
                pass

    def reset_cancel(self) -> None:
        self._cancel_event.clear()

    def _handle_control_fields(self, msg: Mapping[str, Any]) -> None:
        update = msg.get("sessionResumptionUpdate") or msg.get("session_resumption_update")
        if isinstance(update, Mapping):
            self.state.resumable = bool(update.get("resumable", False))
            handle = update.get("newHandle") or update.get("new_handle")
            if isinstance(handle, str) and handle:
                self.state.resumption_handle = handle
                self.state.resumption_handle_at = self._clock()

        go_away = msg.get("goAway") or msg.get("go_away")
        if isinstance(go_away, Mapping):
            self.state.go_away_received = True
            tl = go_away.get("timeLeft") or go_away.get("time_left")
            if tl is not None:
                self.state.go_away_time_left = str(tl)

        tool_cancel = msg.get("toolCallCancellation") or msg.get("tool_call_cancellation")
        if isinstance(tool_cancel, Mapping):
            ids = tool_cancel.get("ids")
            if isinstance(ids, list):
                self.state.cancelled_tool_ids.extend(str(i) for i in ids)

    async def receive_turn(self, *, timing: StreamTiming | None = None) -> AsyncIterator[str]:
        """Text deltas for the active turn, until it completes or is cancelled.

        The socket is reconnected on the saved resumption handle when the server
        rotates it (a `goAway` or a drop).
        """
        self._cancel_event.clear()
        while True:
            if self._cancel_event.is_set():
                return

            try:
                recv_task = asyncio.create_task(self._ws.recv())
                cancel_task = asyncio.create_task(self._cancel_event.wait())
                done, pending = await asyncio.wait(
                    {recv_task, cancel_task},
                    timeout=self.config.recv_timeout_s,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for task in pending:
                    task.cancel()
                    try:
                        await task
                    except BaseException:
                        pass
                if not done:
                    said = "Gemini Live receive timed out"
                    raise ProviderError(
                        said, failure=own_failure(TIMEOUT, said, provider="gemini-live", model=self.model)
                    )
                if cancel_task in done and self._cancel_event.is_set():
                    return
                raw = recv_task.result()
            except ConnectionClosed as exc:
                if await self.reconnect(timing=timing):
                    continue
                raise self._ws_closed_error(exc) from exc

            msg = _decode_ws_message(raw)
            self._handle_control_fields(msg)

            if "error" in msg:
                status = msg["error"].get("status") or msg["error"].get("code") or "unknown"
                said = f"Gemini Live error: {status}"
                raise ProviderError(said, failure=own_failure(SERVER, said, provider="gemini-live", model=self.model))

            usage = msg.get("usageMetadata") or msg.get("usage_metadata")
            if isinstance(usage, Mapping) and timing is not None:
                if usage.get("promptTokenCount") is not None:
                    timing.input_tokens = usage.get("promptTokenCount")
                if usage.get("responseTokenCount") is not None:
                    timing.output_tokens = usage.get("responseTokenCount")

            server_content = msg.get("serverContent") or msg.get("server_content")
            if not isinstance(server_content, Mapping):
                # Between turns, a GoAway is worth acting on now.
                if self.state.go_away_received and self.state.resumable and self.state.valid_handle(self._clock()):
                    if await self.reconnect(timing=timing):
                        continue
                continue

            in_tx = server_content.get("inputTranscription") or server_content.get("input_transcription")
            if isinstance(in_tx, Mapping):
                in_text = in_tx.get("text")
                if isinstance(in_text, str) and in_text and self.on_input_transcription is not None:
                    self.on_input_transcription(in_text)

            if server_content.get("interrupted"):
                self.state.interrupted_count += 1
                if self.on_interrupt is not None:
                    self.on_interrupt()
                # Barge-in cancelled generation: the rest of this turn is stale.
                return

            model_turn = server_content.get("modelTurn") or server_content.get("model_turn")
            if isinstance(model_turn, Mapping):
                for part in model_turn.get("parts", ()):
                    if not isinstance(part, Mapping) or part.get("thought"):
                        continue
                    inline = part.get("inlineData") or part.get("inline_data")
                    if isinstance(inline, Mapping) and self.on_audio is not None:
                        b64 = inline.get("data")
                        if isinstance(b64, str) and b64:
                            self.on_audio(base64.b64decode(b64))
                    text = part.get("text")
                    if isinstance(text, str) and text:
                        if timing is not None:
                            timing.mark_token()
                        yield text

            out_tx = server_content.get("outputTranscription") or server_content.get("output_transcription")
            if isinstance(out_tx, Mapping):
                tx_text = out_tx.get("text")
                if isinstance(tx_text, str) and tx_text:
                    if timing is not None:
                        timing.mark_token()
                    yield tx_text

            turn_complete = bool(server_content.get("turnComplete") or server_content.get("turn_complete"))
            interaction_status = server_content.get("interactionStatus") or server_content.get("interaction_status")
            if turn_complete and interaction_status != "IN_PROGRESS":
                if timing is not None:
                    timing.mark_done()
                return


class GeminiLiveProvider:
    """The `Provider` adapter for the Gemini Live API."""

    supports_images = True
    supports_audio_in = True
    coordinate_space = "norm1000"  # Gemini models point on a 0-1000 grid

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        api_key: str | None = None,
        base_url: str = DEFAULT_BASE_URL,
        *,
        config: LiveSessionConfig | None = None,
        persist_resumption: bool = True,
        on_audio: Callable[[bytes], None] | None = None,
        on_input_transcription: Callable[[str], None] | None = None,
        on_interrupt: Callable[[], None] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.model = (model or DEFAULT_MODEL).removeprefix("models/")
        self.name = f"gemini-live:{self.model}"
        self._key = api_key
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self.config = config or LiveSessionConfig()
        self.persist_resumption = persist_resumption
        self.on_audio = on_audio
        self.on_input_transcription = on_input_transcription
        self.on_interrupt = on_interrupt
        self._clock = clock
        self.state = LiveSessionState()
        self.timing = StreamTiming()
        self._active_session: GeminiLiveSession | None = None

    def open_session(
        self,
        *,
        system_instruction: str = "",
        tools: Sequence[ToolSpec] = (),
        max_tokens: int | None = None,
    ) -> GeminiLiveSession:
        """A persistent session as an async context manager."""
        if not self._key:
            raise _no_key(self.model)
        session_state = self.state if self.persist_resumption else LiveSessionState()
        return GeminiLiveSession(
            model=self.model,
            api_key=self._key,
            base_url=self.base_url,
            config=self.config,
            system_instruction=system_instruction,
            tools=tools,
            max_tokens=max_tokens,
            state=session_state,
            on_audio=self.on_audio,
            on_input_transcription=self.on_input_transcription,
            on_interrupt=self.on_interrupt,
            clock=self._clock,
        )

    async def cancel(self) -> None:
        """Cancel the turn `stream()` is running now (barge-in)."""
        if self._active_session is not None:
            await self._active_session.cancel()

    async def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[Frame] = (),
        tools: Sequence[ToolSpec] = (),
        max_tokens: int = 800,
        audio: AsyncIterator[bytes] | None = None,
        frames: AsyncIterator[Frame] | None = None,
        pace_images: bool = False,
    ) -> AsyncIterator[str]:
        """One Live turn: screen frames (<= 1 fps), the messages, and any mic PCM,
        yielding text deltas as soon as they arrive."""
        if not self._key:
            raise _no_key(self.model)

        self.timing = StreamTiming()
        system_instruction = "\n\n".join(m.content for m in messages if m.role == "system" and m.content)
        non_system = [m for m in messages if m.role != "system"]

        session = self.open_session(
            system_instruction=system_instruction,
            tools=tools,
            max_tokens=max_tokens,
        )
        self._active_session = session
        frame_task: asyncio.Task[None] | None = None
        try:
            await session.connect(timing=self.timing)

            # A batch of frames, inside the one-a-second cap.
            for frame in images:
                await session.send_frame(frame, wait=pace_images)

            # A live screen: whatever the caller's iterator produces, dropped by the cap.
            if frames is not None:

                async def _pump_frames() -> None:
                    async for frame in frames:
                        await session.send_frame(frame, wait=False)

                frame_task = asyncio.create_task(_pump_frames())

            sent_audio = False
            if audio is not None:
                if non_system:
                    await session.send_client_content(non_system, turn_complete=False)
                async for chunk in audio:
                    if chunk:
                        sent_audio = True
                        await session.send_audio(chunk)
                if sent_audio:
                    await session.send_audio_end()
                elif non_system:
                    await session.send_client_content([], turn_complete=True)
            elif non_system:
                await session.send_client_content(non_system, turn_complete=True)
            else:
                await session.send_text("Describe what is on screen and suggest the next step.")

            async for delta in session.receive_turn(timing=self.timing):
                yield delta
        finally:
            if frame_task is not None:
                frame_task.cancel()
                try:
                    await frame_task
                except BaseException:
                    pass
            self._active_session = None
            await session.close()


def create(model: str, config: Any) -> GeminiLiveProvider:
    return GeminiLiveProvider(
        model=model or DEFAULT_MODEL,
        api_key=config.api_key("gemini"),
        base_url=config.base_url("gemini") or DEFAULT_BASE_URL,
    )


def _no_key(model: str) -> ProviderError:
    said = "no Gemini API key (set GEMINI_API_KEY)"
    return ProviderError(said, failure=own_failure(CONFIG, said, provider="gemini-live", model=model))


def _not_connected(model: str) -> ProviderError:
    """The session was used before it was opened: our own lifecycle, not the wire."""
    said = "Gemini Live WebSocket is not connected"
    return ProviderError(said, failure=own_failure(CONFIG, said, provider="gemini-live", model=model))
