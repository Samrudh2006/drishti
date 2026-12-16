"""How fast the brain can take frames, measured here rather than claimed.

    python scripts/bench_frames.py --frames 200 --size 1920x1080
"""

from __future__ import annotations

import argparse
import sys
import time
from io import BytesIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PIL import Image

from vendored.capture.ring import FrameRing
from drishti.engine.types import Frame


def make_jpeg(width: int, height: int, shade: int) -> bytes:
    buffer = BytesIO()
    image = Image.new("RGB", (width, height), (shade, shade, shade))
    image.save(buffer, format="JPEG", quality=70)
    return buffer.getvalue()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--frames", type=int, default=200)
    parser.add_argument("--size", default="1920x1080")
    args = parser.parse_args()
    width, height = (int(part) for part in args.size.lower().split("x"))

    payloads = [make_jpeg(width, height, (index * 3) % 250) for index in range(8)]
    ring = FrameRing(size=8)
    started = time.perf_counter()
    for index in range(args.frames):
        payload = payloads[index % len(payloads)]
        ring.push(
            Frame(payload, width, height, time.monotonic(), changed=(ring.newest() is None or ring.newest().jpeg != payload), meta={})
        )
    elapsed = time.perf_counter() - started
    per_frame = elapsed / args.frames * 1000.0
    print(f"{args.size}: {args.frames} frames in {elapsed*1000:.0f} ms")
    print(f"  {per_frame:.3f} ms per frame -> {1000.0/per_frame:.0f} frames/s of ring capacity")
    print(f"  payload {len(payloads[0])/1024:.0f} KB/frame, ring holds {len(ring.latest(99))} frames")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
