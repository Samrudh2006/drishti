"""Drawing on the screen while it explains.

An arrow at the right thing is worth a paragraph, and this is the cheapest
capability in the whole product because the overlay already exists: a click-through
always-on-top window with `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)`, so
what we draw is invisible to our own screenshots. The model never sees its own ink,
which means an annotation can never pollute the frame it is reasoning about.

Shapes are resolved against the element tree, not against guessed coordinates: a
circle goes around the rectangle UI Automation reported for that element, and an
arrow ends at that rectangle's edge. When the element is not on screen, there is no
shape - we do not point at where something used to be.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Callable, Sequence

from PIL import Image, ImageDraw, ImageFont

from .brand import INK as _BRAND_INK, rgb
from .structure.elements import Element, Rect

# From the brand palette: marigold reads at 7.87:1 on ink, so it is the ink of
# annotation. Every stroke gets a thin dark halo so it stays visible on a white
# document as well as on a dark editor.
MARIGOLD = (233, 161, 59, 255)
INK = (*rgb(_BRAND_INK), 235)
KUMKUM = (194, 64, 46, 255)

SHAPE_KINDS = ("circle", "box", "arrow", "label", "underline")


@dataclass(frozen=True)
class Shape:
    """One annotation, in screen pixels."""

    kind: str
    rect: Rect | None = None
    start: tuple[int, int] | None = None
    end: tuple[int, int] | None = None
    text: str = ""
    colour: tuple[int, int, int, int] = MARIGOLD

    def __post_init__(self) -> None:
        if self.kind not in SHAPE_KINDS:
            raise ValueError(f"unknown shape {self.kind!r}")


@dataclass
class Annotation:
    """The set of shapes for one explanation, and how long they stay up."""

    shapes: list[Shape] = field(default_factory=list)
    seconds: float = 6.0

    def __bool__(self) -> bool:
        return bool(self.shapes)


# ---------------------------------------------------------------------------
# Resolving an instruction to shapes
# ---------------------------------------------------------------------------

_VERBS = {
    "circle": ("circle", "round", "encircle", "గుండ్రం", "గోల"),
    "box": ("box", "square", "rectangle", "outline", "బాక్స్"),
    "arrow": ("arrow", "point", "pointing", "show me where", "బాణం"),
    "underline": ("underline", "under", "కింద"),
    "label": ("label", "write", "note", "రాయి"),
}


def _verb_in(text: str) -> str:
    for kind, words in _VERBS.items():
        for word in words:
            if re.search(r"\b%s\b" % re.escape(word), text) if word.isascii() else word in text:
                return kind
    return ""


def resolve_element(phrase: str, elements: Sequence[Element]) -> Element | None:
    """The element a phrase names, by name first, then by role words.

    The longest name match wins, so "the Save button" picks Save over "Save as".
    """
    words = [word for word in re.findall(r"[A-Za-z0-9]+", phrase.lower()) if len(word) > 2]
    best: tuple[int, Element] | None = None
    for element in elements:
        label = element.label().lower()
        if not label or element.rect is None:
            continue
        if label in phrase.lower():
            score = 100 + len(label)
        else:
            score = sum(1 for word in words if word in label)
        if score and (best is None or score > best[0]):
            best = (score, element)
    return best[1] if best else None


def _inset(rect: Rect, pad: int) -> Rect:
    return Rect(rect.x - pad, rect.y - pad, rect.width + pad * 2, rect.height + pad * 2)


def shapes_for(
    instruction: str,
    elements: Sequence[Element],
    *,
    pad: int = 8,
    size: tuple[int, int] | None = None,
) -> Annotation:
    """Turn "circle the error and point at Retry" into shapes.

    One verb per clause, resolved in order, so a two-part instruction gives two
    shapes. A clause that names nothing on screen gives no shape rather than a
    guess.
    """
    text = (instruction or "").strip()
    if not text:
        return Annotation()
    clauses = [part.strip() for part in re.split(r"\band\b|,|;|then", text) if part.strip()]
    shapes: list[Shape] = []
    for clause in clauses:
        kind = _verb_in(clause.lower())
        if not kind:
            continue
        target = resolve_element(clause, elements)
        if target is None or target.rect is None:
            continue
        rect = target.rect
        if kind in ("circle", "box", "underline"):
            shapes.append(Shape(kind, rect=_inset(rect, pad)))
        elif kind == "arrow":
            # The arrow ends on the edge it approaches, so the head touches the
            # target instead of landing inside it.
            start = (rect.x - 160, rect.y + rect.height + 60)
            end = (rect.x + rect.width // 2, rect.y + rect.height)
            if size is not None:
                # An arrow that starts off the screen has no tail, so the start is
                # kept inside the frame and moved to the other side if needed.
                width, height = size
                if start[1] >= height:
                    start = (rect.x - 160, rect.y - 60)
                    end = (rect.x + rect.width // 2, rect.y)
                start = (max(0, min(width - 1, start[0])), max(0, min(height - 1, start[1])))
            shapes.append(Shape("arrow", start=start, end=end))
        elif kind == "label":
            label = _label_text(clause) or target.label()[:24]
            shapes.append(Shape("label", rect=Rect(rect.x, max(0, rect.y - 40), rect.width, 32), text=label))
    return Annotation(shapes)


def _label_text(clause: str) -> str:
    quoted = re.search(r"[\"']([^\"']+)[\"']", clause)
    if quoted:
        return quoted.group(1)[:40]
    after = re.search(r"\b(?:label|write|note)\b\s+(.+)$", clause, re.IGNORECASE)
    if after:
        words = after.group(1).split()
        kept = [word for word in words if word.lower() not in ("on", "at", "the", "this", "here")]
        return " ".join(kept)[:40]
    return ""


# ---------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for name in ("DejaVuSans-Bold.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _arrow_head(
    draw: ImageDraw.ImageDraw,
    start: tuple[int, int],
    end: tuple[int, int],
    colour: tuple[int, int, int, int],
    width: int,
) -> None:
    """A filled triangle at the tip, so the head is crisp at any angle."""
    angle = math.atan2(end[1] - start[1], end[0] - start[0])
    length = 12 + width * 3
    spread = 0.38
    left = (
        end[0] - length * math.cos(angle - spread),
        end[1] - length * math.sin(angle - spread),
    )
    right = (
        end[0] - length * math.cos(angle + spread),
        end[1] - length * math.sin(angle + spread),
    )
    draw.polygon([end, left, right], fill=colour)


def _shorten(start: tuple[int, int], end: tuple[int, int], by: int) -> tuple[int, int]:
    """A point `by` pixels back from `end`, along the line from `start`."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = math.hypot(dx, dy) or 1.0
    if length <= by:
        return start
    return (int(end[0] - dx / length * by), int(end[1] - dy / length * by))


