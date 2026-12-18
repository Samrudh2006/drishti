"""What one captured frame costs after the operating system hands it over.

The call that takes the pixels off the screen belongs to Windows and cannot be
measured here. Everything after it can: the raw copy, the cap to the size the
model sees, the change gate's thumbnail, and the JPEG the model is sent. Those
four are the same code on every platform, and on a 4K display they are the
difference between a capture thread that keeps up and one that does not.

    python scripts/bench_capture.py
    python scripts/bench_capture.py --sizes 1920x1080,3840x2160 --repeat 30

Each number is the median of `--repeat` runs, in milliseconds, on a frame built
to look like a screen: flat background, rows of text-sized marks, and a few bars.
"""

from __future__ import annotations

import argparse
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PIL import Image

from drishti.capture.gate import downscale, encode_jpeg, fit_size, thumbnail

MAX_EDGE = 1280
JPEG_QUALITY = 70


def screen_frame(width: int, height: int) -> Image.Image:
    """A frame with the shape of a screen: flat ground, text-like marks, bars."""
    img = Image.new("RGB", (width, height), (245, 245, 247))
    px = img.load()
    step = max(1, width // 60)
    for y in range(0, height, 7):
        for x in range(0, width, step):
            value = 30 + ((x * 7 + y * 13) % 200)
            for dx in range(min(step, width - x)):
                px[x + dx, y] = (value, value, value)
    for bar in range(6):
        top = bar * (height // 8)
        img.paste((30 + bar * 30, 90, 140), (0, top, width, top + 12))
    return img


def median_ms(fn, repeat: int) -> float:
    times = []
    for _ in range(repeat):
        started = time.perf_counter()
        fn()
        times.append((time.perf_counter() - started) * 1000.0)
    return statistics.median(times)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sizes", default="1920x1080,2560x1440,3840x2160")
    parser.add_argument("--repeat", type=int, default=15)
    args = parser.parse_args()

    print(f"cap {MAX_EDGE} px on the long edge, jpeg q{JPEG_QUALITY}, median of {args.repeat}")
    print(f"{'display':>12} {'-> frame':>12} {'cap':>7} {'gate':>7} {'jpeg':>7} {'total':>7} {'bytes':>8}")
    for size in args.sizes.split(","):
        width, height = (int(part) for part in size.strip().lower().split("x"))
        frame = screen_frame(width, height)
        capped = fit_size(width, height, MAX_EDGE)
        cap_ms = median_ms(lambda: downscale(frame, MAX_EDGE), args.repeat)
        small = downscale(frame, MAX_EDGE)
        gate_ms = median_ms(lambda: thumbnail(small), args.repeat)
        jpeg_ms = median_ms(lambda: encode_jpeg(small, JPEG_QUALITY), args.repeat)
        payload = len(encode_jpeg(small, JPEG_QUALITY))

        def whole() -> None:
            capped_frame = downscale(frame, MAX_EDGE)
            thumbnail(capped_frame)
            encode_jpeg(capped_frame, JPEG_QUALITY)

        total = median_ms(whole, args.repeat)
        print(
            f"{size:>12} {str(capped[0]) + 'x' + str(capped[1]):>12} {cap_ms:>7.2f} {gate_ms:>7.2f}"
            f" {jpeg_ms:>7.2f} {total:>7.2f} {payload // 1024:>7}K"
        )
    print("\ncolumns: cap = downscale to the model's size, gate = the change thumbnail,")
    print("jpeg = the encoded frame, total = the three in one pass (what a kept frame costs).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
