"""Gemini Computer Use, streamed: the model's own actions as our command lines.

The model answers with function calls on a normalized 0-999 grid. This adapter
maps each call into the pixel space of the screenshot it was shown and yields
command lines, so the executor, the safety gate and the mode treat a computer-use
turn exactly like a text turn.

Nothing is dropped: an action with no grammar equivalent, and a call the model
itself blocked or wants confirmed, become `say "..."` lines a person can read.
"""

from __future__ import annotations

import math
from typing import Any, AsyncIterator, Mapping, Sequence

from drishti.engine.keys import normalize_key, platform_now
from drishti.engine.commands import MAX_TYPE_CHARS, MAX_WAIT_MS
from drishti.engine.types import Frame, Message, ToolSpec
from ._http import sse_json
from .base import ProviderError, StreamTiming
from .errors import (
    AUTH,
    CONFLICT,
    CONFIG,
    ERROR,
    NOT_FOUND,
    RATE_LIMITED,
    REQUEST,
    SERVER,
    STALLED,
    own_failure,
    status_failure,
)
from .gemini import _drop_thinking_for_retry, default_thinking

DEFAULT_MODEL = "gemini-4-neon"
DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_ENVIRONMENT = "ENVIRONMENT_DESKTOP"
GRID_SIZE = 1000
DEFAULT_SCROLL_MAGNITUDE = 300

# Extra key aliases emitted by Gemini Computer Use (X11 / Playwright / W3C names)
# mapped into canonical `drishti.engine.keys` names.
_GEMINI_KEY_ALIASES: dict[str, str] = {
    "control_l": "control",
    "control_r": "rightcontrol",
    "ctrl_l": "control",
    "ctrl_r": "rightcontrol",
    "shift_l": "shift",
    "shift_r": "rightshift",
    "alt_l": "option",
    "alt_r": "rightoption",
    "option_l": "option",
    "option_r": "rightoption",
    "super_l": "cmd",
    "super_r": "rightcmd",
    "meta_l": "cmd",
    "meta_r": "rightcmd",
    "command_l": "cmd",
    "command_r": "rightcmd",
    "caps_lock": "capslock",
    "arrow_left": "left",
    "arrow_right": "right",
    "arrow_up": "up",
    "arrow_down": "down",
    "kp_enter": "return",
    "linefeed": "return",
    "prior": "pageup",
    "next": "pagedown",
    "bracketleft": "[",
    "bracketright": "]",
    "apostrophe": "'",
    "grave": "`",
    "audio_raise_volume": "volumeup",
    "audio_lower_volume": "volumedown",
    "audio_mute": "mute",
}


def quote_arg(text: str) -> str:
    """Text as one double-quoted single-line argument the grammar can read."""
    escaped = (
        text.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\r\n", "\n")
        .replace("\r", "\n")
        .replace("\n", "\\n")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


def format_say(text: str) -> str:
    cleaned = " ".join(text.strip().split())
    return f"say {quote_arg(cleaned or 'action noted')}"


def denormalize_coord(value: int | float, size: int) -> int:
    """A normalized 0-999 coordinate in `[0, size - 1]` screenshot pixels."""
    if size <= 0:
        raise ValueError(f"screenshot dimension must be positive, got {size}")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"invalid coordinate: {value!r}")
    clamped = max(0.0, min(float(GRID_SIZE - 1), float(value)))
    # 0 and 999 are the ends of the screen, not points inside it: the grid's
    # ends map onto the last pixel, so the far column and row can be reached.
    px = int(round((clamped / float(GRID_SIZE - 1)) * (size - 1)))
    return max(0, min(size - 1, px))


def denormalize_point(x: int | float, y: int | float, width: int, height: int) -> tuple[int, int]:
    """A normalized `(x, y)` pair as screenshot pixels."""
    return denormalize_coord(x, width), denormalize_coord(y, height)


