"""Generate docs/images/drishti-architecture.svg.

Four bands, read left to right: what comes in, what decides, what acts, what
shows. A marker beside each row says how far that part is proved. Regenerate
with `python scripts/architecture_svg.py`.
"""

from __future__ import annotations

import sys
from pathlib import Path

W, H = 1240, 760
ROOT = Path(__file__).resolve().parent.parent
BG = "#fdfbf6"
PANEL = "#f6f0e2"
PANEL_EDGE = "#e3d8c0"
INK = "#1f2328"
MUTED = "#6b7280"
ACCENT = "#b45309"

SANS = "DejaVu Sans, Segoe UI, Helvetica, Arial, sans-serif"

# marker: solid = a test runs it on every push, dashed = written, waiting on
# Windows, hollow = not written.
# Each row names the modules behind it and the words it shows. The status is not
# written here: `status()` reads the tree, so the diagram cannot claim a part is
# finished after the module behind it is deleted, and cannot call a part unwritten
# after the module lands.
ROWS: list[tuple[str, list[tuple[str, str, str, tuple[str, ...]]]]] = [
    (
        "COMES IN",
        [
            ("Microphone", "streaming VAD, partials, finals", "solid", ("voice/mic.py", "voice/stream.py")),
            ("Camera, opt-in", "never opened silently", "solid", ("vision.py",)),
            ("Hold chord", "Ctrl+Alt+Space, never swallowed", "dashed", ("pluggable.py",)),
            ("Typed text", "the same path as speech", "solid", ("cli.py",)),
        ],
    ),
    (
        "DECIDES",
        [
            ("Intent gate", "instruction, question, aside, dictation", "solid", ("intent.py",)),
            ("Two lanes", "audio and action never block", "solid", ("lanes.py", "scheduler.py")),
            ("Brain", "freefall hub, session, task store (MIT)", "solid", ("tasks.py", "session_build.py")),
            ("Model choice", "free models first, no paid fallback", "solid", ("free_models.py",)),
        ],
    ),
    (
        "ACTS",
        [
            ("Files", "docx, pptx, xlsx, png, gif, mp4, csv", "solid", ("deliver.py",)),
            ("Elements", "vocabulary + UIA, stale index refused", "solid", ("structure/elements.py", "structure/uia_win.py")),
            ("Browser", "DOM over CDP, focus never moves", "solid", ("browser/cdp.py", "browser/act.py")),
            ("Capture ladder", "PrintWindow, BitBlt, DXGI, mss", "dashed", ("capture",)),
            ("Own client input", "SendInput, background, DPI", "dashed", ("client",)),
            ("Recorder", "record once, replay as selectors", "solid", ("recorder.py", "skillrun.py")),
        ],
    ),
    (
        "SHOWS",
        [
            ("Pill: state model", "hold, listen, confirm, plan, error", "solid", ("pill/model.py",)),
            ("Pill: on screen", "the window itself", "dashed", ("pill/win.py",)),
            ("App launcher", "resolved against the machine", "solid", ("launcher.py",)),
            ("Not written", "app HTTP, Telugu speech", "hollow", ()),
        ],
    ),
]


def status(declared: str, modules: tuple[str, ...]) -> str:
    """The row's own claim, checked against the tree: if a module behind it is
    gone, the row cannot keep claiming it exists, so it drops to hollow. What the
    tree cannot decide is whether a Windows path has run, so that stays declared."""
    if declared == "hollow" or not modules:
        return declared
    package = ROOT / "src" / "drishti"
    if any((package / m).exists() or (package / (m + ".py")).exists() for m in modules):
        return declared
    print(f"warning: {modules} not found; the row drops to hollow", file=sys.stderr)
    return "hollow"


MARGIN = 40
GAP = 40
TOP = 150
PANEL_H = 540
ROW_H = 74


def escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def marker(kind: str, x: float, y: float) -> str:
    if kind == "solid":
        return f'<rect x="{x}" y="{y}" width="11" height="11" rx="2.5" fill="{INK}"/>'
    if kind == "dashed":
        return (
            f'<rect x="{x}" y="{y}" width="11" height="11" rx="2.5" fill="{BG}" '
            f'stroke="{INK}" stroke-width="1.6" stroke-dasharray="3 2.2"/>'
        )
    return (
        f'<rect x="{x}" y="{y}" width="11" height="11" rx="2.5" fill="none" '
        f'stroke="{MUTED}" stroke-width="1.4" stroke-dasharray="1.6 2.4"/>'
    )


def build() -> str:
    width = (W - MARGIN * 2 - GAP * 3) / 4
    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
        'role="img" aria-label="Drishti, end to end: what comes in, what decides, what acts, what shows">',
        "<defs>",
        '<marker id="head" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
        'orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="#9a8f7a"/></marker>',
        "</defs>",
        f'<rect x="0" y="0" width="{W}" height="{H}" fill="{BG}"/>',
        f'<text x="{MARGIN}" y="58" font-family="{SANS}" font-size="26" font-weight="700" '
        f'fill="{INK}">Drishti, end to end</text>',
        f'<text x="{MARGIN}" y="86" font-family="{SANS}" font-size="14" fill="{MUTED}">'
        "One utterance: heard, decided, split, carried out, shown.</text>",
    ]

    for index, (title, rows) in enumerate(ROWS):
        x = MARGIN + index * (width + GAP)
        parts.append(
            f'<rect x="{x:.1f}" y="{TOP}" width="{width:.1f}" height="{PANEL_H}" rx="14" '
            f'fill="{PANEL}" stroke="{PANEL_EDGE}"/>'
        )
        parts.append(
            f'<text x="{x + 20:.1f}" y="{TOP + 32}" font-family="{SANS}" font-size="11.5" '
            f'font-weight="700" letter-spacing="1.6" fill="{ACCENT}">{title}</text>'
        )
        parts.append(
            f'<line x1="{x + 20:.1f}" y1="{TOP + 44}" x2="{x + width - 20:.1f}" y2="{TOP + 44}" '
            f'stroke="{PANEL_EDGE}" stroke-width="1.4"/>'
        )
        top = TOP + 78
        for name, sub, declared, modules in rows:
            parts.append(marker(status(declared, modules), x + 20, top - 4))
            parts.append(
                f'<text x="{x + 42:.1f}" y="{top + 8}" font-family="{SANS}" font-size="13.5" '
                f'font-weight="600" fill="{INK}">{escape(name)}</text>'
            )
            parts.append(
                f'<text x="{x + 42:.1f}" y="{top + 28}" font-family="{SANS}" font-size="11" '
                f'fill="{MUTED}">{escape(sub)}</text>'
            )
            top += ROW_H
        if index < 3:
            x1 = x + width + 4
            x2 = x + width + GAP - 6
            y = TOP + PANEL_H / 2
            parts.append(
                f'<line x1="{x1:.1f}" y1="{y}" x2="{x2:.1f}" y2="{y}" stroke="#9a8f7a" '
                'stroke-width="1.6" marker-end="url(#head)"/>'
            )

    legend_y = TOP + PANEL_H + 44
    entries = [
        ("solid", "proved by a test on every push"),
        ("dashed", "written, first real run is on Windows"),
        ("hollow", "not written"),
    ]
    x = MARGIN
    for kind, label in entries:
        parts.append(marker(kind, x, legend_y - 10))
        parts.append(
            f'<text x="{x + 20}" y="{legend_y}" font-family="{SANS}" font-size="12.5" '
            f'fill="{MUTED}">{label}</text>'
        )
        x += 34 + len(label) * 6.6
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def main() -> None:
    out = Path(__file__).resolve().parent.parent / "docs" / "design" / "images" / "drishti-architecture.svg"
    out.write_text(build(), encoding="utf-8")
    print(f"wrote {out.relative_to(out.parents[2])} ({out.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
