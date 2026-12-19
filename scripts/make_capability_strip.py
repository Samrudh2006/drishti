#!/usr/bin/env python3
"""Draw the capability strip: six capabilities, each with the site's own icon.

    python scripts/make_capability_strip.py

The strip sits under the capability table in the README, so the six rows there
and the six cells here say the same thing. The icons are the site's, read from
docs/design/images/icons, and the ground is the same ink as the rest of the
README images. Rendered with headless Chrome at 2x so the text is real type and
not an upscaled bitmap.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from drishti.pill.palette import CREAM as _CREAM, INK as _INK, MARIGOLD as _MARIGOLD

ROOT = Path(__file__).resolve().parent.parent
ICONS = ROOT / "docs" / "design" / "images" / "icons"
OUT = ROOT / "docs" / "design" / "images" / "drishti-capabilities.png"


W, H = 1240, 420
# The one ink, from the pill's palette: this script does not carry a copy of it.
INK = _INK
CREAM = _CREAM
MARIGOLD = _MARIGOLD

CELLS = [
    ("wave", "Hears the language you speak", "Telugu, Tenglish, Hindi and English, sentence by sentence"),
    ("route", "A question stays a question", "It answers a question; it does not act on one"),
    ("list-check", "Many instructions, one breath", "Ordered tasks, one active at a time, a queue behind it"),
    ("file-plus", "Writes the file, not the app", "docx, pptx, xlsx, png, gif, mp4, csv, md, written directly"),
    ("target", "Acts on names, not coordinates", "A numbered element tree, clicked by the name it found"),
    ("eye", "Shows every phase, and can be taught", "The transcript before anything acts, then a replay"),
]


def icon(name: str) -> str:
    """The site's own icon, recoloured to marigold for the ink ground."""
    svg = (ICONS / f"{name}.svg").read_text(encoding="utf-8")
    body = re.sub(r"^.*?<style>.*?</style>", "", svg, flags=re.S)
    body = re.sub(r"^.*?<svg[^>]*>", "", body, flags=re.S).replace("</svg>", "")
    return (
        '<svg viewBox="0 0 24 24" width="30" height="30" fill="none" stroke="'
        + MARIGOLD
        + '" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        + body
        + "</svg>"
    )


def page() -> str:
    cells = []
    for name, title, sub in CELLS:
        cells.append(
            f'<div class="cell"><div class="ico">{icon(name)}</div>'
            f'<div class="t">{title}</div><div class="s">{sub}</div></div>'
        )
    return f"""<!doctype html><meta charset="utf-8"><title>capabilities</title>
<style>
@font-face {{ font-family: Geist; src: url("file://{ROOT}/docs/assets/fonts/geist-400.woff2") format("woff2"); font-weight: 400; }}
@font-face {{ font-family: Geist; src: url("file://{ROOT}/docs/assets/fonts/geist-600.woff2") format("woff2"); font-weight: 600; }}
* {{ margin: 0; padding: 0; box-sizing: border-box; }}
html, body {{ width: {W}px; height: {H}px; background: {INK}; }}
body {{ font-family: Geist, system-ui, sans-serif; color: {CREAM}; padding: 54px 60px; }}
.grid {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 40px 44px; }}
.cell {{ }}
.ico {{ height: 34px; margin-bottom: 14px; }}
.t {{ font-size: 19px; font-weight: 600; letter-spacing: -0.01em; margin-bottom: 7px; }}
.s {{ font-size: 15px; line-height: 1.45; color: rgba(251,241,222,0.68); }}
</style>
<div class="grid">{''.join(cells)}</div>
"""


def main() -> None:
    chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
    if chrome is None:
        raise SystemExit("needs Chrome or Chromium to render the strip")
    with tempfile.TemporaryDirectory() as tmp:
        html = Path(tmp) / "strip.html"
        html.write_text(page())
        subprocess.run(
            [chrome, "--headless", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
             "--force-device-scale-factor=2", "--default-background-color=00000000",
             f"--window-size={W},{H}", f"--screenshot={OUT}", f"file://{html}"],
            check=True, capture_output=True,
        )
    print(f"wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
