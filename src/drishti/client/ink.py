"""The client's drawing layer: a drawing line becomes ink at the right place.

The brain writes a drawing line in the frame it showed the model. The person is looking
at a screen of a different size, so every point has to be converted before anything is
painted, and the conversion is the whole risk: a stroke in the wrong place is worse than
no stroke at all, because it says something the brain did not say. So this module does
the arithmetic and nothing else, and a line it cannot read produces no ink rather than a
guess.

What it returns is in screen pixels, ready for the painter. Nothing here draws, and
nothing here needs Windows.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

# Where each verb's numbers are. A verb not named here has no geometry to move.
_POINTS: dict[str, tuple[str, ...]] = {
    "box": ("x", "y"),
    "highlight": ("x", "y"),
    "ellipse": ("x", "y"),
    "erase": ("x", "y"),
    "circle": ("x", "y"),
    "line": ("x1", "y1", "x2", "y2"),
    "arrow": ("x1", "y1", "x2", "y2"),
    "step": ("x", "y"),
    "pen": ("x", "y"),
    "marker": ("x", "y"),
    "label": ("x", "y"),
    "card": ("x", "y"),
    "text": ("x", "y"),
    "answer": ("x", "y"),
}
_SIZES: dict[str, tuple[str, ...]] = {
    "box": ("w", "h"),
    "highlight": ("w", "h"),
    "ellipse": ("w", "h"),
    "erase": ("w", "h"),
}


@dataclass(frozen=True)
class Ink:
    """One drawing line, in screen pixels, with the words that go with it."""

    verb: str
    args: dict[str, Any]
    text: str = ""


@dataclass(frozen=True)
class Refused:
    """Why nothing was drawn. A refusal is a sentence, never silence."""

    reason: str
    detail: str = ""


@dataclass
class _Scale:
    sx: float
    sy: float
    ox: int
    oy: int

    def point(self, x: float, y: float) -> tuple[int, int]:
        return (round(self.ox + x * self.sx), round(self.oy + y * self.sy))

    @property
    def radius(self) -> float:
        return min(self.sx, self.sy)


def _scale(frame: tuple[int, int], screen: tuple[int, int, int, int]) -> _Scale:
    """How the frame the model saw maps onto the screen a person is looking at.

    `screen` is (x, y, width, height) of the virtual desktop, so a second monitor to the
    left of the first is a negative origin rather than a wrong picture.
    """
    frame_w, frame_h = frame
    sx_origin, sy_origin, screen_w, screen_h = screen
    if frame_w <= 0 or frame_h <= 0:
        return _Scale(1.0, 1.0, sx_origin, sy_origin)
    return _Scale(screen_w / frame_w, screen_h / frame_h, sx_origin, sy_origin)


def _split(text: str) -> tuple[str, str]:
    head = ""
    index = 0
    while index < len(text) and (text[index].isalpha() or text[index] == "_"):
        head += text[index]
        index += 1
    return head.lower(), text[index:].strip()


def plan(
    line_text: str,
    *,
    frame: tuple[int, int],
    screen: tuple[int, int, int, int],
    in_bounds: Callable[[int, int], bool] | None = None,
    command_cls: Any = None,
) -> Ink | Refused | None:
    """The ink for one drawing line, or why there is none.

    None means the line was prose rather than a drawing ("Label the field"), which the
    brain sends as a sentence and the client must not paint.
    """
    from drishti import draw as draw_module
    from drishti.engine.commands import Command

    verb_word, rest = _split((line_text or "").strip())
    if not verb_word:
        return Refused("the line does not start with a verb")
    inside = in_bounds or (lambda _x, _y: True)
    parsed = draw_module.parse(
        verb_word,
        verb_word,
        rest,
        line_text,
        0,
        inside,
        frame,
        None,
        command_cls or Command,
    )
    if parsed is None:
        return None
    if isinstance(parsed, draw_module.Bad):
        return Refused("the line is not a drawing I can read", parsed.reason)
    if getattr(parsed, "rejected", None) is not None or type(parsed).__name__ == "Rejected":
        return Refused("the drawing was refused", str(getattr(parsed, "reason", "")))
    verb = str(getattr(parsed, "verb", "") or "")
    args = dict(getattr(parsed, "args", {}) or {})
    scale = _scale(frame, screen)
    out: dict[str, Any] = {}
    points = _POINTS.get(verb, ())
    for index in range(0, len(points), 2):
        key_x, key_y = points[index], points[index + 1]
        if key_x in args and key_y in args:
            out[key_x], out[key_y] = scale.point(float(args[key_x]), float(args[key_y]))
    for key in _SIZES.get(verb, ()):
        if key in args:
            out[key] = round(float(args[key]) * (scale.sx if key == "w" else scale.sy))
    if "r" in args:
        out["r"] = round(float(args["r"]) * scale.radius)
    if "pts" in args:
        out["pts"] = [list(scale.point(float(x), float(y))) for x, y in args["pts"]]
    if "moves" in args:
        # Moves are deltas from the start point, so they scale but do not move.
        out["moves"] = [
            [round(float(dx) * scale.sx), round(float(dy) * scale.sy)] for dx, dy in args["moves"]
        ]
    for key, value in args.items():
        if key not in out:
            out[key] = value
    return Ink(verb=verb, args=out, text=str(args.get("text", "") or getattr(parsed, "raw", "")))


def render(ink: Ink, size: tuple[int, int]) -> Any:
    """The ink as a transparent picture the size of the screen.

    Drawn with the product's own palette so the ink looks like the pill rather than like
    a screenshot annotation: kumkum for the stroke, a cream halo under it so a box stays
    legible over a dark window, and a translucent wash for a highlight. Every primitive
    is drawn where `plan()` put it, in screen pixels.
    """
    from PIL import Image, ImageDraw

    from drishti.pill.palette import CREAM, INK, KUMKUM, rgba
    from drishti.pill.draw import font

    stroke = rgba(KUMKUM, 255)
    halo = rgba(CREAM, 210)
    wash = rgba(KUMKUM, 60)
    width = max(2, round(min(size) / 400))
    image = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    args = ink.args
    verb = ink.verb

    def box() -> tuple[int, int, int, int]:
        x, y = int(args.get("x", 0)), int(args.get("y", 0))
        return (x, y, x + int(args.get("w", 0)), y + int(args.get("h", 0)))

    def twice(shape: str, draw_fn: Any) -> None:
        draw_fn(halo, width + 2)
        draw_fn(stroke, width)

    if verb in ("box", "erase"):
        twice(verb, lambda colour, w: draw.rounded_rectangle(box(), radius=6, outline=colour, width=w))
    elif verb == "highlight":
        draw.rounded_rectangle(box(), radius=6, fill=wash)
        draw.rounded_rectangle(box(), radius=6, outline=stroke, width=width)
    elif verb == "ellipse":
        twice(verb, lambda colour, w: draw.ellipse(box(), outline=colour, width=w))
    elif verb == "circle":
        x, y, r = int(args.get("x", 0)), int(args.get("y", 0)), int(args.get("r", 0))
        twice(verb, lambda colour, w: draw.ellipse((x - r, y - r, x + r, y + r), outline=colour, width=w))
    elif verb in ("line", "underline"):
        points = [(int(args["x1"]), int(args["y1"])), (int(args["x2"]), int(args["y2"]))] if "x1" in args else [
            (int(args.get("x", 0)), int(args.get("y", 0))),
            (int(args.get("x", 0)) + int(args.get("w", 0)), int(args.get("y", 0))),
        ]
        twice(verb, lambda colour, w: draw.line(points, fill=colour, width=w))
    elif verb == "arrow":
        start = (int(args["x1"]), int(args["y1"]))
        end = (int(args["x2"]), int(args["y2"]))
        twice(verb, lambda colour, w: draw.line([start, end], fill=colour, width=w))
        _arrowhead(draw, start, end, stroke, halo, width)
    elif verb in ("stroke", "pen", "marker"):
        points = [(int(x), int(y)) for x, y in args.get("pts", [])] or _pen_points(args)
        if len(points) > 1:
            twice(verb, lambda colour, w: draw.line(points, fill=colour, width=w, joint="curve"))
    elif verb in ("step", "label", "card", "text", "answer"):
        x, y = int(args.get("x", 0)), int(args.get("y", 0))
        said = ink.text or str(args.get("text", ""))
        face = font(max(12, round(min(size) / 46)))
        if said:
            left, top, right, bottom = draw.textbbox((x, y), said, font=face)
            draw.rounded_rectangle((left - 8, top - 6, right + 8, bottom + 6), radius=6, fill=rgba(CREAM, 235), outline=stroke, width=width)
            draw.text((x, y), said, font=face, fill=rgba(INK, 255))
    return image


def _pen_points(args: dict[str, Any]) -> list[tuple[int, int]]:
    """A pen's absolute points, from its start and its scaled deltas."""
    x, y = int(args.get("x", 0)), int(args.get("y", 0))
    points = [(x, y)]
    for dx, dy in args.get("moves", []):
        x, y = x + int(dx), y + int(dy)
        points.append((x, y))
    return points


def _arrowhead(draw: Any, start: tuple[int, int], end: tuple[int, int], stroke: Any, halo: Any, width: int) -> None:
    """A head at the end that points the way the line goes."""
    import math

    angle = math.atan2(end[1] - start[1], end[0] - start[0])
    length = max(10, width * 6)
    for colour, w in ((halo, width + 2), (stroke, width)):
        for side in (math.pi / 7, -math.pi / 7):
            tip = (end[0] - length * math.cos(angle + side), end[1] - length * math.sin(angle + side))
            draw.line([end, tip], fill=colour, width=w)