def denormalize_magnitude(magnitude: int | float, axis_size: int) -> int:
    """A normalized 0-999 scroll magnitude as a positive pixel distance."""
    if axis_size <= 0:
        raise ValueError(f"axis dimension must be positive, got {axis_size}")
    if isinstance(magnitude, bool) or not isinstance(magnitude, (int, float)) or not math.isfinite(magnitude):
        raise ValueError(f"invalid scroll magnitude: {magnitude!r}")
    clamped = max(0.0, min(float(GRID_SIZE), abs(float(magnitude))))
    # A magnitude of zero is a scroll of nothing. Rounding it up to one pixel
    # would move the page when the model asked it not to.
    return max(0, int(round((clamped / float(GRID_SIZE)) * axis_size)))


def normalize_gemini_key(raw: str) -> str | None:
    """Normalize a Gemini Computer Use key name to `drishti.engine.keys`."""
    if not isinstance(raw, str):
        return None
    if raw == " ":
        return "space"
    token = raw.strip().lower()
    if not token:
        return None
    if token == "delete":
        # X11 and Playwright mean forward delete by `Delete`; Backspace is `BackSpace`.
        return "forwarddelete"
    token = _GEMINI_KEY_ALIASES.get(token, token)
    # normalize_key reads the client's platform, not the brain's, so a bare `delete`
    # already means the client's Delete: forward on Windows, rub-out on macOS. What
    # it answers is what the parser will make of the line, so it is passed through.
    return normalize_key(token)


def _extract_xy(
    args: Mapping[str, Any], width: int, height: int, x_key: str = "x", y_key: str = "y"
) -> tuple[int, int] | None:
    if x_key not in args or y_key not in args:
        return None
    try:
        return denormalize_point(args[x_key], args[y_key], width, height)
    except ValueError:
        return None


def _unsupported_say(name: str, args: Mapping[str, Any], detail: str = "") -> str:
    bits: list[str] = [f"Unsupported Gemini action {name}"]
    if detail:
        bits.append(detail)
    intent = args.get("intent")
    if isinstance(intent, str) and intent.strip():
        bits.append(f"intent: {intent.strip()}")
    return format_say("; ".join(bits))


