"""What to draw, and where, when the ask is a picture in a paint app.

The ask this answers is his, word for word: "Nenu ippudu paint open CHESI mawa oka
donkey image veyyi ante em chestadi / Alanti intelligence add avvali" - open Paint,
and put a donkey on the canvas instead of flailing at it. A planner cannot answer
that one: it would have to invent a hundred coordinates, and a model that guesses
where a donkey's ear goes draws a scribble. So the decision is made here, in code,
and the lines that carry it out are the ordinary ones every client already draws:

    drag X1 Y1 X2 Y2

Two decisions live in this module, and only these two:

  what to draw   a subject named in the sentence becomes a figure: a set of
                 strokes in a unit square, so the same drawing fits a phone-sized
                 canvas and a 4K one. Every figure is ours, drawn as line art,
                 because a filled shape needs a fill tool and a brush width we do
                 not own on someone else's canvas.
  where          the canvas the paint window is showing becomes a rectangle, found
                 in the frame's own pixels rather than assumed from the window
                 size, and the figure is fitted inside it with its aspect kept.

Why `drag` and not one line per point: a `move` is a desktop action like any other
and the rate cap is 40 actions a minute (`engine/limits.py`), so a figure drawn as
freehand points would be cut off part-way through and leave half a donkey on the
canvas. One stroke is one action, and `MAX_STROKES` keeps a whole figure inside
what a minute allows with room for the `open` that came before it.

Nothing here posts input, opens a window or knows what a frame is. It answers three
questions - which figure, which rectangle, which lines - and `verify` answers a
fourth from two captures: did the ink land where the drawing said. The runner that
does the posting is `scripts/ci/paint_donkey.py` for the proof, and the session's
paint lane for a person's sentence.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable

# One point of a stroke, in whatever space the stroke is being read in.
Point = tuple[float, float]
Stroke = tuple[Point, ...]

# How many straight strokes one drawing may cost, and why that number: a stroke is
# one `drag`, a `drag` is one action, and the cap is 40 actions in any 60 seconds
# (`engine/limits.py`). A whole donkey is 36, which leaves the four actions a
# drawing needs around it - the `open` that put the paint app on screen, a click on
# a colour - inside the same minute. Two figures asked for inside one minute is the
# one case this does not cover: the second is cut off at the cap, and `verify` says
# so from the pixels rather than reporting a half-drawn animal as done.
MAX_STROKES = 36

# The margin left inside the canvas, as a fraction of its shorter side: a figure
# drawn edge to edge looks like it overflowed, and the pointer needs room to land.
MARGIN = 0.08

# A canvas has to be at least this big to be worth drawing on, in pixels. Smaller
# than this is a colour swatch or a thumbnail, not the page a person draws on.
MIN_CANVAS = 160


@dataclass(frozen=True)
class Line:
    """One stroke of a figure: the points it passes through, in unit space."""

    points: Stroke
    # A stroke the figure survives without: the eye, the tail's tuft. Dropped first
    # when a figure has to be simplified to fit the budget, because losing an eye
    # leaves a donkey and losing a leg leaves something else.
    optional: bool = False


@dataclass(frozen=True)
class Figure:
    """A subject this module knows how to draw."""

    name: str
    lines: tuple[Line, ...]
    # The words he might use for it, in the four languages he talks in. Matched as
    # whole words, longest first, so "gadidha" does not have to be spelled one way.
    aliases: tuple[str, ...] = ()

    @property
    def strokes(self) -> int:
        return sum(max(0, len(line.points) - 1) for line in self.lines)

    def box(self) -> tuple[float, float, float, float]:
        """The figure's own bounding box in unit space: x0, y0, x1, y1."""
        xs = [x for line in self.lines for x, _ in line.points]
        ys = [y for line in self.lines for _, y in line.points]
        return min(xs), min(ys), max(xs), max(ys)


# --------------------------------------------------------------------- the figures
#
# Drawn side on, facing right, in a unit square: x grows right, y grows down. Line
# art only, and every stroke is one the pointer can make in a single press-drag-lift
# - a leg is one line down and one across, never a curve that doubles back.

