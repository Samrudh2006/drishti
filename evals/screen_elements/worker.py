"""Detector worker: no ground truth, file paths, families, splits or screen IDs enter."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from wire import METHODS, decode_frame, decode_query

try:
    import resource
except ImportError:  # Windows: wall time is still available; don't omit child CPU silently.
    resource = None


def cpu_time() -> float | None:
    if resource is None:
        return None
    self_time = resource.getrusage(resource.RUSAGE_SELF)
    children = resource.getrusage(resource.RUSAGE_CHILDREN)
    return self_time.ru_utime + self_time.ru_stime + children.ru_utime + children.ru_stime


def clock() -> tuple[float, float | None]:
    return time.perf_counter(), cpu_time()


def elapsed(start: tuple[float, float | None]) -> tuple[float, float | None]:
    wall, cpu = clock()
    return (wall - start[0]) * 1000, None if cpu is None or start[1] is None else (cpu - start[1]) * 1000


def to_box(row: dict) -> tuple[int, int, int, int]:
    return row["x"], row["y"], row["x"] + row["w"], row["y"] + row["h"]


class Detector:
    def __init__(self, method: str):
        self.method = method
        self.rows = []
        self.candidates = []
        self.visual_model = None
        if method in {"tinyclip", "goclick"}:
            from onnx_models import GoClick, TinyClip

            model = TinyClip if method == "tinyclip" else GoClick
            self.visual_model = model(Path(os.environ["DRISHTI_VISION_ASSETS"]) / method)
        if method in {"ocr", "ocr-unicode", "contour-ocr", "ocr-refine", "menu-bands", "menu-match"}:
            from drishti.engine.live import resolve
            from drishti.structure import ocr

            binary = ocr.binary()
            if not binary:
                raise RuntimeError("Tesseract is not installed; this is not an OCR score")
            languages = subprocess.check_output([binary, "--list-langs"], text=True, timeout=10)
            self.language = "eng" if method in {"ocr", "ocr-refine", "menu-bands", "menu-match"} else "eng+hin+tel"
            if not set(self.language.split("+")) <= set(languages.splitlines()):
                raise RuntimeError("Tesseract language packs are missing")
            if method in {"ocr-unicode", "contour-ocr"}:
                from proposals import unicode_words

                resolve.words = unicode_words
            self.ocr = ocr
            self.without_roles = resolve._without_roles
            self.match_ax = resolve.match_ax

    def prepare(self, png: bytes, image) -> None:
        self.rows = []
        self.candidates = []
        self.image = image
        w, h = image.size
        if self.visual_model is not None:
            self.candidates = self.visual_model.prepare(image)
        elif self.method == "center":
            self.candidates = [(w // 2 - 60, h // 2 - 30, w // 2 + 60, h // 2 + 30)]
        elif self.method == "menu-match":
            from menu_bands import menu_bar, read_each_band, row_bands

            popup, popup_text = row_bands(image)
            bar, bar_text = menu_bar(image)
            # When a popup opens, do not decide that a partly overdrawn menubar item
            # is still the intended target. Evaluate the visible popup rows alone.
            self.candidates, labels = (popup, popup_text) if popup else (bar, bar_text)
            self.rows = read_each_band(image, self.candidates, labels, self.ocr)
        elif self.method == "menu-bands":
            from menu_bands import row_bands
            from proposals import region_rows

            self.candidates, crops = row_bands(image)
            mapping = dict(zip(crops, self.candidates))
            self.rows = region_rows(image, crops, self.ocr, self.language)
            for row in self.rows:
                row["box"] = mapping[row["box"]]
        elif self.method in {"ocr", "ocr-unicode", "contour-ocr", "ocr-refine"}:
            if self.method == "contour-ocr":
                from proposals import proposals, region_rows

                self.candidates = proposals(image)
                self.rows = region_rows(image, self.candidates, self.ocr, self.language)
                return
            # Same reader, row shape and matching order as LiveResolver._picture_rows/find.
            try:
                elements = self.ocr.read_frame(png, lang=self.language)
            except self.ocr.OcrUnavailable:
                return  # Known executable and language; production abstains if unreadable.
            for element in elements:
                rect = element.rect
                if rect is None or rect.width <= 0 or rect.height <= 0:
                    continue
                x, y = max(0, int(rect.x)), max(0, int(rect.y))
                x2, y2 = min(w, int(rect.x + rect.width)), min(h, int(rect.y + rect.height))
                if x < x2 and y < y2:
                    self.rows.append(
                        {"role": "AXStaticText", "title": element.name, "x": x, "y": y, "w": x2 - x, "h": y2 - y}
                    )
            self.candidates = [to_box(r) for r in self.rows]

    def locate(self, query: str):
        if self.visual_model is not None:
            picked = self.visual_model.locate(query)
            if self.method == "goclick":
                self.candidates = [] if picked is None else [picked]
            return picked
        if self.method in {"contour-ocr", "menu-bands"}:
            from proposals import crop_choice

            return crop_choice(query, self.rows, self.candidates)
        if self.method in {"ocr", "ocr-unicode", "ocr-refine", "menu-match"} and self.rows:
            matched = self.match_ax(query, self.rows) or self.match_ax(self.without_roles(query), self.rows)
            picked = to_box(matched[0]) if matched else None
            if self.method == "ocr-refine":
                from proposals import refine_glyph

                self.candidates = [to_box(r) for r in self.rows]
                if picked is not None:
                    refined = refine_glyph(self.image, picked)
                    if refined is not None:
                        self.candidates.append(refined)
                        return refined
            return picked
        if self.method == "center":
            return self.candidates[0]
        return None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("method", choices=METHODS)
    args = parser.parse_args()
    detector = Detector(args.method)
    prepared = False
    for line in sys.stdin:
        packet = json.loads(line)
        if not isinstance(packet, dict):
            raise ValueError("invalid detector packet")
        if "image" in packet:
            start = clock()
            png, decoded = decode_frame(packet)
            detector.prepare(png, decoded)
            prepared = True
            wall, cpu = elapsed(start)
            result = {"screen_ms": wall, "screen_cpu_ms": cpu}
        else:
            query = decode_query(packet)
            if not prepared:
                raise ValueError("detector query without pixels")
            start = clock()
            selected = detector.locate(query)
            wall, cpu = elapsed(start)
            result = {"candidates": detector.candidates, "selected": selected, "match_ms": wall, "match_cpu_ms": cpu}
            if args.method == "goclick":
                result["decode_score"] = detector.visual_model.last_score
        print(json.dumps(result, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    main()
