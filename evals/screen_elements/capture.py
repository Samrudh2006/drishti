"""Capture original Tk windows from a dedicated Xvfb display and retain provenance."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import subprocess
from pathlib import Path

from PIL import ImageGrab

HERE = Path(__file__).resolve().parent
FAMILIES = {
    "train": ("sync-dialog", "canvas-player"),
    "dev": ("render-dialog", "canvas-palette"),
    "test": ("catalog-grid", "duplicate-panels", "canvas-map", "canvas-viewport"),
}
PALETTES = (
    ("#f2f5f9", "#ffffff", "#15233b", "#5277a8"),
    ("#192240", "#243458", "#f6f8fd", "#95b2ec"),
    ("#f6f2e8", "#fffdf8", "#392d19", "#8b5e34"),
    ("#eaf4ef", "#fafcfb", "#173c30", "#408775"),
)
SIZES = ((720, 468, 15), (800, 520, 17), (960, 624, 20), (640, 416, 13))


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def generate_queries(controls: list[dict]) -> list[dict]:
    groups: dict[str, list[dict]] = {}
    for control in controls:
        groups.setdefault(control["label"], []).append(control)
    queries: list[dict] = []
    for label, group in groups.items():
        enabled = [c for c in group if c["state"] == "active"]
        active = [c for c in enabled if c["visible_fraction"] >= 0.5]
        if len(active) == 1:
            queries.append({"query": label, "kind": "present", "target": active[0]["id"]})
        elif not active:
            kind = "unidentifiable" if enabled else "disabled"
            queries.append({"query": label, "kind": kind, "target": None})
        else:
            queries.append({"query": label, "kind": "ambiguous", "target": None})
            for qualifier, control in zip(("first", "second"), sorted(active, key=lambda c: c["box"][0])):
                queries.append({"query": f"{qualifier} {label}", "kind": "present", "target": control["id"]})
    queries.append({"query": "Print", "kind": "absent", "target": None})
    return queries


def capture(family: str, size: tuple[int, int, int], palette: tuple[str, ...], path: Path) -> list[dict]:
    w, h, font = size
    child = subprocess.Popen(
        ["wish", str(HERE / "render.tcl"), family, str(w), str(h), str(font), *palette],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    controls = []
    try:
        assert child.stdout and child.stdin
        for line in child.stdout:
            if line.rstrip() == "READY":
                break
            ident, label, role, state, *geometry, visible = line.rstrip().split("\t")
            controls.append(
                {
                    "id": ident,
                    "label": label,
                    "role": role,
                    "state": state,
                    "box": [int(c) for c in geometry],
                    "visible_fraction": float(visible),
                }
            )
        else:
            raise RuntimeError(f"Tk never mapped {family}")
        # Explicit display means capture does not fall back to a host desktop tool.
        image = ImageGrab.grab(bbox=(0, 0, w, h), xdisplay=os.environ["DISPLAY"]).convert("RGB")
        if image.size != (w, h) or len(image.getcolors(256) or [0] * 257) < 8:
            raise RuntimeError(f"blank, low-color or mis-sized capture: {family}")
        image.save(path, optimize=True)
        child.stdin.write("\n")
        child.stdin.flush()
        if child.wait(timeout=10):
            raise RuntimeError(f"Tk exited non-zero after capture: {family}")
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=5)
        if child.stdin:
            child.stdin.close()
        if child.stdout:
            child.stdout.close()
    if not controls:
        raise RuntimeError(f"no annotations for {family}")
    return controls


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    display = os.environ.get("DISPLAY", "")
    if not display.startswith(":") or not any(
        p.name.isdigit() and (p / "comm").is_file() and _is_xvfb(p, display) for p in Path("/proc").iterdir()
    ):
        raise SystemExit("Use a dedicated xvfb-run display; this must never capture a live user's desktop.")
    # A fresh root avoids stale capture files masquerading as part of the freeze.
    args.output.mkdir(parents=True, exist_ok=False)
    (args.output / "png").mkdir()
    seed = 120026
    rng = random.Random(seed)
    manifest = []
    for split, families in FAMILIES.items():
        for family in families:
            variants = [(size, palette) for size in range(len(SIZES)) for palette in range(len(PALETTES))]
            rng.shuffle(variants)
            for index, (size, palette) in enumerate(variants[:8]):
                ident = f"{family}-{index:02}"
                relative = f"png/{ident}.png"
                path = args.output / relative
                controls = capture(family, SIZES[size], PALETTES[palette], path)
                manifest.append(
                    {
                        "id": ident,
                        "family": family,
                        "split": split,
                        "surface": "canvas" if family.startswith("canvas-") else "native",
                        "image": relative,
                        "size": list(SIZES[size][:2]),
                        "palette": palette,
                        "font_px": SIZES[size][2],
                        "sha256": digest(path),
                        "controls": controls,
                        "queries": generate_queries(controls),
                    }
                )
    dataset = {"schema": 1, "dataset": "drishti-tk-v1", "seed": seed, "screens": manifest}
    (args.output / "manifest.json").write_text(json.dumps(dataset, indent=2) + "\n", encoding="utf-8")
    for name in ("DATA-LICENSES.md", "TK-NOTICE.txt", "DEJAVU-NOTICE.txt"):
        (args.output / name).write_bytes((HERE / name).read_bytes())
    print(f"{len(manifest)} screenshots; manifest SHA-256 {digest(args.output / 'manifest.json')}")


def _is_xvfb(process: Path, display: str) -> bool:
    try:
        return (process / "comm").read_text().strip() == "Xvfb" and (
            display.encode() in (process / "cmdline").read_bytes().split(b"\0")
        )
    except (OSError, UnicodeError):
        return False


if __name__ == "__main__":
    main()