DONKEY = Figure(
    name="donkey",
    aliases=("donkey", "ass", "burro", "gadidha", "gaadida", "gadida", "gaadidha", "గాడిద", "गधा"),
    lines=(
        # the back, from the rump over the barrel to the withers
        Line(((0.14, 0.47), (0.26, 0.43), (0.40, 0.42), (0.52, 0.45))),
        # the rump, down to the hind leg
        Line(((0.14, 0.47), (0.11, 0.56), (0.14, 0.65))),
        # the belly, from the hind leg to the chest
        Line(((0.14, 0.65), (0.32, 0.67), (0.54, 0.64))),
        # the chest and the front of the neck, up to the throat
        Line(((0.54, 0.64), (0.57, 0.54), (0.60, 0.44), (0.60, 0.37))),
        # the crest of the neck, from the withers to the poll
        Line(((0.52, 0.45), (0.56, 0.38), (0.60, 0.32))),
        # the head: poll, forehead, brow, the bridge of the nose, the muzzle, the
        # chin, the jaw and the throat. Deep at the cheek and narrow at the nose,
        # which is the shape that reads as a donkey rather than as a horse.
        Line(
            (
                (0.60, 0.32),
                (0.66, 0.27),
                (0.74, 0.29),
                (0.82, 0.35),
                (0.84, 0.40),
                (0.78, 0.43),
                (0.68, 0.42),
                (0.60, 0.37),
                (0.60, 0.32),
            )
        ),
        # the near ear: long, and the thing that makes it a donkey
        Line(((0.63, 0.29), (0.60, 0.13), (0.66, 0.28))),
        # the far ear, behind it
        Line(((0.68, 0.29), (0.70, 0.12), (0.72, 0.29))),
        # the near foreleg and its foot
        Line(((0.50, 0.65), (0.49, 0.78), (0.53, 0.88))),
        # the far foreleg
        Line(((0.44, 0.66), (0.42, 0.79), (0.39, 0.88))),
        # the near hind leg and its foot
        Line(((0.20, 0.65), (0.23, 0.78), (0.21, 0.88))),
        # the far hind leg
        Line(((0.28, 0.66), (0.29, 0.79), (0.33, 0.88))),
        # the tail
        Line(((0.14, 0.51), (0.09, 0.60), (0.11, 0.72))),
        # the eye
        Line(((0.73, 0.34), (0.75, 0.35), (0.73, 0.36))),
    ),
)

CAT = Figure(
    name="cat",
    aliases=("cat", "kitten", "pilli", "billi", "పిల్లి", "बिल्ली"),
    lines=(
        # the back, from the tail to the shoulders
        Line(((0.16, 0.48), (0.30, 0.44), (0.46, 0.44), (0.58, 0.48))),
        # the rump
        Line(((0.16, 0.48), (0.14, 0.60))),
        # the belly
        Line(((0.14, 0.60), (0.32, 0.64), (0.52, 0.62))),
        # the chest and the front of the neck
        Line(((0.52, 0.62), (0.58, 0.52), (0.60, 0.44))),
        # the head: a round face with a flat front
        Line(
            (
                (0.58, 0.44),
                (0.62, 0.34),
                (0.72, 0.30),
                (0.80, 0.34),
                (0.82, 0.42),
                (0.78, 0.48),
                (0.66, 0.48),
                (0.58, 0.44),
            )
        ),
        # the two ears, upright and pointed
        Line(((0.63, 0.33), (0.62, 0.22), (0.69, 0.29))),
        Line(((0.73, 0.29), (0.79, 0.20), (0.80, 0.32))),
        # the whiskers on the near side
        Line(((0.82, 0.42), (0.90, 0.40)), optional=True),
        Line(((0.82, 0.44), (0.90, 0.45)), optional=True),
        # the near foreleg and the far one
        Line(((0.56, 0.62), (0.55, 0.74), (0.58, 0.84), (0.63, 0.85))),
        Line(((0.48, 0.63), (0.47, 0.76), (0.44, 0.85), (0.39, 0.86))),
        # the near hind leg and the far one
        Line(((0.20, 0.60), (0.23, 0.74), (0.21, 0.84), (0.26, 0.85))),
        Line(((0.30, 0.62), (0.31, 0.76), (0.34, 0.85), (0.39, 0.86))),
        # the tail, standing up behind
        Line(((0.15, 0.55), (0.08, 0.46), (0.07, 0.34))),
    ),
)

