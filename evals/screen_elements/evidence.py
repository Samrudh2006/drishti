"""Render screenshot evidence from a saved evaluation without re-running inference."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("results", type=Path)
    parser.add_argument("detector")
    parser.add_argument("screen")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    root = args.dataset
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    (screen,) = (s for s in manifest["screens"] if s["id"] == args.screen)
    results = json.loads(args.results.read_text(encoding="utf-8"))
    cases = [r for r in results["methods"][args.detector]["examples"] if r["screen"] == args.screen]
    if not cases:
        raise ValueError("screen not present in this saved evaluation")
    snap = Image.open(root / screen["image"]).convert("RGB")
    multiplier = 2 if snap.width < 400 else 1
    w, h = (d * multiplier for d in snap.size)
    snap = snap.resize((w, h), Image.Resampling.NEAREST)
    img = Image.new("RGB", (max(660, w), h + 86), "#101826")
    img.paste(snap, (0, 86))
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=17)
    small = ImageFont.load_default(size=14)
    teal, blue, red = "#008d69", "#365bfb", "#ce3044"
    draw.text((14, 10), f"{args.screen} | {args.detector}", font=font, fill="white")
    draw.text((14, 37), "Green: selected control | Blue: proposal only", font=small, fill="#bde8fa")
    draw.text((14, 61), "Red corner marks: target it did not select", font=small, fill="#fbbbc2")

    def coords(b):
        return tuple(c * multiplier + (86 if i % 2 else 0) for i, c in enumerate(b))

    chosen = {tuple(r["selected"]) for r in cases if r["outcome"] == "strict_top1"}
    proposed = {tuple(c) for r in cases for c in r["candidates"]}
    missed = {tuple(r["truth"]) for r in cases if r["kind"] == "present" and not r["safe_center"]}
    for b in sorted(proposed - chosen):
        draw.rectangle(coords(b), outline=blue, width=2)
    for b in sorted(chosen):
        draw.rectangle(coords(b), outline=teal, width=4)
    for b in sorted(missed):
        x1, y1, x2, y2 = coords(b)
        for x, y, dx, dy in ((x1, y1, 1, 1), (x1, y2, 1, -1), (x2, y1, -1, 1), (x2, y2, -1, -1)):
            draw.line((x, y + 7 * dy, x, y, x + 7 * dx, y), fill=red, width=3)
    img.save(args.output)


if __name__ == "__main__":
    main()
