"""A scripted provider: canned text in small chunks, with optional delays.

It is how the first run shows a dry run with no key and no network, and how a
benchmark scripts a reply without writing code.
"""

from __future__ import annotations

import asyncio
from typing import Any, AsyncIterator, Sequence

from drishti.engine.types import Frame, Message

from .base import StreamTiming, ToolSpec

DEFAULT_SCRIPT = 'open "Safari"\nwait 500\ndone "opened Safari (scripted)"\n'


def _demo_script(frame: Frame | None = None) -> str:
    """The dry run. Keep its original target when it fits, else the frame's centre."""
    x, y = 640, 360
    if frame is not None and (x >= frame.width or y >= frame.height):
        x, y = frame.width // 2, frame.height // 2
    return (
        'say "This is a dry run. I plan every click and key, and post nothing."\n'
        f"move {x} {y}\n"
        f"click {x} {y}\n"
        'type "hello from Drishti"\n'
        'done "dry run finished, nothing was sent to your apps"\n'
    )


DEMO_SCRIPT = _demo_script()
SCRIPTS = {"demo": DEMO_SCRIPT}

# What the demo says it is, in the words a person reads. Scripted, not a model: it plans
# from a fixed script so the first minute after an install can show the pipeline working
# with no key, no network and no download - and it must never read as the product
# thinking. `dry_run` is the mode it is offered in, because a script that posted clicks
# would be automation nobody asked for.
DEMO_SPEC = "demo:scripted"
DEMO_LABEL = "demo: a scripted model for a first look. No key, no network, nothing is clicked."


class FakeProvider:
    supports_images = True
    supports_audio_in = False

    def __init__(
        self,
        model: str = "",
        script: str | list[str] | None = None,
        chunk: int = 7,
        delay_s: float = 0.0,
        first_token_s: float = 0.0,
    ):
        self.model = model or "scripted"
        # The demo's own name says what it is, in every log line and every sentence the
        # product prints: a scripted model, not a model that thought about the screen.
        # The model half is "scripted" whatever the caller called it: `demo:demo` says the
        # same word twice and tells nobody anything, while `demo:scripted` says vendor and
        # model in one string, so every journal line and every sentence that carries the id
        # is honest without needing another sentence beside it.
        if model in ("scripted", "demo"):
            # self.model keeps what the caller passed: the demo's own script builder asks
            # for "demo" to know it may aim at the screenshot. Only the NAME is normalised.
            self.name = "demo:scripted"
        else:
            self.name = f"fake:{self.model}"
        self.scripts = [script] if isinstance(script, str) else list(script or [DEFAULT_SCRIPT])
        self.chunk = chunk
        self.delay_s = delay_s
        self.first_token_s = first_token_s  # simulated prefill: request -> headers and first token
        self.calls: list[dict[str, Any]] = []
        self.timing = StreamTiming()

    async def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[Frame] = (),
        tools: Sequence[ToolSpec] = (),
        max_tokens: int = 800,
    ) -> AsyncIterator[str]:
        self.timing = StreamTiming()
        self.calls.append({"messages": messages, "images": len(images)})
        idx = min(len(self.calls) - 1, len(self.scripts) - 1)
        text = self.scripts[idx]
        if self.model == "demo" and text == DEMO_SCRIPT and images:
            # The size comes from the last image sent: the screenshot on the
            # demo's first turn, a zoom crop after an inspect, so the fallback
            # point is that image's centre rather than the screen's.
            text = _demo_script(images[-1])
        if self.first_token_s:
            await asyncio.sleep(self.first_token_s)
        self.timing.mark_headers()
        for i in range(0, len(text), self.chunk):
            if self.delay_s:
                await asyncio.sleep(self.delay_s)
            self.timing.mark_token()
            yield text[i : i + self.chunk]
        self.timing.mark_done()


def create(model: str, config: Any) -> FakeProvider:
    """`fake:demo` plays the first-run dry run. An offline benchmark can script
    replies without code: DRISHTI_FAKE_SCRIPT_FILE names a text file with one
    reply per turn, separated by a line `---` (the last reply repeats; read when
    the provider is created, so once per task), DRISHTI_FAKE_TTFT_MS simulates
    the model's time to first token and DRISHTI_FAKE_CHUNK_MS the gap between
    streamed chunks."""
    import os
    from pathlib import Path

    path = os.environ.get("DRISHTI_FAKE_SCRIPT_FILE")
    raw = ""
    if path:
        try:
            raw = Path(path).read_text(encoding="utf-8")
        except OSError as exc:
            raise ValueError(f"DRISHTI_FAKE_SCRIPT_FILE: cannot read {path} ({exc.strerror or exc})") from exc
        except UnicodeDecodeError as exc:
            raise ValueError(f"DRISHTI_FAKE_SCRIPT_FILE: {path} is not UTF-8 text") from exc
    script = [part.strip("\n") + "\n" for part in raw.split("\n---\n")] if raw.strip() else None
    return FakeProvider(
        model,
        SCRIPTS.get(model) or script,
        delay_s=float(os.environ.get("DRISHTI_FAKE_CHUNK_MS") or 0) / 1000,
        first_token_s=float(os.environ.get("DRISHTI_FAKE_TTFT_MS") or 0) / 1000,
    )