HOUSE = Figure(
    name="house",
    aliases=("house", "home", "illu", "ఇల్లు", "घर"),
    lines=(
        # the walls
        Line(((0.20, 0.50), (0.20, 0.85), (0.80, 0.85), (0.80, 0.50))),
        # the roof, both slopes and the ridge
        Line(((0.12, 0.52), (0.50, 0.18), (0.88, 0.52))),
        # the door
        Line(((0.42, 0.85), (0.42, 0.66), (0.58, 0.66), (0.58, 0.85))),
        # a window either side
        Line(((0.26, 0.60), (0.36, 0.60), (0.36, 0.70), (0.26, 0.70), (0.26, 0.60))),
        Line(((0.64, 0.60), (0.74, 0.60), (0.74, 0.70), (0.64, 0.70), (0.64, 0.60))),
        # the chimney
        Line(((0.66, 0.36), (0.66, 0.26), (0.74, 0.26), (0.74, 0.42))),
    ),
)

STAR = Figure(
    name="star",
    aliases=("star", "nakshatram", "చుక్క", "तारा"),
    lines=(
        Line(
            (
                (0.50, 0.10),
                (0.61, 0.39),
                (0.92, 0.39),
                (0.67, 0.57),
                (0.76, 0.88),
                (0.50, 0.69),
                (0.24, 0.88),
                (0.33, 0.57),
                (0.08, 0.39),
                (0.39, 0.39),
                (0.50, 0.10),
            )
        ),
    ),
)

FIGURES: tuple[Figure, ...] = (DONKEY, CAT, HOUSE, STAR)
BY_NAME: dict[str, Figure] = {f.name: f for f in FIGURES}

# A drawing verb, in the four languages. A figure named without one of these is a
# subject being talked about ("the donkey in that photo"), not a request to draw it.
DRAW_VERBS = (
    "draw",
    "drawing",
    "sketch",
    "paint",
    "veysi",
    "veyyi",
    "veyyandi",
    "gey",
    "geyye",
    "chey",
    "cheyyi",
    "gisi",
    "బరాయి",
    "వేయి",
    "गाड़",
    "बनाओ",
)

# The paint apps this can drive, by the name a person says and the executable that
# starts them. Windows 11's Paint is `mspaint`; the classic one is the same exe.
PAINT_APPS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("paint", "mspaint", "ms paint", "paint 3d"), "mspaint"),
    (("xpaint",), "xpaint"),
    (("kolourpaint",), "kolourpaint"),
)


@dataclass(frozen=True)
class Rect:
    """A rectangle in pixels: the canvas, or where the ink landed."""

    x: int
    y: int
    w: int
    h: int

    @property
    def right(self) -> int:
        return self.x + self.w

    @property
    def bottom(self) -> int:
        return self.y + self.h

    @property
    def empty(self) -> bool:
        return self.w <= 0 or self.h <= 0

    def as_tuple(self) -> tuple[int, int, int, int]:
        return self.x, self.y, self.w, self.h


