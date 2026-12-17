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
