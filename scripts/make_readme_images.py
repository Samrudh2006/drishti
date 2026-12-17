"""The README's pictures, drawn by the code they are pictures of.

Nothing here draws a mark of its own. Every shape comes out of
`drishti.pill.draw` - `render_mark` for one mark in a box, `render_scaled` for a
whole pill - which is the same code the widget runs, so an image in the README
cannot drift from what ships. What this script adds is the canvas, the ground and
the labels: no retouching, no arrows drawn over a picture, no stand-in.

    python scripts/make_readme_images.py

Writes, under `assets/`:

    mark-size-ladder.png   the mark at 30, 60, 120 and 280 px, and 30 px at 4x
    states/seven-states.png  the seven states, in the order `pill/model.py` has them
    pill-panel.png         the plan panel in the two shapes a plan actually takes

The hero capture and the site capture are not made here: one is a photograph of a
Windows runner and the other of the site, and a drawing of either would be a lie.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image, ImageDraw

from drishti.pill.draw import font, render_mark, render_scaled
from drishti.pill.mark import MarkState, mark_from_phase
from drishti.pill.model import PHASES, PillModel
from drishti.pill.palette import CREAM, INK, rgb, rgba

ROOT = Path(__file__).resolve().parent.parent

INK_RGB = rgb(INK)
CREAM_RGB = rgb(CREAM)
DIM = rgba(CREAM, 150)
NOTE = rgba(CREAM, 118)

# The mark is the same drawing in every state, so the ladder uses the resting one.
RESTING = MarkState("idle")

LADDER_SIZES = (30, 60, 120, 280)


def _ground(size: tuple[int, int]) -> Image.Image:
    """A flat ink ground, the colour the pill draws its own marks on."""
    return Image.new("RGB", size, INK_RGB)


def _label(
    draw: ImageDraw.ImageDraw,
    xy: tuple[float, float],
    text: str,
    size: int = 15,
    fill: object = DIM,
    anchor: str = "mt",
) -> None:
    draw.text(xy, text, font=font(size), fill=fill, anchor=anchor)


def ladder(path: Path) -> Path:
    """The mark at four sizes on one baseline, then the smallest at 4x.

    The row is drawn 1:1 - a 30 px mark really is 30 px on the page - because the
    claim it has to carry is that the rim, the iris ring and the catchlight are
    still there when the mark is small. The 4x inset is the same 30 px render,
    enlarged with no interpolation, so what is in the inset is the pixels the pill
    would put on screen.
    """
    pad = 40
    gap = 46
    baseline = pad + LADDER_SIZES[-1]
    row_width = sum(LADDER_SIZES) + gap * (len(LADDER_SIZES) - 1)
    inset = LADDER_SIZES[0] * 4
    width = max(row_width, inset + 300) + pad * 2
    height = baseline + 34 + 40 + inset + pad

    canvas = _ground((width, height))
    draw = ImageDraw.Draw(canvas)

    x = float(pad)
    for size in LADDER_SIZES:
        tile = render_mark(RESTING, size=size)
        canvas.paste(tile, (int(round(x)), int(round(baseline - size))), tile)
        _label(draw, (x + size / 2, baseline + 10), f"{size} px")
        x += size + gap

    zoom_y = baseline + 44
    small = render_mark(RESTING, size=LADDER_SIZES[0])
    zoom = small.resize((inset, inset), Image.NEAREST)
    canvas.paste(zoom, (pad, int(zoom_y)), zoom)
    _label(draw, (pad + inset / 2, zoom_y + inset + 10), "30 px at 4x")
    draw.multiline_text(
        (pad + inset + 32, zoom_y + 6),
        "The same 30 px render, enlarged with no smoothing:\n"
        "the rim, the iris ring and the catchlight are all\n"
        "fractions of the box, so none of them falls below\n"
        "a pixel or turns into an outline at either end.",
        font=font(15),
        fill=NOTE,
        spacing=6,
    )
    canvas.save(path)
    return path


def states(path: Path) -> Path:
    """The seven states, left to right, in the order `pill/model.py` lists them.

    A still image can only show the shape and the colour of each state; the motion
    that separates two states sharing a drawing (Hold and Stopped, Confirm and Say)
    is in `pill/mark.py`, not here, and the caption says so rather than pretending
    a still shows it.
    """
    size = 64
    gap = 24
    pad = 34
    width = pad * 2 + len(PHASES) * size + (len(PHASES) - 1) * gap
    height = pad + size + 34 + pad
    canvas = _ground((width, height))
    draw = ImageDraw.Draw(canvas)

    x = float(pad)
    for phase in PHASES:
        tile = render_mark(MarkState(mark_from_phase(phase)), size=size)
        canvas.paste(tile, (int(x), pad), tile)
        _label(draw, (x + size / 2, pad + size + 10), phase, size=14)
        x += size + gap

    canvas.save(path)
    return path


def _panel_models() -> list[tuple[str, PillModel, float]]:
    """The two shapes a plan really takes, as `PillModel`s the tests also build.

    In flight: two steps acknowledged, the third running with a countdown, the
    fourth not started. Stopped: the third was refused, so it is failed with the
    client's own reason on its own line and nothing after it runs. Both are what
    `pill/feed.py` produces from posted lines and their acks; neither is arranged
    to show off a mark.
    """
    running = PillModel().plan(['open "Notepad"', 'type "release notes"', "press return", 'save "notes.txt"'])
    running.steps[0].took = 0.4
    running.steps[1].took = 0.9
    running.step_done(0)
    running.step_done(1)
    running.steps[2].due_at = 3.0
    # The clock the header prints is the model's own: `task_started` against the
    # render's synthetic clock. Nothing here is a measured run.
    running.task_started = -12.0

    stopped = PillModel().plan(['open "Notepad"', 'type "release notes"', "press return", 'save "notes.txt"'])
    stopped.steps[0].took = 0.4
    stopped.steps[1].took = 0.9
    stopped.step_done(0)
    stopped.step_done(1)
    stopped.step_done(2, failed=True)
    stopped.steps[2].reason = "the focused element is unknown - you did not confirm it, so nothing was done"
    stopped.task_started = -8.0
    return [("in flight", running, 0.0), ("a step refused", stopped, 0.0)]


def panel(path: Path) -> Path:
    """One pill per state, at 2x, on the ink ground, with nothing drawn over them."""
    scale = 2.0
    pad = 28
    models = _panel_models()
    rendered = [(label, render_scaled(model, scale=scale, at=at)) for label, model, at in models]

    width = max(image.width for _, image in rendered) + pad * 2
    height = pad + sum(image.height + 34 for _, image in rendered) + pad
    canvas = _ground((width, height))
    draw = ImageDraw.Draw(canvas)

    y = float(pad)
    for label, image in rendered:
        _label(draw, (pad, y), label, size=14, anchor="lt")
        y += 24
        canvas.paste(image, (pad, int(y)), image)
        y += image.height + 12

    canvas.save(path)
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description="Draw the README's pictures from the pill's own code.")
    parser.add_argument("--out", default=str(ROOT / "assets"), help="where to write them (default: assets/)")
    args = parser.parse_args()

    out = Path(args.out)
    (out / "states").mkdir(parents=True, exist_ok=True)
    for path in (
        ladder(out / "mark-size-ladder.png"),
        states(out / "states" / "seven-states.png"),
        panel(out / "pill-panel.png"),
    ):
        print(f"wrote {path.relative_to(ROOT)} ({path.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
