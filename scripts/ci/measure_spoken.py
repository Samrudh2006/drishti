"""The time a person actually waits: speech end to the first line the client carries out.

`scripts/ci/measure_latency.py` measures the parts that need no model and no
speech: a click, a type line, capture to plan. This measures the whole wait a
spoken request costs, with the recogniser and the model in it, and reports one
line per segment so a slow number says which segment was slow.

The definition is in `drishti/spoken.py` and printed by `--definition`. In short:
from the moment the recogniser says the utterance is over, as the client stamps it,
to the moment the client begins to carry out the first command the brain sent.

What runs here, per turn:

  * the real brain server (`drishti.server.serve`) on a loopback port;
  * the repo's own conforming client (`drishti.harness`), which streams a frame,
    answers a line the way a client does, and stamps when it began;
  * the real recogniser for the style (`--stt-en`, `--stt-te`), reading a WAV;
  * the real provider for the planned lane (`--provider`), which must be a local
    server this machine can reach: nothing here starts one for you;
  * the session's own spoken-turn clock, read back from `--out` as JSONL.

    python scripts/ci/measure_spoken.py --audio /path/to/clips --out spoken.jsonl
    python scripts/ci/measure_spoken.py --audio /path/to/clips --provider llamacpp: \
        --base-url http://127.0.0.1:8080/v1 --lane planned --runs 10

The clips are one folder per spoken style (`english/`, `tenglish/`, `telugu/`), each
holding WAV files. The style names the recogniser it is measured with and is copied
into every record, so a reader knows which of the three a number came from.

Nothing is estimated and nothing is filled in. A turn that reached no action, or
stopped for a confirmation, is counted as refused with its reason and is not in the
percentiles. A lane that cannot run exits non-zero with the reason instead of
printing a number.
"""

from __future__ import annotations

import argparse
import array
import asyncio
import json
import math
import os
import sys
import tempfile
import time
import wave
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

STYLES = ("english", "tenglish", "telugu")
WIRE_RATE = 24_000  # what the client's microphone path sends, and what the brain resamples from
HEADER = __import__("struct").Struct(">BdI")
AUDIO_KIND = 2


def definition() -> str:
    from drishti import spoken

    lines = ["speech end -> the first line the client carries out", ""]
    for name in spoken.SEGMENTS:
        start, end = spoken.SPANS[name]
        lines.append(f"  {name:<12} {start} -> {end}")
    lines.append(f"  {'total':<12} heard_end -> executed")
    lines.append("")
    lines.append("A turn that stopped to ask is refused from that table, and the ask has its own row:")
    for name in spoken.ASK_SPANS:
        start, end = spoken.ASK_SPANS[name]
        lines.append(f"  {name:<12} {start} -> {end}")
    lines.append(f"  {'after_yes':<12} answered -> executed   what the yes cost the product")
    return "\n".join(lines)


def wav_pcm(path: Path) -> tuple[bytes, int]:
    """The clip's PCM as 16-bit mono, and the rate it was read at."""
    with wave.open(str(path), "rb") as fh:
        rate = fh.getframerate()
        channels = fh.getnchannels()
        width = fh.getsampwidth()
        raw = fh.readframes(fh.getnframes())
    if width != 2:
        raise SystemExit(f"{path}: only 16-bit WAV is read here (this one is {width * 8}-bit)")
    if channels > 1:
        samples = array.array("h")
        samples.frombytes(raw)
        mono = array.array("h", samples[0::channels])
        raw = mono.tobytes()
    return raw, rate


def to_wire(pcm: bytes, rate: int) -> bytes:
    """The clip at the rate the client's microphone sends, so the brain does the same work."""
    if rate == WIRE_RATE:
        return pcm
    from drishti.audio.sources import resample

    return resample(pcm, rate, WIRE_RATE)


async def one_turn(url: str, pcm: bytes, *, style: str, timeout: float, mode: str) -> dict[str, Any]:
    """One spoken request, through the real server and a real client."""
    from drishti.harness import Harness, jpeg_bytes

    harness = Harness(url, mode=mode)
    await harness.open()
    try:
        for shade in (200, 190, 180):
            await harness.frame(jpeg_bytes(shade))
            await asyncio.sleep(0.02)
        # The audio the microphone would have streamed while the person spoke, then the
        # release. `speech_end` is the moment the utterance ended, stamped here exactly as
        # the shipped client stamps it - the clock the brain times the turn from.
        await harness.audio(to_wire(pcm, 16000))
        await harness.audio_end(speech_end=time.time())
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            await harness.pump(seconds=min(1.0, max(0.05, deadline - time.monotonic())))
            if harness.result.commands:
                break
            if harness.result.errors:
                break
        return {"commands": list(harness.result.commands), "errors": list(harness.result.errors),
                "said": list(harness.result.said), "style": style}
    finally:
        await harness.close()


