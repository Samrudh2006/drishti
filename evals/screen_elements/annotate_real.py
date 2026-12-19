"""Freeze manually marked real screenshots. No accessibility metadata was used."""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

from capture import digest

HERE = Path(__file__).resolve().parent

# A human-reviewed ROI covers each target's visible clickable area, not the glyph.
# Matched light/dark variants deliberately share the same calculator geometry.
CALC = (
    ("AC", "button", (217, 97, 269, 131)),
    ("sqrt", "button", (266, 183, 325, 217)),
    ("7", "button", (6, 183, 65, 217)),
    ("5", "button", (71, 223, 131, 257)),
    ("0", "button", (6, 303, 65, 337)),
    ("equals", "button", (266, 263, 325, 337)),
    ("backspace", "icon", (275, 97, 325, 131)),
    ("View", "menu", (81, 0, 126, 25)),
    ("Calculator", "menu", (126, 0, 211, 25)),
)
CALC_MENU = (
    ("Basic Mode", "menu", (81, 25, 287, 50)),
    ("Scientific Mode", "menu", (81, 50, 287, 75)),
    ("Paper Mode", "menu", (81, 75, 287, 100)),
    ("Buttons", "menu", (81, 101, 287, 126)),
    ("Show menu bar", "menu", (81, 127, 287, 152)),
)
EDITOR_MENU = (
    ("Find", "menu", (86, 60, 356, 85)),
    ("Find Next", "menu", (86, 85, 356, 110)),
    ("Find Previous", "menu", (86, 110, 356, 135)),
    ("Find and Replace", "menu", (86, 135, 356, 160)),
    ("Incremental Search", "menu", (86, 161, 356, 186)),
    ("Highlight All", "menu", (86, 186, 356, 211)),
    ("Go to", "menu", (86, 212, 356, 236)),
)


def editor_find(y: int) -> tuple:
    return (
        ("Find text field", "entry", (46, 415 + y, 214, 449 + y)),
        ("Close search", "icon", (10, 415 + y, 44, 450 + y)),
        ("Find previous", "icon", (214, 415 + y, 249, 449 + y)),
        ("Find next", "icon", (249, 415 + y, 284, 449 + y)),
        ("Match case", "checkbox", (294, 415 + y, 393, 449 + y)),
        ("Regular expression", "checkbox", (397, 415 + y, 545, 449 + y)),
        ("Search", "menu", (84, 35, 144, 61)),
        ("Document", "menu", (195, 35, 275, 61)),
    )


CASES = {
    "galculator-basic": (CALC, (("Memory recall", "disabled"),)),
    "galculator-dark": (CALC, (("Memory recall", "disabled"),)),
    "galculator-menu": (CALC_MENU, (("AC", "unidentifiable"),)),
    "mousepad-find": (editor_find(0), ()),
    "mousepad-find-dark": (editor_find(90), ()),
    "mousepad-menu": (EDITOR_MENU, ()),
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    args = parser.parse_args()
    root = args.dataset
    frames = json.loads((root / "frames.json").read_text(encoding="utf-8"))
    if {f["id"] for f in frames} != CASES.keys():
        raise ValueError("unexpected set of real screenshots")
    for frame in frames:
        labels, negative = CASES[frame["id"]]
        frame["language"] = "en"
        frame["controls"] = [
            {"id": str(i), "label": query, "role": role, "state": "active", "visible_fraction": 1.0, "box": coords}
            for i, (query, role, coords) in enumerate(labels)
        ]
        frame["queries"] = [{"query": c["label"], "kind": "present", "target": c["id"]} for c in frame["controls"]]
        frame["queries"].extend(
            {"query": q, "kind": kind, "target": None} for q, kind in (*negative, ("Share online", "absent"))
        )
    manifest = {
        "schema": 1,
        "dataset": "drishti-real-linux-v1",
        "screens": frames,
        "annotation": "manual visible action boxes; benchmark author review only",
    }
    (root / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    shutil.copyfile(HERE / "REAL-LICENSES.md", root / "DATA-LICENSES.md")
    for name in ("GALCULATOR.txt", "MOUSEPAD.txt", "GTK3.txt", "GPL-2.txt", "LGPL-2.1.txt"):
        shutil.copyfile(HERE / "licenses" / name, root / name)
    shutil.copyfile(HERE / "DEJAVU-NOTICE.txt", root / "DEJAVU-NOTICE.txt")
    print(f"{len(frames)} real screenshots; manifest SHA-256 {digest(root / 'manifest.json')}")


if __name__ == "__main__":
    main()