def action_to_lines(
    name: str,
    args: Mapping[str, Any] | None,
    *,
    width: int,
    height: int,
    require_confirmation_blocks: bool = True,
) -> list[str]:
    """One computer-use function call as command lines.

    Every returned line conforms to the command grammar and parses
    cleanly with `drishti.engine.commands.parse_line(..., width=width, height=height)`.
    """
    action = (name or "").strip().lower()
    data: Mapping[str, Any] = args if isinstance(args, Mapping) else {}

    # The model's own safety verdict comes before any action is emitted.
    safety = data.get("safety_decision")
    if isinstance(safety, Mapping):
        decision = str(safety.get("decision", "")).strip().lower()
        explanation = str(safety.get("explanation") or "").strip()
        if decision == "blocked":
            msg = f"Blocked action {action}: {explanation}" if explanation else f"Blocked action {action}"
            return [format_say(msg)]
        if decision == "require_confirmation" and require_confirmation_blocks:
            msg = (
                f"Confirmation required for {action}: {explanation}"
                if explanation
                else f"Confirmation required for {action}"
            )
            return [format_say(msg)]

    if action in {"click", "click_at"}:
        pt = _extract_xy(data, width, height)
        if pt is None:
            return [_unsupported_say(action, data, "missing or invalid x/y")]
        return [f"click {pt[0]} {pt[1]}"]

    if action == "double_click":
        pt = _extract_xy(data, width, height)
        if pt is None:
            return [_unsupported_say(action, data, "missing or invalid x/y")]
        return [f"double {pt[0]} {pt[1]}"]

    if action == "triple_click":
        pt = _extract_xy(data, width, height)
        if pt is None:
            return [_unsupported_say(action, data, "missing or invalid x/y")]
        return [f"click {pt[0]} {pt[1]} left x3"]

    if action == "right_click":
        pt = _extract_xy(data, width, height)
        if pt is None:
            return [_unsupported_say(action, data, "missing or invalid x/y")]
        return [f"click {pt[0]} {pt[1]} right"]

    if action == "middle_click":
        pt = _extract_xy(data, width, height)
        if pt is None:
            return [_unsupported_say(action, data, "missing or invalid x/y")]
        return [f"click {pt[0]} {pt[1]} middle"]

    if action in {"move", "hover_at"}:
        pt = _extract_xy(data, width, height)
        if pt is None:
            return [_unsupported_say(action, data, "missing or invalid x/y")]
        return [f"move {pt[0]} {pt[1]}"]

    if action == "drag_and_drop":
        start = _extract_xy(data, width, height, "start_x", "start_y")
        if start is None:
            start = _extract_xy(data, width, height, "x", "y")
        end = _extract_xy(data, width, height, "end_x", "end_y")
        if end is None:
            end = _extract_xy(data, width, height, "destination_x", "destination_y")
        if start is None or end is None:
            return [_unsupported_say(action, data, "missing or invalid drag coordinates")]
        return [f"drag {start[0]} {start[1]} {end[0]} {end[1]}"]

    if action in {"scroll", "scroll_at", "scroll_document"}:
        if action == "scroll_document" and "x" not in data and "y" not in data:
            pt = denormalize_point(500, 500, width, height)
        else:
            pt = _extract_xy(data, width, height)
            if pt is None:
                pt = denormalize_point(500, 500, width, height)
        direction = str(data.get("direction", "down")).strip().lower()
        raw_mag = data.get("magnitude_in_pixels", data.get("magnitude", DEFAULT_SCROLL_MAGNITUDE))
        try:
            if direction == "down":
                dx, dy = 0, denormalize_magnitude(raw_mag, height)
            elif direction == "up":
                dx, dy = 0, -denormalize_magnitude(raw_mag, height)
            elif direction == "right":
                dx, dy = denormalize_magnitude(raw_mag, width), 0
            elif direction == "left":
                dx, dy = -denormalize_magnitude(raw_mag, width), 0
            else:
                return [_unsupported_say(action, data, f"unknown scroll direction {direction!r}")]
        except ValueError as exc:
            return [_unsupported_say(action, data, str(exc))]
        return [f"scroll {pt[0]} {pt[1]} {dx} {dy}"]

    if action in {"type", "type_text_at"}:
        lines: list[str] = []
        if "x" in data and "y" in data:
            pt = _extract_xy(data, width, height)
            if pt is None:
                return [_unsupported_say(action, data, "invalid x/y for type")]
            lines.append(f"click {pt[0]} {pt[1]}")
        if data.get("clear_before_typing"):
            # Select-all is the platform's own shortcut: cmd on a macOS client,
            # ctrl everywhere else. Asking the client, not the brain.
            lines.append("press cmd+a" if platform_now() == "macos" else "press ctrl+a")
            lines.append("press delete")
        text = data.get("text")
        if isinstance(text, str) and text:
            for idx in range(0, len(text), MAX_TYPE_CHARS):
                lines.append(f"type {quote_arg(text[idx : idx + MAX_TYPE_CHARS])}")
        if data.get("press_enter"):
            lines.append("press return")
        if not lines:
            return [_unsupported_say(action, data, "empty type text")]
        return lines

    if action == "press_key":
        raw_key = data.get("key")
        norm = normalize_gemini_key(raw_key) if isinstance(raw_key, str) else None
        if norm is None:
            return [_unsupported_say(action, data, f"unknown key {raw_key!r}")]
        return [f"press {norm}"]

    if action in {"hotkey", "key_combination"}:
        raw_keys = data.get("keys")
        if isinstance(raw_keys, str):
            parts = [p for p in raw_keys.split("+") if p]
        elif isinstance(raw_keys, list):
            parts = [str(p) for p in raw_keys]
        else:
            parts = []
        if not parts:
            return [_unsupported_say(action, data, "missing keys")]
        normalized: list[str] = []
        for p in parts:
            norm = normalize_gemini_key(p)
            if norm is None:
                return [_unsupported_say(action, data, f"unknown key {p!r} in {raw_keys!r}")]
            normalized.append(norm)
        return [f"press {'+'.join(normalized)}"]

    if action == "key_down":
        raw_key = data.get("key")
        norm = normalize_gemini_key(raw_key) if isinstance(raw_key, str) else None
        if norm is None:
            return [_unsupported_say(action, data, f"unknown key {raw_key!r}")]
        return [f"hold {norm}"]

    if action == "key_up":
        raw_key = data.get("key")
        norm = normalize_gemini_key(raw_key) if isinstance(raw_key, str) else None
        if norm is None:
            return [_unsupported_say(action, data, f"unknown key {raw_key!r}")]
        return [f"release {norm}"]

    if action in {"wait", "wait_5_seconds"}:
        raw_sec = 5 if action == "wait_5_seconds" else data.get("seconds", 1)
        if isinstance(raw_sec, bool) or not isinstance(raw_sec, (int, float)) or not math.isfinite(raw_sec):
            return [_unsupported_say(action, data, f"invalid seconds {raw_sec!r}")]
        ms = max(0, min(MAX_WAIT_MS, int(round(float(raw_sec) * 1000.0))))
        return [f"wait {ms}"]

    if action in {"mouse_down", "mouse_up"}:
        # `hold mouse` / `release mouse`, after a move when a point came with it
        # (a move with the button down is a drag to the executor).
        button = str(data.get("button", "left")).strip().lower()
        if button not in {"left", "right", "middle"}:
            button = "left"
        lines = []
        if "x" in data or "y" in data:
            pt = _extract_xy(data, width, height)
            if pt is None:
                return [_unsupported_say(action, data, "invalid x/y")]
            lines.append(f"move {pt[0]} {pt[1]}")
        lines.append(f"hold mouse {button}" if action == "mouse_down" else "release mouse")
        return lines

    # A known action with no grammar equivalent, or an unknown one: always a
    # `say` line, so nothing is dropped silently.
    detail_parts: list[str] = []
    if action == "long_press":
        pt = _extract_xy(data, width, height)
        if pt is not None:
            detail_parts.append(f"at ({pt[0]}, {pt[1]})")
    elif action == "navigate" and isinstance(data.get("url"), str):
        detail_parts.append(f"url={data['url']}")
    elif action == "open_app" and isinstance(data.get("app_name"), str):
        detail_parts.append(f"app={data['app_name']}")
    return [_unsupported_say(action or "unknown", data, ", ".join(detail_parts))]