@dataclass(frozen=True)
class Drawing:
    """A figure placed on a canvas: what to draw, in the pixels to draw it in."""

    subject: str
    canvas: Rect
    strokes: tuple[Stroke, ...]
    # What was given up to fit the budget, said out loud rather than quietly: a
    # drawing that lost a leg should not be reported as the whole figure.
    dropped: int = 0
    simplified: bool = False

    @property
    def segments(self) -> int:
        return sum(max(0, len(stroke) - 1) for stroke in self.strokes)

    def box(self) -> Rect:
        xs = [x for stroke in self.strokes for x, _ in stroke]
        ys = [y for stroke in self.strokes for _, y in stroke]
        return Rect(int(min(xs)), int(min(ys)), int(max(xs) - min(xs)), int(max(ys) - min(ys)))

    def commands(self) -> list[str]:
        """The lines that draw it, one `drag` per straight piece of every stroke."""
        out: list[str] = []
        for stroke in self.strokes:
            for (x1, y1), (x2, y2) in zip(stroke, stroke[1:]):
                if (x1, y1) == (x2, y2):
                    continue
                out.append(f"drag {int(round(x1))} {int(round(y1))} {int(round(x2))} {int(round(y2))}")
        return out


# ------------------------------------------------------------------- which figure


def _word(text: str) -> str:
    """A whole word, in any script. `\b` is ASCII-only in Python's `re`, so a Telugu
    verb written with it never matched and the sentence fell through to the planner."""
    return r"(?<!\w)" + re.escape(text) + r"(?!\w)"


def _words(text: str) -> list[str]:
    return re.findall(r"[\w\u0900-\u097F\u0C00-\u0C7F]+", text.lower())


def subject(text: str) -> Figure | None:
    """The figure a sentence names, or None.

    Whole words only, and the longest alias wins: "ass" inside "glass" is not a
    donkey, and "paint" as a verb is not the app when a figure is being asked for.
    """
    said = set(_words(text))
    best: tuple[int, Figure] | None = None
    for figure in FIGURES:
        for alias in (figure.name,) + figure.aliases:
            key = alias.lower()
            if " " in key:
                if key in text.lower():
                    candidate = len(key)
                else:
                    continue
            elif key in said:
                candidate = len(key)
            else:
                continue
            if best is None or candidate > best[0]:
                best = (candidate, figure)
    return best[1] if best else None


def asked(text: str) -> bool:
    """Whether the sentence is a request to draw, rather than a mention of a thing.

    A drawing verb, or the paint app itself named as the place: "paint lo donkey"
    is a request even without "veyyi", because nobody names the app otherwise.
    """
    low = text.lower()
    if any(re.search(_word(v), low) for v in DRAW_VERBS):
        return True
    return app_for(text) is not None and subject(text) is not None


def app_for(text: str) -> str | None:
    """The paint app the sentence names, as the executable that starts it."""
    low = text.lower()
    for names, exe in PAINT_APPS:
        if any(re.search(_word(n), low) for n in names):
            return exe
    return None


@dataclass(frozen=True)
class Request:
    """A sentence that asks for a picture: the figure, and the app to draw it in."""

    subject: Figure
    app: str


def request(text: str) -> Request | None:
    """The paint request a sentence makes, or None to leave it to the planner."""
    figure = subject(text)
    if figure is None or not asked(text):
        return None
    return Request(figure, app_for(text) or PAINT_APPS[0][1])


# --------------------------------------------------------------------- where to draw


