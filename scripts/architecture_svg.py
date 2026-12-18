"""Generate assets/architecture.svg: how one instruction moves through this tree.

Read the modules, not the pitch. Every row names the files behind it, and
`status()` checks the tree before the row is drawn: a row whose module is gone
drops to "not written" instead of leaving a diagram that describes a file nobody
has. The columns are the order a line actually travels - heard, routed, decided,
acted, shown - and the arrows are the two directions it travels in: a command out
to the client, and the client's acknowledgement back.

    python scripts/architecture_svg.py

Writes `assets/architecture.svg`, which `README.md` shows.
"""

from __future__ import annotations

import sys
from pathlib import Path

W, H = 1440, 900
ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "src" / "drishti"

BG = "#fdfbf6"
PANEL = "#f6f0e2"
PANEL_EDGE = "#e3d8c0"
INK = "#1f2328"
MUTED = "#6b7280"
ACCENT = "#b45309"
ARROW = "#9a8f7a"

SANS = "DejaVu Sans, Segoe UI, Helvetica, Arial, sans-serif"
MONO = "DejaVu Sans Mono, Consolas, Menlo, monospace"

# status, one axis: has it run on a real Windows desktop in CI, on every push?
# solid = a job in ci.yml, windows-session.yml, windows-engine.yml or client-exe.yml
# drives it on a runner's real desktop on every push; dashed = exercised on every
# push, but through tests, fakes, a stub client or a simulated screen; hollow =
# written, not gated on every push, and nothing drives it. The words are the
# legend's, and they are what the marker means.
Row = tuple[str, str, str, tuple[str, ...]]

ROWS: list[tuple[str, str, list[Row]]] = [
    (
        "1  HEARD",
        "one utterance, or one typed line",
        [
            ("Hold chord", "Ctrl+Alt+Space, held down", "dashed", ("client/hotkey.py",)),
            ("Microphone", "level, then speech", "dashed", ("voice/mic.py", "audio/vad.py")),
            ("Recogniser", "openai:gpt-4o-mini-transcribe", "dashed", ("audio/stt.py",)),
            ("Utterance", "silence is never transcribed", "dashed", ("audio/utterance.py",)),
            ("Typed line", "the same path as speech", "solid", ("cli.py",)),
        ],
    ),
    (
        "2  ROUTED",
        "before anything is queued",
        [
            ("Intent gate", "instruction, question, aside, dictation", "solid", ("intent.py",)),
            ("Split", "one utterance, ordered goals", "solid", ("tasks.py",)),
            ("Queue", "one task at a time", "solid", ("scheduler.py",)),
        ],
    ),
    (
        "3  DECIDED",
        "a frame in, a typed line out",
        [
            ("Session", "the socket a client opens", "solid", ("server/session.py",)),
            ("Which engine", "ours by default; vendored on request", "solid", ("engine/select.py",)),
            ("Our loop", "capture, gate, decide, act, verify", "solid", ("engine/loop.py", "engine/adapter.py")),
            ("Change gate", "did anything that matters move", "solid", ("engine/gate.py",)),
            ("Model", "vendor:model to an adapter", "dashed", ("engine/decide.py", "engine/provider/__init__.py")),
            ("Direct tools", "a document instead of a click", "dashed", ("deliver.py", "browser/cdp.py")),
        ],
    ),
    (
        "4  ACTED",
        "on the window in front of you",
        [
            ("Element table", "role, name, box: a name, not a pixel", "solid", ("structure/elements.py",)),
            ("Reader", "the app's own tree, or the DOM", "solid", ("client/ax.py", "structure/uia_win.py")),
            ("Post the line", "an id, an ack, a staleness check", "solid", ("engine/sink.py", "engine/bridge.py", "engine/wire.py")),
            ("The client", "one socket, every line answered", "solid", ("client/app.py", "client/dispatch.py")),
            ("Input", "SendInput on the real desktop", "solid", ("client/win_input.py", "act/executor.py")),
            ("Capture", "mss, PrintWindow, BitBlt, DXGI", "solid", ("capture/backends.py", "capture/ladder.py")),
        ],
    ),
    (
        "5  SHOWN",
        "the pill, and only what happened",
        [
            ("Pill state", "the loop fills it as steps run", "dashed", ("live.py", "pill/model.py")),
            ("The eye", "one mark, seven drawings", "solid", ("pill/mark.py", "pill/draw.py")),
            ("Feed", "a posted line and its ack, as a step", "dashed", ("pill/feed.py",)),
            ("The window", "no focus, click-through, out of our capture", "solid", ("pill/win.py",)),
            ("The on-device recogniser", "Telugu and Hindi, weights on first use", "hollow", ("voice/swanada.py",)),
        ],
    ),
]