def build_payload(
    messages: list[Message],
    images: Sequence[Frame],
    *,
    tools: Sequence[ToolSpec] = (),
    max_tokens: int = 800,
    environment: str = DEFAULT_ENVIRONMENT,
    excluded_predefined_functions: Sequence[str] = (),
    enable_prompt_injection_detection: bool | None = None,
    thinking_level: str | None = None,
) -> dict[str, Any]:
    """A `streamGenerateContent` body with the native `computerUse` tool on."""
    system_parts = [m.content for m in messages if m.role == "system" and m.content]
    contents: list[dict[str, Any]] = []
    for m in messages:
        if m.role == "system":
            continue
        role = "model" if m.role == "assistant" else "user"
        contents.append({"role": role, "parts": [{"text": m.content}]})

    if images:
        if not contents or contents[-1]["role"] != "user":
            contents.append({"role": "user", "parts": []})
        image_parts = [{"inlineData": {"mimeType": f.mime, "data": f.b64()}} for f in images]
        contents[-1]["parts"] = image_parts + contents[-1]["parts"]

    if not contents:
        contents.append({"role": "user", "parts": [{"text": "Inspect the screen and choose the next action."}]})

    cu_cfg: dict[str, Any] = {"environment": environment}
    if excluded_predefined_functions:
        cu_cfg["excludedPredefinedFunctions"] = list(excluded_predefined_functions)
    if enable_prompt_injection_detection is not None:
        cu_cfg["enablePromptInjectionDetection"] = bool(enable_prompt_injection_detection)

    request_tools: list[dict[str, Any]] = [{"computerUse": cu_cfg}]
    if tools:
        decls = [
            {
                "name": t.name,
                "description": t.description,
                **({"parameters": t.parameters} if t.parameters else {}),
            }
            for t in tools
        ]
        request_tools.append({"functionDeclarations": decls})

    gen_cfg: dict[str, Any] = {"maxOutputTokens": max_tokens}
    if thinking_level:
        gen_cfg["thinkingConfig"] = {"thinkingLevel": thinking_level}

    payload: dict[str, Any] = {
        "contents": contents,
        "tools": request_tools,
        "generationConfig": gen_cfg,
    }
    if system_parts:
        payload["systemInstruction"] = {"parts": [{"text": "\n\n".join(system_parts)}]}
    return payload


