"""Capture real Galculator and Mousepad windows on an isolated Xvfb display.

All input goes only to fresh benchmark app processes. Annotation is a separate
human-reviewed step; no accessibility API or window child geometry is read.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

from PIL import ImageGrab

from capture import _is_xvfb, digest

CASES = {
    "galculator-basic": ("Galculator", (), (), None),
    "galculator-dark": ("Galculator", (), ("key", "8", "plus", "6", "equal"), None),
    "galculator-menu": ("Galculator", (), ("key", "alt+v"), None),
    "mousepad-find": ("Mousepad", ("--disable-server",), ("key", "ctrl+f"), (704, 460)),
    "mousepad-find-dark": ("Mousepad", ("--disable-server",), ("key", "ctrl+f"), (850, 550)),
    "mousepad-menu": ("Mousepad", ("--disable-server",), ("key", "alt+s"), (704, 460)),
}


def xdo(*args: str) -> str:
    return subprocess.check_output(["xdotool", *args], encoding="utf-8", timeout=5).strip()


def frame_bounds(win_id: str) -> tuple[int, int, int, int]:
    lines = subprocess.check_output(["xwininfo", "-id", win_id], encoding="utf-8", timeout=5)
    values = []
    for tag in ("Absolute upper-left X", "Absolute upper-left Y", "Width", "Height"):
        match = re.search(rf"{tag}:\s+(-?\d+)", lines)
        if not match:
            raise ValueError(f"missing X window {tag}")
        values.append(int(match[1]))
    x, y, w, h = values
    return x, y, x + w, y + h


def capture_app(case: str, path: Path, display: str) -> tuple[int, int]:
    cls, argv, interaction, resize = CASES[case]
    with tempfile.TemporaryDirectory(prefix="drishti-test-app-home-") as home:
        env = {
            "DISPLAY": display,
            "XAUTHORITY": os.environ["XAUTHORITY"],
            "PATH": os.environ["PATH"],
            "HOME": home,
            "XDG_CONFIG_HOME": f"{home}/config",
            "XDG_CACHE_HOME": f"{home}/cache",
            "XDG_DATA_HOME": f"{home}/data",
            "GSETTINGS_BACKEND": "memory",
            "NO_AT_BRIDGE": "1",
            "LC_ALL": "C.UTF-8",
            "GTK_THEME": "Adwaita:dark" if "dark" in case else "Adwaita",
        }
        with subprocess.Popen([cls.lower(), *argv], env=env) as proc:
            try:
                ids = xdo("search", "--sync", "--onlyvisible", "--class", f"^{cls}$").splitlines()
                (win_id,) = [i for i in ids if frame_bounds(i)[2] - frame_bounds(i)[0] > 200]
                xdo("windowmove", win_id, "10", "10")
                xdo("windowraise", win_id)
                xdo("windowfocus", win_id)
                if resize:
                    xdo("windowsize", win_id, *map(str, resize))
                if cls == "Mousepad":
                    xdo("type", "Notes for the editor benchmark. Use Find to locate a word.")
                if interaction:
                    xdo(*interaction)
                subprocess.run(["xdotool", "mousemove", "1097", "757"], check=True, timeout=5)
                time.sleep(0.35)  # GTK popup/paint settles; no network waits.
                im = ImageGrab.grab(bbox=frame_bounds(win_id), xdisplay=display).convert("RGB")
                im.save(path, optimize=True)
                return im.size
            finally:
                with contextlib.suppress(ProcessLookupError):
                    proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    display = os.environ.get("DISPLAY", "")
    if (
        not display.startswith(":")
        or not os.environ.get("XAUTHORITY")
        or not any(p.name.isdigit() and _is_xvfb(p, display) for p in Path("/proc").iterdir())
    ):
        raise SystemExit("Do not capture or type in a real session; use a new xvfb-run display.")
    (args.output / "png").mkdir(parents=True, exist_ok=False)
    frames = []
    for case, (cls, *_rest) in CASES.items():
        path = args.output / "png" / f"{case}.png"
        size = capture_app(case, path, display)
        frames.append(
            {
                "id": case,
                "family": f"real-{cls.lower()}",
                "size": size,
                "split": "test",
                "surface": "native",
                "image": f"png/{case}.png",
                "sha256": digest(path),
            }
        )
    (args.output / "frames.json").write_text(json.dumps(frames, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