MARGIN = 34
GAP = 18
TOP = 128
ROW_H = 96
PANEL_PAD = 16


def escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def present(module: str) -> bool:
    """Whether the module a row names is in the tree, as a package or a file."""
    path = PACKAGE / module
    return path.is_file() or (path / "__init__.py").is_file()


def status(declared: str, modules: tuple[str, ...]) -> str:
    if declared == "hollow" or not modules:
        return declared
    missing = [module for module in modules if not present(module)]
    if missing:
        print(f"warning: {missing} not in the tree; the row drops to hollow", file=sys.stderr)
        return "hollow"
    return declared


def marker(kind: str, x: float, y: float) -> str:
    if kind == "solid":
        return f'<rect x="{x:.1f}" y="{y:.1f}" width="10" height="10" rx="2.4" fill="{INK}"/>'
    if kind == "dashed":
        return (
            f'<rect x="{x:.1f}" y="{y:.1f}" width="10" height="10" rx="2.4" fill="{BG}" '
            f'stroke="{INK}" stroke-width="1.5" stroke-dasharray="2.8 2"/>'
        )
    return (
        f'<rect x="{x:.1f}" y="{y:.1f}" width="10" height="10" rx="2.4" fill="none" '
        f'stroke="{MUTED}" stroke-width="1.3" stroke-dasharray="1.5 2.2"/>'
    )


def text_width_estimate(text: str, size: float, mono: bool = False) -> float:
    """A rough advance width, so a module list can be cut to the column."""
    return len(text) * size * (0.62 if mono else 0.55)


def fit(text: str, size: float, width: float, mono: bool = False) -> str:
    """Shorten a line to what the column can hold, saying that something was cut."""
    parts = text.split(", ")
    while parts and text_width_estimate(", ".join(parts), size, mono) > width:
        parts.pop()
    if not parts:
        return ""
    joined = ", ".join(parts)
    if len(parts) < len(text.split(", ")):
        joined += " +"
    return joined


def module_lines(modules: tuple[str, ...], size: float, width: float) -> list[str]:
    """The row's modules, on one line or two, never cut: a name is the whole point."""
    joined = ", ".join(modules)
    if text_width_estimate(joined, size, mono=True) <= width:
        return [joined]
    for split in range(1, len(modules)):
        first = ", ".join(modules[:split])
        second = ", ".join(modules[split:])
        if text_width_estimate(first, size, mono=True) <= width and text_width_estimate(second, size, mono=True) <= width:
            return [first, second]
    return [fit(joined, size, width, mono=True)]