def render(annotation: Annotation, size: tuple[int, int]) -> Image.Image:
    """The overlay image: transparent everywhere except the ink."""
    image = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    for shape in annotation.shapes:
        width = 4
        if shape.rect is not None and shape.kind in ("circle", "box"):
            box = (shape.rect.x, shape.rect.y, shape.rect.x + shape.rect.width, shape.rect.y + shape.rect.height)
            # A dark halo first, so the stroke reads on a white page too.
            if shape.kind == "circle":
                # A wide, flat target (a line of text) reads better as a rounded
                # box than as a very thin ellipse, which looks like a mistake.
                wide = shape.rect.width > shape.rect.height * 4
                if wide:
                    draw.rounded_rectangle(box, radius=shape.rect.height // 2, outline=INK, width=width + 3)
                    draw.rounded_rectangle(box, radius=shape.rect.height // 2, outline=shape.colour, width=width)
                else:
                    draw.ellipse(box, outline=INK, width=width + 3)
                    draw.ellipse(box, outline=shape.colour, width=width)
            else:
                draw.rounded_rectangle(box, radius=10, outline=INK, width=width + 3)
                draw.rounded_rectangle(box, radius=10, outline=shape.colour, width=width)
        elif shape.kind == "underline" and shape.rect is not None:
            y = shape.rect.y + shape.rect.height
            draw.line([(shape.rect.x, y), (shape.rect.x + shape.rect.width, y)], fill=INK, width=width + 3)
            draw.line([(shape.rect.x, y), (shape.rect.x + shape.rect.width, y)], fill=shape.colour, width=width)
        elif shape.kind == "arrow" and shape.start and shape.end:
            shaft = _shorten(shape.start, shape.end, 6)
            draw.line([shape.start, shaft], fill=INK, width=width + 3)
            draw.line([shape.start, shaft], fill=shape.colour, width=width)
            _arrow_head(draw, shape.start, shape.end, INK, width + 3)
            _arrow_head(draw, shape.start, shape.end, shape.colour, width)
        elif shape.kind == "label" and shape.rect is not None and shape.text:
            font = _font(20)
            left, top, right, bottom = draw.textbbox((0, 0), shape.text, font=font)
            pad = 8
            label_box = (
                float(shape.rect.x),
                float(shape.rect.y),
                float(shape.rect.x + (right - left) + pad * 2),
                float(shape.rect.y + (bottom - top) + pad * 2),
            )
            draw.rounded_rectangle(label_box, radius=8, fill=INK)
            draw.text(
                (label_box[0] + pad, label_box[1] + pad - top),
                shape.text,
                font=font,
                fill=shape.colour,
            )
    return image


def ink_pixels(image: Image.Image) -> int:
    """How many pixels carry ink. Used by the tests, and by the fade-out."""
    alpha = image.getchannel("A")
    histogram = alpha.histogram()
    # Bin 0 is fully transparent, so every other bin is ink.
    return sum(histogram[1:])


# ---------------------------------------------------------------------------
# Showing it
# ---------------------------------------------------------------------------


class Painter:
    """Draws on the overlay, and takes it back down.

    `show` is injected: on Windows it is the capture-excluded layered window, and
    in a test it is a recorder. That is the whole reason this is testable here -
    the drawing is ordinary PIL, and the window is one call.
    """

    def __init__(
        self,
        show: Callable[[Image.Image], None],
        hide: Callable[[], None],
        *,
        size: tuple[int, int] = (1920, 1080),
    ) -> None:
        self._show = show
        self._hide = hide
        self.size = size
        self.shown: list[Image.Image] = []

    def draw(self, annotation: Annotation) -> Image.Image:
        """Put the shapes up. An empty annotation clears instead of showing a blank frame."""
        if not annotation:
            self.clear()
            return Image.new("RGBA", self.size, (0, 0, 0, 0))
        image = render(annotation, self.size)
        self._show(image)
        self.shown.append(image)
        return image

    def clear(self) -> None:
        self._hide()
        self.shown.clear()

    def explain_with(self, explanation: Sequence[str], annotation: Annotation) -> None:
        """The two things together: the words, and the ink. Words come first."""
        self.draw(annotation)
        self.words = list(explanation)

    words: list[str] = []
