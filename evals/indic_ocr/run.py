"""Read the frozen Indic screens and count what the product can actually find.

    python evals/indic_ocr/run.py                  # every track, every configuration
    python evals/indic_ocr/run.py --track te --json out.json
    python evals/indic_ocr/run.py --render         # re-render the frames first (GTK + Xvfb)

Three things are counted per control name, and they are three different failures:

    read      the label's own words came out of the reader at all
    matched   the resolver's matcher picked the row whose box is inside that control
    wrong     it picked some other row - the case that presses the wrong button

`declined` is the reader refusing the frame (the confidence floor), which is an honest
miss and not a wrong answer. A name that was never read can never be matched, so read is
the ceiling on matched, and the split says which half of the problem a fix is in.

The configurations are the ones that matter to the decision:

    before        the system's tessdata, `-l eng`: what shipped tonight
    after         the packs this build carries, read in the language asked for
    after-english the packs this build carries, `-l eng`: the English track under the new
                  build, which answers "did bundling cost English anything"

Rendering needs GTK 3 and a display; reading needs tesseract and the fonts. The frames are
committed, so a normal run needs neither GTK nor a display.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(HERE))

import corpus  # noqa: E402

from drishti.engine.live.resolve import match_ax, words as tokens  # noqa: E402
from drishti.structure import ocr  # noqa: E402

FRAMES = HERE / "frames"


def render(force: bool = False) -> None:
    """Draw every screen with GTK and keep the picture and its truth beside it."""
    FRAMES.mkdir(exist_ok=True)
    for track in corpus.TRACKS:
        for case in [case for size in corpus.SIZES for case in corpus.cases(track, size)]:
            png = FRAMES / f"{case['name']}.png"
            truth = FRAMES / f"{case['name']}.json"
            if png.is_file() and truth.is_file() and not force:
                continue
            case_file = FRAMES / f"{case['name']}.case.json"
            case_file.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
            # The fixture runs on the system Python: PyGObject is the desktop's, and the
            # product's own interpreter is a different one. DRISHTI_EVAL_PYTHON names it
            # when `python3` is not the one with `gi`.
            python = os.environ.get("DRISHTI_EVAL_PYTHON") or shutil.which("python3") or sys.executable
            subprocess.run(
                ["xvfb-run", "-a", "-s", "-screen 0 1280x800x24", python, str(HERE / "fixture.py"),
                 str(case_file), str(png), str(truth)],
                check=True,
            )
            case_file.unlink()


def as_the_product_sends_it(image: bytes) -> bytes:
    """The frame as a JPEG at the quality the capturer uses: what the reader really gets.

    A PNG of a window is the easy version of this problem. The product encodes every frame
    at quality 70 before anything reads it (`capture/gate.JPEG_QUALITY`), and compression
    around thin strokes is exactly where a Telugu or Devanagari glyph loses its shape.
    """
    from io import BytesIO

    from PIL import Image

    with Image.open(BytesIO(image)) as opened:
        buffer = BytesIO()
        opened.convert("RGB").save(buffer, format="JPEG", quality=70, optimize=False)
        return buffer.getvalue()


def rows_for(image: bytes, *, lang: str = "", requested: str = "", system: bool = False) -> tuple[list[dict], str, float]:
    """The picture read as the resolver reads it: rows in the matcher's own shape."""
    saved = ocr.packs_dir
    if system:
        ocr.packs_dir = lambda: None  # type: ignore[assignment]
    started = time.perf_counter()
    try:
        try:
            elements = ocr.read_frame(image, lang=lang, requested=requested)
            note = ""
        except ocr.OcrUnavailable as exc:
            elements, note = [], exc.sentence
    finally:
        ocr.packs_dir = saved  # type: ignore[assignment]
    elapsed = (time.perf_counter() - started) * 1000.0
    rows = []
    for element in elements:
        rect = element.rect
        if rect is None or rect.width <= 0 or rect.height <= 0:
            continue
        rows.append({"role": "AXStaticText", "title": element.name, "x": rect.x, "y": rect.y,
                     "w": rect.width, "h": rect.height})
    return rows, note, elapsed


def inside(box: dict, control: dict) -> bool:
    cx, cy = box["x"] + box["w"] // 2, box["y"] + box["h"] // 2
    return control["x"] <= cx < control["x"] + control["w"] and control["y"] <= cy < control["y"] + control["h"]


def was_read(label: str, rows: list[dict]) -> bool:
    """Every word of the name is in one row: that row is the label, read."""
    wanted = set(tokens(label))
    return any(wanted <= set(tokens(row["title"])) for row in rows)


def measure(track: str, configuration: str, font_pt: int = 15) -> dict:
    lang, requested, system = {
        "before": ("eng", "", True),
        "after": ("", track.split("-")[0] if track != "en" else "en", False),
        "after-english": ("eng", "", False),
    }[configuration]
    if track == "en" and configuration == "after":
        # An English screen read by a copy that is set up for Telugu, which is the case a
        # Telugu speaker actually meets: the packs must not cost them English.
        requested = "te"

    totals = {"proposed": 0, "read": 0, "matched": 0, "wrong": 0}
    declined, times = 0, []
    misses: list[dict] = []
    for case in corpus.cases(track, font_pt):
        truth = json.loads((FRAMES / f"{case['name']}.json").read_text(encoding="utf-8"))
        image = (FRAMES / f"{case['name']}.png").read_bytes()
        rows, note, elapsed = rows_for(as_the_product_sends_it(image), lang=lang, requested=requested, system=system)
        times.append(elapsed)
        if note:
            declined += 1
        for control in truth["controls"]:
            totals["proposed"] += 1
            read = was_read(control["label"], rows)
            totals["read"] += int(read)
            found = match_ax(control["label"], rows)
            if found and inside(found[0], control):
                totals["matched"] += 1
            elif found:
                totals["wrong"] += 1
                misses.append({"screen": case["name"], "label": control["label"], "picked": found[0]["title"]})
            elif not read:
                misses.append({"screen": case["name"], "label": control["label"], "picked": ""})
    totals["declined"] = declined
    totals["ms"] = round(statistics.mean(times)) if times else 0
    totals["misses"] = misses
    return totals


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--track", action="append", choices=list(corpus.TRACKS), help="one or more tracks")
    parser.add_argument("--size", type=int, action="append", choices=list(corpus.SIZES), help="label size in points")
    parser.add_argument("--configuration", action="append", help="before, after, after-english")
    parser.add_argument("--render", action="store_true", help="re-render the frames first")
    parser.add_argument("--json", default="", help="write the full result here")
    args = parser.parse_args()

    if args.render or not FRAMES.is_dir():
        render(force=args.render)

    tracks = args.track or list(corpus.TRACKS)
    sizes = args.size or list(corpus.SIZES)
    configurations = args.configuration or ["before", "after", "after-english"]
    result: dict[str, dict] = {}
    print(f"{'track':7} {'size':>5} {'configuration':14} {'read':>10} {'matched':>10} {'wrong':>6} {'declined':>9} {'ms':>6}")
    for track in tracks:
        for size in sizes:
            for configuration in configurations:
                counts = measure(track, configuration, size)
                result[f"{track}/{size}pt/{configuration}"] = counts
                print(
                    f"{track:7} {size:>4}pt {configuration:14} {counts['read']:>4}/{counts['proposed']:<5} "
                    f"{counts['matched']:>4}/{counts['proposed']:<5} {counts['wrong']:>6} "
                    f"{counts['declined']:>9} {counts['ms']:>6}"
                )
    if args.json:
        Path(args.json).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