def build() -> str:
    columns = len(ROWS)
    width = (W - MARGIN * 2 - GAP * (columns - 1)) / columns
    tallest = max(len(rows) for _, _, rows in ROWS)
    panel_h = PANEL_PAD * 2 + 44 + tallest * ROW_H
    height = TOP + panel_h + 116

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {height}" width="{W}" height="{height}" '
        'role="img" aria-label="Drishti end to end: heard, routed, decided, acted, shown">',
        "<defs>",
        f'<marker id="out" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
        f'orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="{ARROW}"/></marker>',
        "</defs>",
        f'<rect x="0" y="0" width="{W}" height="{height}" fill="{BG}"/>',
        f'<text x="{MARGIN}" y="52" font-family="{SANS}" font-size="25" font-weight="700" fill="{INK}">'
        "Drishti, end to end</text>",
        f'<text x="{MARGIN}" y="78" font-family="{SANS}" font-size="13.5" fill="{MUTED}">'
        "One instruction: heard, routed, decided, acted on the screen, and shown. Every name below is a file "
        "in this tree.</text>",
        f'<text x="{MARGIN}" y="100" font-family="{SANS}" font-size="13.5" fill="{MUTED}">'
        "The arrow out is a command; the arrow back is the client\u2019s acknowledgement, which is what ticks a "
        "step in the pill.</text>",
    ]

    for index, (title, subtitle, rows) in enumerate(ROWS):
        x = MARGIN + index * (width + GAP)
        parts.append(
            f'<rect x="{x:.1f}" y="{TOP}" width="{width:.1f}" height="{panel_h}" rx="13" '
            f'fill="{PANEL}" stroke="{PANEL_EDGE}"/>'
        )
        parts.append(
            f'<text x="{x + PANEL_PAD:.1f}" y="{TOP + 28}" font-family="{SANS}" font-size="11.5" '
            f'font-weight="700" letter-spacing="1.5" fill="{ACCENT}">{title}</text>'
        )
        parts.append(
            f'<text x="{x + PANEL_PAD:.1f}" y="{TOP + 45}" font-family="{SANS}" font-size="10.5" '
            f'fill="{MUTED}">{escape(subtitle)}</text>'
        )
        parts.append(
            f'<line x1="{x + PANEL_PAD:.1f}" y1="{TOP + 56}" x2="{x + width - PANEL_PAD:.1f}" '
            f'y2="{TOP + 56}" stroke="{PANEL_EDGE}" stroke-width="1.2"/>'
        )
        top = TOP + 62
        for name, sub, declared, modules in rows:
            kind = status(declared, modules)
            parts.append(marker(kind, x + PANEL_PAD, top + 3))
            parts.append(
                f'<text x="{x + PANEL_PAD + 18:.1f}" y="{top + 12}" font-family="{SANS}" font-size="12.5" '
                f'font-weight="700" fill="{INK}">{escape(name)}</text>'
            )
            parts.append(
                f'<text x="{x + PANEL_PAD + 18:.1f}" y="{top + 29}" font-family="{SANS}" font-size="10.5" '
                f'fill="{MUTED}">{escape(fit(sub, 10.5, width - PANEL_PAD * 2 - 20))}</text>'
            )
            for line_index, line in enumerate(module_lines(modules, 9.4, width - PANEL_PAD * 2 - 22)):
                parts.append(
                    f'<text x="{x + PANEL_PAD + 18:.1f}" y="{top + 46 + line_index * 12}" font-family="{MONO}" '
                    f'font-size="9.4" fill="{ACCENT}">{escape(line)}</text>'
                )
            top += ROW_H
        if index < columns - 1:
            y = TOP + 62 + ROW_H * 0.6
            parts.append(
                f'<line x1="{x + width + 3:.1f}" y1="{y - 4:.1f}" x2="{x + width + GAP - 3:.1f}" '
                f'y2="{y - 4:.1f}" stroke="{ARROW}" stroke-width="1.5" marker-end="url(#out)"/>'
            )
            parts.append(
                f'<line x1="{x + width + GAP - 3:.1f}" y1="{y + 8:.1f}" x2="{x + width + 3:.1f}" '
                f'y2="{y + 8:.1f}" stroke="{ARROW}" stroke-width="1.5" stroke-dasharray="3 2.4" '
                'marker-end="url(#out)"/>'
            )

    legend_y = TOP + panel_h + 40
    entries = [
        ("solid", "a CI job drives it on a real Windows desktop, every push"),
        ("dashed", "tests only: fakes, stubs or a simulated screen"),
        ("hollow", "written, not gated, and nothing drives it"),
    ]
    x = MARGIN
    for kind, label in entries:
        parts.append(marker(kind, x, legend_y - 10))
        parts.append(
            f'<text x="{x + 17}" y="{legend_y}" font-family="{SANS}" font-size="12" fill="{MUTED}">'
            f"{label}</text>"
        )
        x += 40 + len(label) * 6.4
    parts.append(
        f'<text x="{MARGIN}" y="{legend_y + 34}" font-family="{SANS}" font-size="11.5" fill="{MUTED}">'
        "Our loop in <tspan font-family='" + MONO + "'>engine/loop.py</tspan> is what a session runs; "
        "<tspan font-family='" + MONO + "'>server/dispatch.py</tspan> is the vendored loop it replaced, "
        "reached by name with <tspan font-family='" + MONO + "'>DRISHTI_ENGINE=vendored</tspan>.</text>"
    )
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def main() -> int:
    out = ROOT / "assets" / "architecture.svg"
    out.write_text(build(), encoding="utf-8")
    print(f"wrote {out.relative_to(ROOT)} ({out.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