class GeminiComputerUseProvider:
    """Drives a Gemini Computer Use model and yields command lines."""

    supports_images = True
    supports_audio_in = False
    coordinate_space = "pixels"  # the 0-999 grid is mapped here, before any line is written

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        api_key: str | None = None,
        base_url: str = DEFAULT_BASE_URL,
        *,
        environment: str = DEFAULT_ENVIRONMENT,
        default_width: int = 1280,
        default_height: int = 800,
        excluded_predefined_functions: Sequence[str] = (),
        enable_prompt_injection_detection: bool | None = None,
        thinking_level: str | None = "auto",
        require_confirmation_blocks: bool = True,
    ) -> None:
        self.model = (model or DEFAULT_MODEL).removeprefix("models/")
        self.name = f"gemini-computer-use:{self.model}"
        self._key = api_key
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self.environment = environment
        self.default_width = default_width
        self.default_height = default_height
        self.excluded_predefined_functions = tuple(excluded_predefined_functions)
        self.enable_prompt_injection_detection = enable_prompt_injection_detection
        if thinking_level == "auto":
            default = default_thinking(self.model)
            self.thinking_level: str | None = default.get("thinkingLevel") if default else None
        else:
            self.thinking_level = thinking_level
        self.require_confirmation_blocks = require_confirmation_blocks
        self.timing = StreamTiming()

    async def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[Frame] = (),
        tools: Sequence[ToolSpec] = (),
        max_tokens: int = 800,
    ) -> AsyncIterator[str]:
        if not self._key:
            said = "no Gemini API key (set GEMINI_API_KEY)"
            raise ProviderError(
                said, failure=own_failure(CONFIG, said, provider="gemini-computer-use", model=self.model)
            )

        width = images[-1].width if images else self.default_width
        height = images[-1].height if images else self.default_height
        url = f"{self.base_url}/models/{self.model}:streamGenerateContent?alt=sse"
        headers = {"x-goog-api-key": self._key, "content-type": "application/json"}

        self.timing = StreamTiming()
        payload = build_payload(
            messages,
            images,
            tools=tools,
            max_tokens=max_tokens,
            environment=self.environment,
            excluded_predefined_functions=self.excluded_predefined_functions,
            enable_prompt_injection_detection=self.enable_prompt_injection_detection,
            thinking_level=self.thinking_level,
        )
        retried = False
        while True:
            text_buffer: list[str] = []
            yielded = False

            # This attempt's buffer, bound here so each retry gets a new one.
            def flush_text_buffer(buf: list[str] = text_buffer) -> str | None:
                if not buf:
                    return None
                combined = "".join(buf).strip()
                buf.clear()
                if not combined:
                    return None
                return format_say(combined) + "\n"

            try:
                async for event in sse_json(
                    url,
                    headers=headers,
                    payload=payload,
                    timing=self.timing,
                    base_url=self.base_url,
                    provider="gemini-computer-use",
                    model=self.model,
                ):
                    if "error" in event:
                        status = event["error"].get("status") or event["error"].get("code") or "unknown"
                        said = f"Gemini Computer Use error: {status}"
                        raise ProviderError(said, failure=_error_failure(status, said, self.model))

                    usage = event.get("usageMetadata")
                    if isinstance(usage, Mapping):
                        if usage.get("promptTokenCount") is not None:
                            self.timing.input_tokens = usage.get("promptTokenCount")
                        if usage.get("candidatesTokenCount") is not None:
                            self.timing.output_tokens = usage.get("candidatesTokenCount")

                    for cand in event.get("candidates", ()):
                        parts = cand.get("content", {}).get("parts", ())
                        for part in parts:
                            if part.get("thought"):
                                continue
                            fc = part.get("functionCall") or part.get("function_call")
                            if isinstance(fc, Mapping):
                                pending = flush_text_buffer()
                                if pending is not None:
                                    self.timing.mark_token()
                                    yielded = True
                                    yield pending
                                lines = action_to_lines(
                                    str(fc.get("name", "")),
                                    fc.get("args"),
                                    width=width,
                                    height=height,
                                    require_confirmation_blocks=self.require_confirmation_blocks,
                                )
                                for line in lines:
                                    self.timing.mark_token()
                                    yielded = True
                                    yield line + "\n"
                                continue
                            text = part.get("text")
                            if isinstance(text, str) and text:
                                text_buffer.append(text)
                                if "\n" in text:
                                    pending = flush_text_buffer()
                                    if pending is not None:
                                        self.timing.mark_token()
                                        yielded = True
                                        yield pending
            except ProviderError as exc:
                if not yielded and _drop_thinking_for_retry(payload, exc):
                    retried = True
                    self.timing = StreamTiming()
                    continue
                raise

            pending = flush_text_buffer()
            if pending is not None:
                self.timing.mark_token()
                yielded = True
                yield pending
            if retried and yielded:
                self.thinking_level = None
            self.timing.mark_done()
            return


