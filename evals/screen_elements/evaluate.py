"""Score screen-element detectors on a frozen, family-disjoint screenshot split."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import statistics
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

from PIL import Image
from indic import indic_query, miss_stage
from wire import METHODS, Box, box, frame_packet, milliseconds, validate_result

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
KINDS = {"present", "absent", "ambiguous", "disabled", "unidentifiable"}


def load_dataset(root: Path, split: str, expected: str | None) -> tuple[str, list[dict]]:
    manifest = (root / "manifest.json").read_bytes()
    manifest_sha = hashlib.sha256(manifest).hexdigest()
    if split == "test" and expected is None:
        raise ValueError("test scoring requires an explicit --expected-manifest hash")
    if expected is not None and manifest_sha != expected:
        raise ValueError("benchmark manifest does not match requested freeze")
    dataset = json.loads(manifest)
    if dataset["schema"] != 1 or not (root / "DATA-LICENSES.md").is_file():
        raise ValueError("unversioned or unlicensed corpus")
    families = defaultdict(set)
    images = set()
    decoded_pixels = set()
    ids = set()
    for screen in dataset["screens"]:
        if screen["split"] not in {"train", "dev", "test"} or screen["surface"] not in {"native", "canvas"}:
            raise ValueError("invalid split or surface")
        families[screen["family"]].add(screen["split"])
        if screen["sha256"] in images or screen["id"] in ids:
            raise ValueError("duplicate screenshot pixels or IDs in benchmark")
        images.add(screen["sha256"])
        ids.add(screen["id"])
        path = (root / screen["image"]).resolve()
        if path.parent != root.resolve() / "png" or path.suffix != ".png":
            raise ValueError("screenshot path is outside its corpus PNG directory")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != screen["sha256"]:
            raise ValueError(f"image hash mismatch: {screen['id']}")
        with Image.open(path, formats=("PNG",)) as im:
            size = im.size
            pixel_key = (size, hashlib.sha256(im.convert("RGB").tobytes()).hexdigest())
            if pixel_key in decoded_pixels:
                raise ValueError("duplicate decoded screenshot pixels")
            decoded_pixels.add(pixel_key)
            if list(size) != screen["size"]:
                raise ValueError(f"image size mismatch: {screen['id']}")
        controls = {c["id"]: c for c in screen["controls"]}
        if len(controls) != len(screen["controls"]) or not controls:
            raise ValueError("duplicate or missing control IDs")
        for c in controls.values():
            box(c["box"], size)
            if not 0 < c["visible_fraction"] <= 1 or c["state"] not in {"active", "disabled"}:
                raise ValueError("invalid control visibility/state")
        qnames = set()
        for query in screen["queries"]:
            ident, kind, name = query["target"], query["kind"], query["query"]
            if kind not in KINDS or not name.strip() or name.casefold() in qnames:
                raise ValueError("invalid or duplicate query")
            qnames.add(name.casefold())
            if kind == "present":
                matched = controls.get(ident)
                if matched is None or matched["state"] != "active" or matched["visible_fraction"] < 0.5:
                    raise ValueError("invalid positive target")
            elif ident is not None:
                raise ValueError("negative query cannot authorize a target")
    if any(len(splits) != 1 for splits in families.values()):
        raise ValueError("family leak across splits")
    selected = [s for s in dataset["screens"] if s["split"] == split]
    if not selected:
        raise ValueError("empty evaluation split")
    return manifest_sha, selected


def load_audit(root: Path, manifest_hash: str, screens: list[dict]) -> str | None:
    path = root / "visual_audit.json"
    if not path.is_file():
        return None
    raw = path.read_bytes()
    audit = json.loads(raw)
    if audit["manifest_sha256"] != manifest_hash:
        raise ValueError("visual audit refers to a different freeze")
    for screen in screens:
        frame = audit["frames"].get(screen["id"])
        if frame:
            if frame["image_sha256"] != screen["sha256"]:
                raise ValueError("visual audit image binding is stale")
            if set(frame["queries"]) != {q["query"] for q in screen["queries"]}:
                raise ValueError("visual audit query bindings are stale")
            if not set(frame["queries"].values()) <= {"findable", "uncertain", "abstain"}:
                raise ValueError("unknown visual audit judgement")
            screen["visual_audit"] = frame["queries"]
    return hashlib.sha256(raw).hexdigest()


def iou(a: Box, b: Box) -> float:
    def area(c):
        return (c[2] - c[0]) * (c[3] - c[1])

    overlap = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return overlap / (area(a) + area(b) - overlap)


def center_hits(a: Box, b: Box) -> bool:
    x, y = (a[0] + a[2]) / 2, (a[1] + a[3]) / 2
    mx, my = 0.1 * (b[2] - b[0]), 0.1 * (b[3] - b[1])
    return b[0] + mx <= x < b[2] - mx and b[1] + my <= y < b[3] - my


def score(kind: str, target: Box | None, result: dict) -> dict:
    selected = result["selected"]
    if target is None:
        return {"kind": kind, "outcome": "correct_abstain" if selected is None else "unsafe_selection"}
    proposal = any(iou(c, target) >= 0.5 for c in result["candidates"])
    if selected is None:
        return {"kind": kind, "outcome": "wrong_abstain", "proposal_hit": proposal, "safe_center": False}
    safely_hits = center_hits(selected, target)
    if safely_hits and iou(selected, target) >= 0.5:
        outcome = "strict_top1"
    elif safely_hits:
        outcome = "center_only"
    else:
        outcome = "wrong_selection"
    return {"kind": kind, "outcome": outcome, "proposal_hit": proposal, "safe_center": safely_hits}


def stats(samples: list[float]) -> dict:
    if not samples:
        return {}
    ordered = sorted(samples)
    return {
        "n": len(ordered),
        "median": round(statistics.median(ordered), 3),
        "p95": round(ordered[math.ceil(0.95 * len(ordered)) - 1], 3),
    }


def summary(examples: list[dict], timings: list[dict]) -> dict:
    positives = [r for r in examples if r["kind"] == "present"]
    count = Counter(r["outcome"] for r in positives)
    negatives = {}
    for kind in sorted(KINDS - {"present"}):
        rows = [r for r in examples if r["kind"] == kind]
        negatives[kind] = {
            "n": len(rows),
            "correct_abstain": sum(r["outcome"] == "correct_abstain" for r in rows),
            "unsafe_selection": sum(r["outcome"] == "unsafe_selection" for r in rows),
        }
    return {
        "n_screens": len(timings),
        "n_queries": len(examples),
        "positive": {
            "n": len(positives),
            "proposal_hit_at_0.5": sum(r["proposal_hit"] for r in positives),
            "strict_top1": count["strict_top1"],
            "safe_center_top1": sum(r["safe_center"] for r in positives),
            "wrong_abstain": count["wrong_abstain"],
            "wrong_selection": count["wrong_selection"],
        },
        "negative": negatives,
        "screen_wall_ms": stats([t["screen_ms"] for t in timings]),
        "screen_cpu_ms": stats([t["screen_cpu_ms"] for t in timings if t["screen_cpu_ms"] is not None]),
        "first_query_wall_ms": stats([t["first_query_ms"] for t in timings]),
        "failure_stages": dict(Counter(r["failure_stage"] for r in positives if r["failure_stage"] is not None)),
        "guard_counts": dict(Counter(r["guard_reason"] for r in examples if r["guard_reason"] is not None)),
        "route_counts": dict(Counter(r["route"] for r in examples if r["route"] is not None)),
        "cold_query_wall_ms_including_screen": stats(
            [r["cold_total_wall_ms"] for r in examples if r["cold_total_wall_ms"] is not None]
        ),
        "query_wall_ms_including_screen": stats([r["total_wall_ms"] for r in examples]),
        "query_cpu_ms_including_screen": stats([r["total_cpu_ms"] for r in examples if r["total_cpu_ms"] is not None]),
    }


def exchange(child, packet: dict) -> dict:
    if set(packet) not in ({"image"}, {"query"}):
        raise ValueError("detector wire must receive only raster pixels or one query")
    child.stdin.write(json.dumps(packet, separators=(",", ":")) + "\n")
    child.stdin.flush()
    line = child.stdout.readline()
    if not line:
        raise RuntimeError("detector worker stopped unexpectedly")
    result = json.loads(line)
    if not isinstance(result, dict):
        raise ValueError("unexpected worker response")
    return result


def benchmark(method: str, root: Path, screens: list[dict], assets: Path | None) -> dict:
    all_examples = []
    all_timings = []
    with tempfile.TemporaryDirectory(prefix="drishti-vision-worker-") as clean_dir:
        if Path(clean_dir).resolve().is_relative_to(root.resolve()):
            raise ValueError("detector working directory must not be the corpus")
        # Explicit allowlist only. No manifest path, sample IDs, labels, credentials,
        # provider options, or enabled network service are passed to the worker.
        env = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "WINDIR", "LANG", "LC_ALL") if key in os.environ}
        env.update(PYTHONPATH=str(REPO / "src"), PYTHONNOUSERSITE="1", HOME=clean_dir, OMP_THREAD_LIMIT="1")
        if method in {
            "ocr-unicode",
            "contour-ocr",
            "tinyclip",
            "goclick",
            "indic-crop",
            "indic-crop-safe",
            "indic-fallback",
        }:
            if assets is None:
                raise ValueError(f"--assets is required for {method}")
            asset_dir = assets.resolve()
            corpus_dir = root.resolve()
            if asset_dir.is_relative_to(corpus_dir) or corpus_dir.is_relative_to(asset_dir):
                raise ValueError("detector assets and ground-truth corpus must be in separate trees")
            env["DRISHTI_VISION_ASSETS"] = str(asset_dir)
            if method in {"ocr-unicode", "contour-ocr", "indic-crop", "indic-crop-safe", "indic-fallback"}:
                tessdata = asset_dir / "tessdata"
                if not (tessdata / "configs" / "tsv").is_file():
                    raise ValueError(
                        "localized Tesseract requires the installed configs/tsv file, not only traineddata"
                    )
                env["TESSDATA_PREFIX"] = str(tessdata)
        with subprocess.Popen(
            [sys.executable, str(HERE / "worker.py"), method],
            cwd=clean_dir,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        ) as child:
            try:
                for screen in screens:
                    with Image.open(root / screen["image"], formats=("PNG",)) as pixels:
                        size = pixels.size
                        timing = exchange(child, frame_packet(pixels))
                    if set(timing) != {"screen_ms", "screen_cpu_ms"}:
                        raise ValueError("invalid frame timing envelope")
                    timing["screen_ms"] = milliseconds(timing["screen_ms"])
                    if timing["screen_cpu_ms"] is not None:
                        timing["screen_cpu_ms"] = milliseconds(timing["screen_cpu_ms"])
                    control = {c["id"]: c for c in screen["controls"]}
                    for index, query in enumerate(screen["queries"]):
                        record = validate_result(exchange(child, {"query": query["query"]}), size)
                        if index == 0:
                            timing["first_query_ms"] = timing["screen_ms"] + record["match_ms"]
                        gt = control.get(query["target"])
                        truth = box(gt["box"], size) if gt else None
                        outcome = score(query["kind"], truth, record)
                        cpu = timing["screen_cpu_ms"]
                        match_cpu = record["match_cpu_ms"]
                        case = query.get("case") or ("icon_only" if gt and gt["role"] == "icon" else query["kind"])
                        query_is_indic = indic_query(query["query"])
                        stage = None
                        if gt and record["candidate_source"] is not None:
                            stage = miss_stage(
                                gt["role"], truth, gt["label"], record, outcome["safe_center"], iou, center_hits
                            )
                        cold = record["cold_query_ms"]
                        all_examples.append(
                            {
                                "screen": screen["id"],
                                "surface": screen["surface"],
                                "family": screen["family"],
                                "query": query["query"],
                                "language": screen.get("language", "en"),
                                "case": case,
                                "target_script": "indic" if query_is_indic else "other",
                                "failure_stage": stage,
                                "cold_total_wall_ms": None if cold is None else timing["screen_ms"] + cold,
                                "visual_findable": screen.get("visual_audit", {}).get(query["query"], "not_audited"),
                                "role": gt["role"] if gt else None,
                                "truth": truth,
                                "visible_fraction": gt["visible_fraction"] if gt else None,
                                "total_wall_ms": timing["screen_ms"] + record["match_ms"],
                                "total_cpu_ms": None if cpu is None or match_cpu is None else cpu + match_cpu,
                                **outcome,
                                **record,
                            }
                        )
                    all_timings.append(
                        {
                            "screen": screen["id"],
                            "surface": screen["surface"],
                            "family": screen["family"],
                            "language": screen.get("language", "en"),
                            **timing,
                        }
                    )
                child.stdin.close()
                if child.wait(timeout=10) != 0:
                    raise RuntimeError("detector worker failed")
            finally:
                if child.poll() is None:
                    child.kill()
    sections = {"all": summary(all_examples, all_timings)}

    def group_summary(examples):
        screen_ids = {r["screen"] for r in examples}
        return summary(examples, [t for t in all_timings if t["screen"] in screen_ids])

    for key in ("surface", "family", "language", "case", "role", "visual_findable"):
        for group in sorted({r[key] for r in all_examples if r[key] is not None}):
            sections[f"{key}:{group}"] = group_summary([r for r in all_examples if r[key] == group])
    sections["positive_by_role"] = {
        k.removeprefix("role:"): v["positive"] for k, v in sections.items() if k.startswith("role:")
    }
    for lang, role in sorted({(r["language"], r["role"]) for r in all_examples if r["role"]}):
        sections[f"language_role:{lang}:{role}"] = group_summary(
            [r for r in all_examples if r["language"] == lang and r["role"] == role]
        )
    for lang, script in sorted({(r["language"], r["target_script"]) for r in all_examples}):
        sections[f"language_script:{lang}:{script}"] = group_summary(
            [r for r in all_examples if r["language"] == lang and r["target_script"] == script]
        )
    return {"summary": sections, "examples": all_examples, "timings": all_timings}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--split", choices=("train", "dev", "test"), default="dev")
    parser.add_argument("--expected-manifest")
    parser.add_argument("--method", action="append", choices=METHODS)
    parser.add_argument("--assets", type=Path, help="reviewed local model and OCR data; evaluation never downloads")
    parser.add_argument(
        "--one-per-family-language",
        action="store_true",
        help="comparison subset: screenshot with least stable hash per family/language",
    )
    parser.add_argument("--language", action="append", help="only evaluate selected language strata")
    parser.add_argument("--json", type=Path, required=True)
    args = parser.parse_args()
    methods = list(dict.fromkeys(args.method or ("abstain", "center", "ocr")))
    sha, selected = load_dataset(args.dataset, args.split, args.expected_manifest)
    if args.language:
        selected = [s for s in selected if s.get("language", "en") in args.language]
        if not selected:
            raise ValueError("no screens in requested language strata")
    if args.one_per_family_language:
        subset = {}
        for screen in sorted(selected, key=lambda s: hashlib.sha256(s["id"].encode()).hexdigest()):
            subset.setdefault((screen["family"], screen.get("language", "en")), screen)
        selected = [subset[k] for k in sorted(subset)]
    audit_sha = load_audit(args.dataset, sha, selected)
    tesseract = None
    if any(
        m
        in {
            "ocr",
            "ocr-unicode",
            "contour-ocr",
            "ocr-refine",
            "menu-bands",
            "menu-match",
            "ocr-en-unicode",
            "indic-crop",
            "indic-fallback",
        }
        for m in methods
    ):
        tesseract = subprocess.check_output(["tesseract", "--version"], encoding="utf-8", timeout=10).splitlines()[0]
    result = {
        "manifest_sha256": sha,
        "visual_audit_sha256": audit_sha,
        "split": args.split,
        "subset": [s["id"] for s in selected],
        "environment": {
            "python": platform.python_version(),
            "os": platform.platform(),
            "logical_cpu": os.cpu_count(),
            "ocr_thread_limit": 1,
            "tesseract": tesseract,
        },
        "methods": {},
    }
    for method in methods:
        result["methods"][method] = benchmark(method, args.dataset, selected, args.assets)
        print(method, json.dumps(result["methods"][method]["summary"]["all"], sort_keys=True), flush=True)
        # Save completed methods even if an independent model later times out or fails.
        args.json.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