def page_colour(image: Any, rect: Rect | None = None) -> tuple[int, int, int]:
    """The colour of the page: the commonest colour in the picture, or in `rect`.

    Read rather than assumed. Paint's page is white, the classic X11 paint app's is
    black until a picture is loaded, and a themed page is neither; the ink is
    whatever is not this colour, so this is what makes the check work on all three
    instead of only on the one the module was written against.
    """
    import numpy as np

    pixels = np.asarray(image.convert("RGB"), dtype=np.uint8)
    if rect is not None:
        pixels = pixels[rect.y : rect.bottom, rect.x : rect.right]
    if pixels.size == 0:
        return (255, 255, 255)
    quantised = (pixels // 8).astype(np.int32)
    packed = (quantised[..., 0] << 16) | (quantised[..., 1] << 8) | quantised[..., 2]
    values, counts = np.unique(packed, return_counts=True)
    common = int(values[int(counts.argmax())])
    return ((common >> 16) & 0xFF) * 8, ((common >> 8) & 0xFF) * 8, (common & 0xFF) * 8


def _common_colours(image: Any, count: int = 4) -> list[tuple[int, int, int]]:
    """The commonest colours in a picture, commonest first."""
    import numpy as np

    pixels = np.asarray(image.convert("RGB"), dtype=np.uint8)
    quantised = (pixels // 8).astype(np.int32)
    packed = (quantised[..., 0] << 16) | (quantised[..., 1] << 8) | quantised[..., 2]
    values, counts = np.unique(packed, return_counts=True)
    order = np.argsort(-counts)[:count]
    return [
        (((int(values[i]) >> 16) & 0xFF) * 8, ((int(values[i]) >> 8) & 0xFF) * 8, (int(values[i]) & 0xFF) * 8)
        for i in order
    ]


def _flat_region(flat: Any) -> Rect | None:
    """The biggest band of rows that are almost all `flat`, and the columns inside it."""
    import numpy as np

    rows = flat.mean(axis=1) > 0.55
    top, height = _longest(rows)
    if height < MIN_CANVAS:
        return None
    band = flat[top : top + height]
    left, width = _longest(band.mean(axis=0) > 0.55)
    if width < MIN_CANVAS:
        return None
    # Trim to the flat colour itself: a themed border or a grid line inside the band
    # is not part of the page, and the figure should not be fitted to it.
    inside = flat[top : top + height, left : left + width]
    ys = np.flatnonzero(inside.any(axis=1))
    xs = np.flatnonzero(inside.any(axis=0))
    if ys.size == 0 or xs.size == 0:
        return None
    return Rect(left + int(xs[0]), top + int(ys[0]), int(xs[-1] - xs[0]) + 1, int(ys[-1] - ys[0]) + 1)


def _longest(values: Any) -> tuple[int, int]:
    """The longest run of True in a boolean row, as (start, length)."""
    best = (0, 0)
    start = None
    for i, value in enumerate(values):
        if value and start is None:
            start = i
        elif not value and start is not None:
            if i - start > best[1]:
                best = (start, i - start)
            start = None
    if start is not None and len(values) - start > best[1]:
        best = (start, len(values) - start)
    return best


def canvas(image: Any, within: Rect | None = None) -> Rect | None:
    """The page inside a paint window, found in the picture rather than assumed.

    `image` is a PIL image of the screen (or of the window). A paint app fills its
    page with one flat colour and surrounds it with chrome, so the page is the
    biggest rectangle that is one colour throughout - and its size is not something
    to guess from the window's own size, because the toolbar is as tall as the theme
    makes it and the window can be any shape.

    The colour is read from the picture rather than assumed to be white: a dark page
    is a page too, and the paint app's own new canvas is black. The few commonest
    colours are each tried and the largest region wins, so a chrome that covers more
    of the screen than the page does cannot be mistaken for the page.

    Returns None when there is no such region, and the caller says so instead of
    drawing on whatever it found.
    """
    import numpy as np

    if within is not None:
        image = image.crop((within.x, within.y, within.right, within.bottom))
        offset_x, offset_y = within.x, within.y
    else:
        offset_x = offset_y = 0
    pixels = np.asarray(image.convert("RGB"), dtype=np.uint8)
    if pixels.ndim != 3 or pixels.shape[0] < MIN_CANVAS or pixels.shape[1] < MIN_CANVAS:
        return None
    best: Rect | None = None
    for red, green, blue in _common_colours(image):
        flat = (
            (np.abs(pixels[..., 0].astype(np.int16) - red) <= 12)
            & (np.abs(pixels[..., 1].astype(np.int16) - green) <= 12)
            & (np.abs(pixels[..., 2].astype(np.int16) - blue) <= 12)
        )
        found = _flat_region(flat)
        if found is not None and (best is None or found.w * found.h > best.w * best.h):
            best = found
    if best is None:
        return None
    return Rect(best.x + offset_x, best.y + offset_y, best.w, best.h)


# ------------------------------------------------------------------------ fitting


def _simplify(points: Stroke, tolerance: float) -> Stroke:
    """Douglas-Peucker: the same line with the points that carry it and no others."""
    if len(points) < 3 or tolerance <= 0:
        return points
    (x1, y1), (x2, y2) = points[0], points[-1]
    dx, dy = x2 - x1, y2 - y1
    length = (dx * dx + dy * dy) ** 0.5
    worst, index = -1.0, 0
    for i, (x, y) in enumerate(points[1:-1], 1):
        if length == 0:
            distance = ((x - x1) ** 2 + (y - y1) ** 2) ** 0.5
        else:
            distance = abs(dy * (x - x1) - dx * (y - y1)) / length
        if distance > worst:
            worst, index = distance, i
    if worst <= tolerance:
        return (points[0], points[-1])
    left = _simplify(points[: index + 1], tolerance)
    right = _simplify(points[index:], tolerance)
    return left[:-1] + right


def _scaled(figure: Figure, rect: Rect, margin: float) -> tuple[Stroke, ...]:
    """The figure's strokes in `rect` pixels, aspect kept."""
    x0, y0, x1, y1 = figure.box()
    span_x, span_y = max(x1 - x0, 1e-6), max(y1 - y0, 1e-6)
    inset = margin * min(rect.w, rect.h)
    room_w, room_h = max(1.0, rect.w - 2 * inset), max(1.0, rect.h - 2 * inset)
    scale = min(room_w / span_x, room_h / span_y)
    # Centred in the canvas, not hung from the top left corner.
    offset_x = rect.x + (rect.w - span_x * scale) / 2
    offset_y = rect.y + (rect.h - span_y * scale) / 2
    strokes: list[Stroke] = []
    for line in figure.lines:
        strokes.append(
            tuple(
                (
                    offset_x + (x - x0) * scale,
                    offset_y + (y - y0) * scale,
                )
                for x, y in line.points
            )
        )
    return tuple(strokes)


def plan(
    figure: Figure,
    rect: Rect,
    *,
    margin: float = MARGIN,
    budget: int = MAX_STROKES,
) -> Drawing:
    """Place `figure` on `rect`, inside the stroke budget.

    Over budget, the optional strokes go first (an eye, a whisker, a tuft), then
    each stroke is simplified as far as it can be while still being that stroke.
    A figure that still does not fit is drawn anyway, as far as it can be, and the
    drawing says how much of it was given up - refusing to draw at all would be
    worse than a donkey without its tuft.
    """
    if rect.empty:
        raise ValueError("no canvas to draw on")
    kept = list(figure.lines)
    dropped = 0
    strokes = _scaled(figure, rect, margin)
    tolerance = 0.0
    while sum(max(0, len(s) - 1) for s in strokes) > budget:
        optional = [i for i, line in enumerate(kept) if line.optional]
        if optional:
            kept.pop(optional[-1])
            dropped += 1
            strokes = _scaled(_figure_of(figure, kept), rect, margin)
            continue
        tolerance += 0.5
        if tolerance > 40:
            break
        strokes = tuple(_simplify(stroke, tolerance) for stroke in strokes)
    return Drawing(
        subject=figure.name,
        canvas=rect,
        strokes=strokes,
        dropped=dropped,
        simplified=tolerance > 0,
    )


def _figure_of(figure: Figure, lines: Iterable[Line]) -> Figure:
    return Figure(name=figure.name, lines=tuple(lines), aliases=figure.aliases)


# ----------------------------------------------------------------------- verifying


@dataclass(frozen=True)
class Painted:
    """What two captures say about a drawing: did the ink land where it was planned."""

    ok: bool
    strokes: int  # polylines in the drawing
    segments: int  # straight pieces, which is what the coverage is counted over
    drawn: int  # segments that have ink along them
    missing: tuple[int, ...]  # strokes with no ink at all
    ink: int
    box: Rect | None
    wanted: Rect
    reason: str
    # Ink the drawing did not ask for: a tool highlight, a repainted edge, a pointer left
    # on the page. Counted and reported, and deliberately unable to move `box`.
    stray: int = 0


def verify(before: Any, after: Any, drawing: Drawing, *, tolerance: int = 5, covered: float = 0.9) -> Painted:
    """Whether `after` shows `drawing` drawn on the canvas `before` showed.

    The test is the ink itself, not that the screen changed: a pixel counts as this
    drawing's ink when it was the page's colour before and is not after, which is
    what a brush leaves. The page's colour is read from the capture (`page_colour`),
    so white ink on a black page passes the same test as black ink on a white one.
    Each planned segment is then sampled along its length and has to find ink within
    `tolerance` pixels, so a scribble somewhere on the canvas does not pass for a
    donkey.

    `covered` is how much of the figure has to be there: all of it, less a tenth for
    the pointer's own rounding and a page that moved a pixel under it.
    """
    import numpy as np

    canvas_rect = drawing.canvas
    box = (canvas_rect.x, canvas_rect.y, canvas_rect.right, canvas_rect.bottom)
    before_rgb = np.asarray(before.convert("RGB"), dtype=np.int16)
    after_rgb = np.asarray(after.convert("RGB"), dtype=np.int16)
    if before_rgb.shape[:2] != after_rgb.shape[:2]:
        return Painted(
            False, len(drawing.strokes), 0, 0, (), 0, None, drawing.box(), "the two captures are different sizes"
        )
    height, width = before_rgb.shape[:2]
    if box[2] > width or box[3] > height or box[0] < 0 or box[1] < 0:
        return Painted(
            False, len(drawing.strokes), 0, 0, (), 0, None, drawing.box(), "the canvas is outside the capture"
        )
    was = before_rgb[box[1] : box[3], box[0] : box[2]]
    now = after_rgb[box[1] : box[3], box[0] : box[2]]
    red, green, blue = page_colour(before, canvas_rect)
    page = np.array([red, green, blue], dtype=np.int16)
    ink = (np.abs(now - page).max(axis=2) > 60) & (np.abs(was - page).max(axis=2) <= 20)
    count = int(ink.sum())
    if count == 0:
        return Painted(False, len(drawing.strokes), 0, 0, (), 0, None, drawing.box(), "no ink appeared on the canvas")
    # The box is measured inside the planned figure's own rectangle, not across the whole
    # page. On 20 December the figure's 36 strokes all had ink and the run still failed,
    # because the box was taken over every changed pixel in the page and one changed line
    # at the page's edge - a tool highlight, a repainted border - stretched it from the
    # figure to the page's corners. What the check is asked is whether the figure is where
    # the figure was planned, so the region it looks in comes from the plan and from
    # nothing else: the two rectangles cannot disagree because there is only one.
    wanted_box = drawing.box()
    reach = 2 * tolerance
    local_x0 = max(0, wanted_box.x - canvas_rect.x - reach)
    local_y0 = max(0, wanted_box.y - canvas_rect.y - reach)
    local_x1 = min(ink.shape[1], wanted_box.right - canvas_rect.x + reach)
    local_y1 = min(ink.shape[0], wanted_box.bottom - canvas_rect.y + reach)
    explained = ink[local_y0:local_y1, local_x0:local_x1]
    stray = int(count - int(explained.sum()))
    if not int(explained.sum()):
        # Ink on the page and none of it on the figure is the same verdict as no ink at
        # all, and it has to be said rather than indexed into.
        return Painted(
            False,
            len(drawing.strokes),
            0,
            0,
            (),
            count,
            None,
            drawing.box(),
            f"the ink is not on the planned figure; {stray} of its pixels are elsewhere on the page",
            stray,
        )
    rows = np.flatnonzero(explained.any(axis=1))
    cols = np.flatnonzero(explained.any(axis=0))
    landed = Rect(
        canvas_rect.x + local_x0 + int(cols[0]),
        canvas_rect.y + local_y0 + int(rows[0]),
        int(cols[-1] - cols[0]) + 1,
        int(rows[-1] - rows[0]) + 1,
    )
    height, width = ink.shape
    drawn = 0
    segments = 0
    missing: list[int] = []
    for index, stroke in enumerate(drawing.strokes):
        found = False
        for (x1, y1), (x2, y2) in zip(stroke, stroke[1:]):
            if (x1, y1) == (x2, y2):
                continue
            segments += 1
            hit = False
            steps = max(2, int(max(abs(x2 - x1), abs(y2 - y1)) / 2))
            for step in range(steps + 1):
                px = int(round(x1 + (x2 - x1) * step / steps)) - canvas_rect.x
                py = int(round(y1 + (y2 - y1) * step / steps)) - canvas_rect.y
                x0, x1c = max(0, px - tolerance), min(width, px + tolerance + 1)
                y0, y1c = max(0, py - tolerance), min(height, py + tolerance + 1)
                if x0 >= x1c or y0 >= y1c:
                    continue
                if ink[y0:y1c, x0:x1c].any():
                    hit = True
                    break
            if hit:
                drawn += 1
                found = True
        if not found:
            missing.append(index)
    if not drawn:
        return Painted(
            False,
            len(drawing.strokes),
            segments,
            0,
            tuple(missing),
            count,
            landed,
            drawing.box(),
            "the ink is not on the planned strokes",
            stray,
        )
    share = drawn / max(1, segments)
    wanted = drawing.box()
    # The ink's own box has to agree with the planned one: a figure drawn a canvas
    # away is not this figure, however many of its strokes landed somewhere.
    slack = max(tolerance * 2, int(0.06 * max(wanted.w, wanted.h)))
    drifted = (
        abs(landed.x - wanted.x) > slack
        or abs(landed.y - wanted.y) > slack
        or abs(landed.right - wanted.right) > slack
        or abs(landed.bottom - wanted.bottom) > slack
    )
    if share < covered:
        reason = f"{segments - drawn} of {segments} strokes left no ink"
        return Painted(False, len(drawing.strokes), segments, drawn, tuple(missing), count, landed, wanted, reason)
    if drifted:
        return Painted(
            False,
            len(drawing.strokes),
            segments,
            drawn,
            tuple(missing),
            count,
            landed,
            wanted,
            "the ink landed away from the planned figure",
            stray,
        )
    return Painted(
        True,
        len(drawing.strokes),
        segments,
        drawn,
        tuple(missing),
        count,
        landed,
        wanted,
        "the figure is on the canvas",
        stray,
    )


def describe(drawing: Drawing) -> str:
    """One line for a person: what was drawn, where, and what it cost."""
    given_up = []
    if drawing.dropped:
        given_up.append(f"{drawing.dropped} detail{'s' if drawing.dropped > 1 else ''} left out")
    if drawing.simplified:
        given_up.append("the outline simplified")
    tail = f" ({', '.join(given_up)})" if given_up else ""
    return (
        f"a {drawing.subject} on the canvas at {drawing.canvas.w}x{drawing.canvas.h}, {drawing.segments} strokes{tail}"
    )


# ------------------------------------------------------------------- from a frame
#
# A session sees the screen as `Frame`s: a JPEG and the pixel size the model was
# shown. These three read a frame the same way the proof script reads a capture, so
# the lane and the proof check the same thing rather than two similar things.


class PaintError(RuntimeError):
    """The paint app did not give us a page to draw on."""


def image_of(frame: Any) -> Any:
    """The frame's pixels, as a PIL image in the frame's own pixel space."""
    from io import BytesIO

    from PIL import Image

    return Image.open(BytesIO(frame.jpeg)).convert("RGB")


def page_in_frame(frame: Any) -> Rect | None:
    """The page in a frame, or None when the frame shows no paint window's page."""
    try:
        return canvas(image_of(frame))
    except Exception:
        return None


def from_frame(frame: Any, request: Request, *, budget: int = MAX_STROKES) -> Drawing:
    """The drawing for `request`, planned on the page the frame shows."""
    image = image_of(frame)
    rect = canvas(image)
    if rect is None:
        raise PaintError(f"no page in the frame: {request.app} is not showing a canvas")
    return plan(request.subject, rect, budget=budget)


def verify_frames(before: Any, after: Any, drawing: Drawing) -> Painted:
    """`verify` over two frames, so a session can check its own work from the screen."""
    return verify(image_of(before), image_of(after), drawing)
