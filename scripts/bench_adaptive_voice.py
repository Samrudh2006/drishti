"""Dry-run regression benchmark: actual audio end, STT, and one Groq plan.

Provide a private credential from the vault through GROQ_API_KEY. Uses the
account's free allocation; don't run this against a paid organization. No
screenshots or microphone output from a real device are used.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import tempfile
import time
import wave
from io import BytesIO
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont
from websockets.asyncio.server import serve

from drishti.config import Config
from drishti.engine.brain_budget import GIB, probe
from drishti.engine.role_brains import RoleChains, configured_chains
from drishti.harness import Harness
from drishti.server import Hub


class TimedChains(RoleChains):
    finished = False
    events: list[dict[str, Any]]

    async def answer(self, role: str, messages: Any, check: Any, log: Any, **kwargs: Any) -> Any:
        def events(kind: str, **data: Any) -> None:
            log(kind, **data)
            self.events.append({"kind": kind, **data})

        try:
            return await super().answer(role, messages, check, events, **kwargs)
        finally:
            self.finished = True


def fixture() -> bytes:
    im = Image.new("RGB", (640, 360), "white")
    draw = ImageDraw.Draw(im)
    font = ImageFont.truetype("DejaVuSans-Bold.ttf", 36)
    for x, text in ((85, "Save"), (345, "Cancel")):
        draw.rounded_rectangle((x, 120, x + 210, 220), radius=16, fill="#eeeeee", outline="#303030", width=3)
        draw.text((x + 36, 145), text, fill="black", font=font)
    buf = BytesIO()
    im.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


async def bench(wav: Path, trials: int, stt_spec: str) -> None:
    key = os.environ.get("GROQ_API_KEY")
    if not key:
        raise SystemExit("GROQ_API_KEY not configured from the Vault")
    with wave.open(str(wav)) as source:
        if (source.getframerate(), source.getnchannels(), source.getsampwidth()) != (24000, 1, 2):
            raise SystemExit("Expected mono 24 kHz PCM16 WAV")
        pcm = source.readframes(source.getnframes())
    hardware = probe()
    print(
        json.dumps(
            {
                "ram_gib": round(hardware.total / GIB, 2),
                "available_gib": round(hardware.available / GIB, 2),
                "gpu": hardware.gpu,
                "free_vram": hardware.vram,
                "stt": stt_spec,
                "trials": trials,
            }
        ),
        flush=True,
    )
    chains = TimedChains(configured_chains(groq=key).rungs)
    # Transport warm-up is separate from the timed release. Neither probe
    # generates model tokens. The STT backend currently owns a separate pool.
    await chains.prewarm(lambda event, **fields: print(event, json.dumps(fields), flush=True))
    if stt_spec.startswith("groq:"):
        from drishti.engine.provider._http import client

        url = "https://api.groq.com/openai/v1"
        start = time.monotonic()
        result = await client(url).get(f"{url}/models", timeout=3)
        print(
            "stt_warmup",
            json.dumps({"ms": round((time.monotonic() - start) * 1000), "http": result.status_code}),
            flush=True,
        )
    image = fixture()
    try:
        with tempfile.TemporaryDirectory(prefix="drishti-adaptive-bench-") as tmp:
            cfg = Config(
                provider="roles:adaptive",
                decider="local",
                stt=stt_spec,
                data_dir=tmp,
                runs_dir=tmp,
                log_sessions=True,
                max_turns=1,
                max_seconds=18,
            )
            cfg.base_urls["groq"] = "https://api.groq.com/openai/v1"
            cfg.adaptive_chains = chains
            hub = Hub(cfg)
            async with serve(hub.websocket, "127.0.0.1", 0, max_size=8 << 20, origins=[None]) as server:
                url = f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}/v1/session"
                for trial in range(1, trials + 1):
                    chains.events = []
                    chains.finished = False
                    harness = Harness(url, mode="dry-run")
                    await harness.open()
                    try:
                        await harness.frame(image)
                        await harness.audio(pcm)
                        release = time.monotonic()
                        await harness.audio_end()
                        await harness.pump(seconds=16, stop_when=lambda r: bool(r.errors or r.said))
                        elapsed = round((time.monotonic() - release) * 1000)
                        print(
                            "trial",
                            json.dumps(
                                {
                                    "trial": trial,
                                    "client_wait_ms": elapsed,
                                    "read_both_buttons": any(
                                        "save" in line.lower() and "cancel" in line.lower()
                                        for line in harness.result.said
                                    ),
                                    "transcribed_task_seen": bool(harness.result.tasks),
                                    "errors": harness.result.errors,
                                    "rungs": chains.events,
                                }
                            ),
                            flush=True,
                        )
                    finally:
                        await harness.close()
                    if any(row.get("reason") in ("quota", "quota_cooldown") for row in chains.events):
                        break  # don't keep hitting a rate limit
    finally:
        await chains.aclose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("wav", type=Path)
    parser.add_argument("--trials", type=int, default=3, choices=range(1, 6))
    parser.add_argument("--stt", default="groq:whisper-large-v3-turbo")
    args = parser.parse_args()
    asyncio.run(bench(args.wav, args.trials, args.stt))
