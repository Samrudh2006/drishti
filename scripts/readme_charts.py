"""Draw the two charts `README.md` shows, from the numbers already in the tree.

Nothing here is typed in by hand: `docs/MEASURED.md` and `evals/stt/RESULTS.md`
are the records, and this script reads their tables and draws what they say. A
number that is not in one of those files cannot appear in a chart, and re-running
this after a measurement lands is what keeps the pictures from going stale.

    python scripts/readme_charts.py

Writes `assets/charts/latency.svg` and `assets/charts/wer.svg`.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets" / "charts"

BG = "#ffffff"
INK = "#151b2b"
MUTED = "#5b6472"
RULE = "#dfe3e8"
BAR = "#0f6b62"
BAR_PALE = "#9fd0c9"
WARN = "#c2402e"
SANS = "DejaVu Sans, Segoe UI, Helvetica, Arial, sans-serif"


def table_after(path: Path, header_prefix: str) -> list[list[str]]:
    """Rows of the first markdown table whose header starts with `header_prefix`."""
    lines = path.read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        if line.strip().startswith(header_prefix):
            rows = []
            for row in lines[i + 2 :]:
                if not row.strip().startswith("|"):
                    break
                rows.append([c.strip() for c in row.strip().strip("|").split("|")])
            return rows
    raise SystemExit(f"{path}: no table starting with {header_prefix!r}")


def ms(cell: str) -> float | None:
    m = re.match(r"([0-9.]+)\s*ms", cell)
    return float(m.group(1)) if m else None


def esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def bar_chart(
    out: Path,
    title: str,
    subtitle: str,
    rows: list[tuple[str, float, float | None, str]],
    unit: str,
    top: float,
    ticks: list[float],
    foot: str,
    left: int = 210,
    primary_suffix: str = "p50",
    secondary_suffix: str = "p95",
) -> None:
    """Horizontal bars: a solid bar for the first value, a pale one behind it."""
    right = 70
    width = 900
    row_h = 54
    head = 108
    height = head + row_h * len(rows) + 58
    plot = width - left - right
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{esc(title)}">',
        f"<title>{esc(title)}</title>",
        f'<rect width="{width}" height="{height}" fill="{BG}"/>',
        f'<text x="0" y="26" font-family="{SANS}" font-size="19" font-weight="700" fill="{INK}">{esc(title)}</text>',
        f'<text x="0" y="48" font-family="{SANS}" font-size="13" fill="{MUTED}">{esc(subtitle)}</text>',
    ]
    axis_y = head - 14
    for t in ticks:
        x = left + plot * (t / top)
        parts.append(f'<line x1="{x:.1f}" y1="{axis_y}" x2="{x:.1f}" y2="{height - 46}" stroke="{RULE}" stroke-width="1"/>')
        label = f"{t:g}"
        parts.append(f'<text x="{x:.1f}" y="{axis_y - 6}" font-family="{SANS}" font-size="11" fill="{MUTED}" text-anchor="middle">{label}{unit}</text>')
    for i, (name, primary, secondary, note) in enumerate(rows):
        y = head + i * row_h
        parts.append(f'<text x="0" y="{y + 18}" font-family="{SANS}" font-size="13.5" font-weight="600" fill="{INK}">{esc(name)}</text>')
        if note:
            parts.append(f'<text x="0" y="{y + 34}" font-family="{SANS}" font-size="11" fill="{MUTED}">{esc(note)}</text>')
        if secondary is not None:
            w2 = plot * (secondary / top)
            parts.append(f'<rect x="{left}" y="{y + 4}" width="{w2:.1f}" height="22" rx="3" fill="{BAR_PALE}"/>')
            parts.append(f'<text x="{left + w2 + 8:.1f}" y="{y + 20}" font-family="{SANS}" font-size="11.5" fill="{MUTED}">{secondary:g}{unit} {secondary_suffix}</text>')
        w1 = plot * (primary / top)
        parts.append(f'<rect x="{left}" y="{y + 30 if secondary is not None else y + 10}" width="{w1:.1f}" height="12" rx="2" fill="{BAR}"/>')
        parts.append(f'<text x="{left + w1 + 8:.1f}" y="{y + 41 if secondary is not None else y + 21}" font-family="{SANS}" font-size="12.5" font-weight="600" fill="{INK}">{primary:g}{unit} {primary_suffix}</text>')
    parts.append(f'<text x="0" y="{height - 14}" font-family="{SANS}" font-size="11" fill="{MUTED}">{esc(foot)}</text>')
    parts.append("</svg>")
    out.write_text("\n".join(parts) + "\n", encoding="utf-8")


def latency() -> None:
    rows = table_after(ROOT / "docs" / "MEASURED.md", "| what | p50 | p95 | n |")
    drawn = []
    for cells in rows:
        if len(cells) < 4:
            continue
        name, p50, p95, n = cells[0], ms(cells[1]), ms(cells[2]), cells[3]
        if p50 is None:
            continue
        # The typing row is withdrawn from the README: run #5 measured it on a
        # build whose two fixed waits had become polls, and that change is not in
        # this tree. docs/MEASURED.md keeps the record; the chart does not claim
        # it for a build anyone can check out. Drop this skip when the latency
        # job has been re-run against HEAD.
        if name == "type":
            continue
        drawn.append((name, p50, p95, f"n={n}"))
    if len(drawn) != 2:
        raise SystemExit(f"expected two timed rows in MEASURED.md, read {len(drawn)}")
    bar_chart(
        OUT / "latency.svg",
        "What a person waits, on a real Windows desktop",
        "Milliseconds from the call to the screen answering. Measured by scripts/ci/measure_latency.py on a windows-latest runner.",
        drawn,
        " ms",
        200,
        [0, 50, 100, 150, 200],
        "Source: docs/MEASURED.md, run latency #5 (50209018274) at da6dc6c, 1024x768, 100% scaling. Scripted provider: no model time is in these numbers.",
    )


def wer() -> None:
    rows = table_after(ROOT / "evals" / "stt" / "RESULTS.md", "| Language | Engine | Clips | Seconds | WER | CER |")
    drawn = []
    for cells in rows:
        if len(cells) < 6:
            continue
        lang, engine, clips, wer = cells[0], cells[1], cells[2], cells[4]
        try:
            value = float(wer.replace("*", "")) * 100
        except ValueError:
            continue
        short = "Swanada, on-device" if "Swanada" in engine else "whisper-small, int8"
        drawn.append((f"{lang} \u00b7 {short}", value, None, f"{clips} clips"))
    if not drawn:
        raise SystemExit("no WER rows in evals/stt/RESULTS.md")
    bar_chart(
        OUT / "wer.svg",
        "Word error rate, 30 pinned clips per language",
        "FLEURS read sentences, 16 kHz, CPU-only int8, one thread. Lower is better; the bar is the error.",
        drawn,
        "%",
        45,
        [0, 10, 20, 30, 40],
        "Source: evals/stt/RESULTS.md, measured 18 December 2026. On 30 clips a WER near 7% carries about plus or minus 4 points.",
        left=250,
        primary_suffix="",
    )


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    latency()
    wer()
    for path in ("latency.svg", "wer.svg"):
        print(f"wrote {OUT / path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