# The statuses this API answers with, as kinds from the one table. Anything not named
# here is an error that says nothing about a retry, so the answer is "no" rather than
# a guess: a status nobody classified is not evidence that asking again helps.
_GOOGLE_STATUS: dict[str, tuple[str, bool]] = {
    "RESOURCE_EXHAUSTED": (RATE_LIMITED, True),
    "UNAVAILABLE": (SERVER, True),
    "INTERNAL": (SERVER, True),
    "DEADLINE_EXCEEDED": (STALLED, True),
    "ABORTED": (CONFLICT, True),
    "UNAUTHENTICATED": (AUTH, False),
    "PERMISSION_DENIED": (AUTH, False),
    "NOT_FOUND": (NOT_FOUND, False),
    "INVALID_ARGUMENT": (REQUEST, False),
    "FAILED_PRECONDITION": (REQUEST, False),
}


def _error_failure(status: Any, said: str, model: str) -> Any:
    """The failure behind an error event: named for this adapter, classified by status."""
    if isinstance(status, int) and not isinstance(status, bool):
        return status_failure(status, said, provider="gemini-computer-use", model=model)
    kind, retryable = _GOOGLE_STATUS.get(str(status).strip().upper(), (ERROR, False))
    return own_failure(kind, said, provider="gemini-computer-use", model=model, retryable=retryable)


def create(model: str, config: Any) -> GeminiComputerUseProvider:
    return GeminiComputerUseProvider(
        model=model or DEFAULT_MODEL,
        api_key=config.api_key("gemini"),
        base_url=config.base_url("gemini") or DEFAULT_BASE_URL,
    )