async def measure(args: argparse.Namespace) -> int:
    from drishti import spoken
    from drishti.config import Config
    from drishti.server import serve

    audio = Path(args.audio)
    missing = [style for style in STYLES if not (audio / style).is_dir()]
    if missing:
        print(f"no clips for {', '.join(missing)} under {audio}: one folder per spoken style is required")
        return 2

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("", encoding="utf-8")
    os.environ[spoken.LOG_ENV] = str(out)
    os.environ["DRISHTI_TIMING"] = "1"

    cfg = Config()
    cfg.provider = args.provider
    cfg.log_sessions = False
    port = args.port
    server = asyncio.create_task(serve("127.0.0.1", port, cfg))
    await asyncio.sleep(1.0)
    url = f"ws://127.0.0.1:{port}"
    ran: list[dict[str, Any]] = []
    try:
        for style in STYLES:
            # One log per style, so a record cannot be attributed to the wrong one: the
            # session reads this path when it is made, and every turn makes a session.
            os.environ[spoken.LOG_ENV] = str(out.with_name(f"{out.name}.{style}"))
            clips = sorted((audio / style).glob("*.wav"))[: args.runs]
            if not clips:
                print(f"{style}: no clips")
                continue
            for clip in clips:
                pcm, rate = wav_pcm(clip)
                outcome = await one_turn(url, pcm, style=style, timeout=args.timeout, mode=args.mode)
                ran.append({"clip": str(clip), **outcome})
                print(f"{style:<9} {clip.name:<28} {len(outcome['commands'])} command(s), "
                      f"{len(outcome['errors'])} error(s)")
    finally:
        server.cancel()
        with __import__("contextlib").suppress(BaseException):
            await server

    turns: list[spoken.Turn] = []
    for style in STYLES:
        part = out.with_name(f"{out.name}.{style}")
        if part.exists():
            for turn in spoken.load(part):
                turn.style = style
                turns.append(turn)
            part.unlink()
    out.write_text("".join(json.dumps(t.record(), ensure_ascii=False) + "\n" for t in turns), encoding="utf-8")
    lane = [t for t in turns if t.lane == args.lane]
    others = [t for t in turns if t.lane and t.lane != args.lane]
    bad = spoken.problems(lane)
    print()
    for style in STYLES:
        rows = [t for t in lane if t.style == style and not t.problem()]
        if not rows:
            print(f"{style}: no publishable turn")
            continue
        print(f"{style} ({len(rows)} turns)")
        print(spoken.table(spoken.summary(rows)))
        print()
    if bad:
        print(f"refused, and why ({len(bad)}):")
        for reason in bad:
            print(f"  {reason}")
    if any(turn.confirmation() is not None for turn in lane):
        # A turn that asked is refused for the average above. These are the numbers it
        # is refused for, and the one that says what a yes cost the product.
        print()
        print(spoken.ask_table(lane))
    if others:
        print(f"{len(others)} turn(s) took the other lane and are not in this table")
    if not lane:
        print(f"no turn reached the clock on the {args.lane} lane: it did not run here")
        return 1
    return 0 if not bad else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--audio", default="", help="folder with one subfolder per spoken style")
    parser.add_argument("--out", default="spoken.jsonl", help="where the turn records are written")
    parser.add_argument("--provider", default="fake:demo", help="the planner's provider spec (planned lane)")
    parser.add_argument("--lane", default="planned", choices=("planned", "instant"))
    parser.add_argument("--mode", default="dry-run", choices=("dry-run", "background", "guide", "drive"))
    parser.add_argument("--runs", type=int, default=10, help="turns per spoken style")
    parser.add_argument("--timeout", type=float, default=60.0, help="seconds one turn may take")
    parser.add_argument("--port", type=int, default=8791)
    parser.add_argument("--definition", action="store_true", help="print what is measured and stop")
    args = parser.parse_args(argv)
    if args.definition:
        print(definition())
        return 0
    if not args.audio:
        parser.error("--audio is required (or --definition)")
    return asyncio.run(measure(args))


if __name__ == "__main__":
    raise SystemExit(main())
