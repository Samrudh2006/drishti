"""Detector worker: no ground truth, file paths, families, splits or screen IDs enter."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from indic import candidate_source, indic_query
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


INDIC_EXPERIMENTS = {"indic-crop", "indic-crop-safe", "indic-fallback"}
OCR_MODES = {
    "ocr",
    "ocr-unicode",
    "contour-ocr",
    "ocr-refine",
    "menu-bands",
    "menu-match",
    "ocr-en-unicode",
} | INDIC_EXPERIMENTS
TRACE_MODES = {"ocr", "ocr-unicode", "ocr-en-unicode", "contour-ocr"} | INDIC_EXPERIMENTS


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
        if method in OCR_MODES:
            from drishti.engine.live import resolve
            from drishti.structure import ocr

            binary = ocr.binary()
            if not binary:
                raise RuntimeError("Tesseract is not installed; this is not an OCR score")
            languages = subprocess.check_output([binary, "--list-langs"], text=True, timeout=10)
            self.language = (
                "eng"
                if method in {"ocr", "ocr-refine", "menu-bands", "menu-match", "ocr-en-unicode"}
                else "eng+hin+tel"
            )
            if not set(self.language.split("+")) <= set(languages.splitlines()):
                raise RuntimeError("Tesseract language packs are missing")
            if method in {"ocr-unicode", "contour-ocr", "ocr-en-unicode"} | INDIC_EXPERIMENTS:
                from proposals import unicode_words

                resolve.words = unicode_words
            self.ocr = ocr
            self.without_roles = resolve._without_roles
            self.match_ax = resolve.match_ax

    def read_ocr(self, png, language):
        # Same reader and box/row mapping as LiveResolver._picture_rows.
        try:
            elements = self.ocr.read_frame(png, lang=language)
        except self.ocr.OcrUnavailable:
            return []
        w, h = self.image.size
        rows = []
        for element in elements:
            rect = element.rect
            if rect is None or rect.width <= 0 or rect.height <= 0:
                continue
            x, y = max(0, int(rect.x)), max(0, int(rect.y))
            x2, y2 = min(w, int(rect.x + rect.width)), min(h, int(rect.y + rect.height))
            if x < x2 and y < y2:
                rows.append({"role": "AXStaticText", "title": element.name, "x": x, "y": y, "w": x2 - x, "h": y2 - y})
        return rows

    def cached(self, key, factory):
        if key not in self.cache:
            started = time.perf_counter()
            rows, boxes = factory()
            self.cache[key] = (rows, boxes, (time.perf_counter() - started) * 1000)
        self.rows, self.candidates, took = self.cache[key]
        self.cold_query_ms += took

    def use_full_frame(self, key, language):
        def produce():
            rows = self.read_ocr(self.png, language)
            return rows, [to_box(r) for r in rows]

        self.cached(key, produce)

    def indic_locate(self, query):
        from proposals import crop_choice, proposals, region_rows, unicode_words

        self.cold_query_ms = 0.0
        self.guard_reason = None
        if not indic_query(query):
            self.route = "english"
            self.use_full_frame("eng", "eng")
            m = self.match_ax(query, self.rows) or self.match_ax(self.without_roles(query), self.rows)
            return to_box(m[0]) if m else None
        if self.method == "indic-fallback":
            self.route = "indic-primary"
            self.use_full_frame("full-indic", self.language)
            wanted = unicode_words(query)
            hits = [row for row in self.rows if wanted and unicode_words(row["title"]) == wanted]
            if len(hits) == 1:
                return to_box(hits[0])

        self.route = "indic-crop"

        def produce():
            boxes = proposals(self.image)
            return region_rows(self.image, boxes, self.ocr, self.language), boxes

        self.cached("indic-crop", produce)
        picked = crop_choice(query, self.rows, self.candidates)
        if self.method == "indic-crop-safe":
            from indic import guarded_pick

            started = time.perf_counter()
            picked, self.guard_reason = guarded_pick(self.image, query, picked, self.candidates)
            self.cold_query_ms += (time.perf_counter() - started) * 1000
        return picked

    def prepare(self, png: bytes, image) -> None:
        self.rows = []
        self.candidates = []
        self.image = image
        self.png = png
        self.cache = {}
        self.route = None
        self.cold_query_ms = None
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
        elif self.method in {"ocr", "ocr-unicode", "contour-ocr", "ocr-refine", "ocr-en-unicode"}:
            if self.method == "contour-ocr":
                from proposals import proposals, region_rows

                self.candidates = proposals(image)
                self.rows = region_rows(image, self.candidates, self.ocr, self.language)
                return
            self.rows = self.read_ocr(png, self.language)
            self.candidates = [to_box(r) for r in self.rows]

    def locate(self, query: str):
        if self.method in INDIC_EXPERIMENTS:
            return self.indic_locate(query)
        if self.visual_model is not None:
            picked = self.visual_model.locate(query)
            if self.method == "goclick":
                self.candidates = [] if picked is None else [picked]
            return picked
        if self.method in {"contour-ocr", "menu-bands"}:
            from proposals import crop_choice

            return crop_choice(query, self.rows, self.candidates)
        if self.method in {"ocr", "ocr-unicode", "ocr-refine", "menu-match", "ocr-en-unicode"} and self.rows:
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
            if args.method in TRACE_MODES:
                result["recognized"] = [
                    {"box": r["box"] if "box" in r else to_box(r), "text": r["title"][:240]} for r in detector.rows
                ]
                result["candidate_source"] = candidate_source(args.method, detector.route)
                result["route"] = detector.route
                result["cold_query_ms"] = detector.cold_query_ms
                result["guard_reason"] = getattr(detector, "guard_reason", None)
            if args.method == "goclick":
                result["decode_score"] = detector.visual_model.last_score
        print(json.dumps(result, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    main()
