"""The README's pictures: his drawings, and the panel the code draws.

The state strip is his own files, opened and placed and never drawn: one image per
state, from `src/drishti/pill/assets/state-<state>.png`. Nothing in this script
draws a mark, reshapes one or recolours one; it scales his drawing down and puts it
on the ink ground.

The panel is rendered by `render_scaled()` from the same `PillModel` the tests
build, so the picture cannot drift from what ships. The captions and the ground are
the only things added.

    python scripts/make_readme_images.py

Writes, under `assets/`:

    states/seven-states.png  the seven states, in the order `pill/model.py` has them
    pill-panel.png           the plan panel in the two shapes a plan actually takes

The hero capture and the site capture are not made here: one is a photograph of a
Windows runner and the other of the site, and a drawing of either would be a lie.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image, ImageDraw

from drishti.pill.draw import artwork, font, ink_box, render_scaled
from drishti.pill.model import PHASES, PillModel
from drishti.pill.palette import CREAM, INK, rgb, rgba

ROOT = Path(__file__).resolve().parent.parent

INK_RGB = rgb(INK)
DIM = rgba(CREAM, 150)

# Which of his drawings each phase shows, in the order the model lists the phases.
STATE_FILES = {
    "hold": "state-hold.png",
    "listen": "state-listen.png",
    "confirm": "state-confirm.png",
    "say": "state-say.png",
    "plan": "state-plan.png",
    "stopped": "state-stopped.png",
    "error": "state-error.png",
}


def _ground(size: tuple[int, int]) -> Image.Image:
    """A flat ink ground, the colour the pill draws on."""
    return Image.new("RGB", size, INK_RGB)


def _label(draw: ImageDraw.ImageDraw, xy: tuple[float, float], text: str, size: int = 15, anchor: str = "mt") -> None:
    draw.text(xy, text, font=font(size), fill=DIM, anchor=anchor)


def place(canvas: Image.Image, name: str, centre: tuple[float, float], width: int) -> None:
    """His drawing, scaled so the drawing itself is `width` wide, centred.

    The file is a square canvas with the eye in a wide band across the middle, so
    the drawing's own width is what is set here: scaling the square instead is what
    made the eye a bead in a 26 px box.
    """
    source = artwork(name)
    ink = ink_box(name)
    factor = width / (ink[2] - ink[0])
    size = (max(1, round(source.width * factor)), max(1, round(source.height * factor)))
    image = source.resize(size, Image.Resampling.LANCZOS)
    left = int(round(centre[0] - (ink[0] + ink[2]) / 2 * factor))
    top = int(round(centre[1] - (ink[1] + ink[3]) / 2 * factor))
    canvas.paste(image, (left, top), image)


def states(path: Path) -> Path:
    """The seven states, left to right, in the order `pill/model.py` lists them."""
    width = 72
    gap = 40
    pad = 34
    span = pad * 2 + len(PHASES) * width + (len(PHASES) - 1) * gap
    height = pad + 34 + 34 + pad
    canvas = _ground((span, height))
    draw = ImageDraw.Draw(canvas)

    x = pad + width / 2
    for phase in PHASES:
        place(canvas, STATE_FILES[phase], (x, pad + 17), width)
        _label(draw, (x, pad + 40), phase, size=14)
        x += width + gap

    canvas.save(path)
    return path


def _panel_models() -> list[tuple[str, PillModel, float]]:
    """The two shapes a plan really takes, as `PillModel`s the tests also build.

    In flight: two steps acknowledged, the third running with a countdown, the
    fourth not started. Stopped: the third was refused, so it is failed with the
    client's own reason on its own line and nothing after it runs.
    """
    title = "open Notepad, then type the release notes"
    running = PillModel().plan(["open Notepad", "type the release notes", "press return", "save the file"])
    running.title = title
    running.steps[0].took = 0.4
    running.steps[1].took = 1.4
    running.step_done(0)
    running.step_done(1)
    running.steps[2].due_at = 3.0
    running.task_started = -12.0

    stopped = PillModel().plan(["open Notepad", "type the release notes", "press return", "save the file"])
    stopped.title = title
    stopped.steps[0].took = 0.4
    stopped.steps[1].took = 1.4
    stopped.step_done(0)
    stopped.step_done(1)
    stopped.step_done(2, failed=True)
    stopped.steps[2].reason = "the focused element is unknown, so nothing was typed"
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
    parser = argparse.ArgumentParser(description="Draw the README's pictures from his assets and the pill's own code.")
    parser.add_argument("--out", default=str(ROOT / "assets"), help="where to write them (default: assets/)")
    args = parser.parse_args()

    out = Path(args.out)
    (out / "states").mkdir(parents=True, exist_ok=True)
    for path in (
        states(out / "states" / "seven-states.png"),
        panel(out / "pill-panel.png"),
    ):
        print(f"wrote {path.relative_to(ROOT)} ({path.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
