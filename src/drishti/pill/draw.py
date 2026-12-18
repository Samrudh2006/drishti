"""Drawing the pill.

The same function draws the widget on screen and the design preview image, which
is why the preview can be trusted as a picture of the real thing: it is the real
drawing code, at the real geometry and colours, only supersampled for a clean
edge.

The pill is a panel, not a strip. Its rows are fixed and in a fixed order, so the
same thing is in the same place every time it appears:

* the **header**: the mark, the product's name, the state in one word, and the
  settings affordance;
* the **voice row**: the microphone, the line you say or the line it says, and
  the hotkey as a key badge;
* the **mode row**: the three modes the client can run in, one segmented track
  with the active one filled, and one line under it saying what that mode
  actually does to the person's machine;
* the **task**: "Now", the task in the user's words, the elapsed time, Stop, and
  one row per step with its own time.

Everything is drawn from shapes: the microphone, the waveform, the stop control,
the key badge, the gear. There is no image asset to ship, and nothing here needs
a display.
"""

from __future__ import annotations


import math
from functools import lru_cache
from pathlib import Path


from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .mark import MarkState
from .model import KEY_CAPS, MODES, PillModel, step_time
from .palette import CREAM, rgba
from .theme import PillTheme

_FONT_CANDIDATES = (
    ("C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/segoeuib.ttf"),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ("/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf", "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf"),
)


@lru_cache(maxsize=32)
def font(size: int, bold: bool = False, family: str = "") -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """The first available UI font, or Pillow's built-in one."""
    candidates = list(_FONT_CANDIDATES)
    if family:
        candidates.insert(0, (f"C:/Windows/Fonts/{family.lower().replace(' ', '')}.ttf", ""))
    for regular, bold_path in candidates:
        path = bold_path if bold and bold_path else regular
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            continue
    try:
        return ImageFont.load_default(size)
    except TypeError:  # Pillow < 10.1
        return ImageFont.load_default()


FontLike = ImageFont.FreeTypeFont | ImageFont.ImageFont


def fit_text(draw: ImageDraw.ImageDraw, text: str, use_font: FontLike, max_width: float) -> str:
    """Cut a line with an ellipsis so it fits the space it has."""
    if max_width <= 0 or not text:
        return ""
    if draw.textlength(text, font=use_font) <= max_width:
        return text
    ellipsis = "\u2026"
    low, high = 0, len(text)
    while low < high:
        mid = (low + high + 1) // 2
        if draw.textlength(text[:mid] + ellipsis, font=use_font) <= max_width:
            low = mid
        else:
            high = mid - 1
    return text[:low].rstrip() + ellipsis


def text_width(text: str, size: int, bold: bool = False) -> float:
    """How wide a line is at this point size, without needing a draw object.

    The panel's shape depends on how long its longest line is - the row that
    carries a transcript is two lines tall when one line will not hold it - and
    the layout is decided before anything is drawn. Measuring through the same
    font cache keeps the layout and the drawing from disagreeing.
    """
    try:
        return float(font(size, bold).getlength(text))
    except Exception:  # pragma: no cover - a font object that cannot measure
        return len(text) * size * 0.55


def wrap_text(text: str, size: int, max_width: float, max_lines: int = 2, bold: bool = False) -> list[str]:
    """The words in as few lines as fit, cut with an ellipsis past `max_lines`."""
    words = (text or "").split()
    if not words:
        return []
    lines: list[str] = []
    current = ""
    for index, word in enumerate(words):
        trial = f"{current} {word}".strip()
        if not current or text_width(trial, size, bold) <= max_width:
            current = trial
            continue
        lines.append(current)
        current = word
        if len(lines) == max_lines:
            rest = " ".join(words[index:])
            lines[-1] = fit_text_width(lines[-1] + " " + rest, size, max_width, bold)
            return lines
    if current:
        lines.append(current)
    return lines


def fit_text_width(text: str, size: int, max_width: float, bold: bool = False) -> str:
    """Cut one line with an ellipsis, measured without a draw object."""
    if max_width <= 0 or not text:
        return ""
    if text_width(text, size, bold) <= max_width:
        return text
    ellipsis = "\u2026"
    low, high = 0, len(text)
    while low < high:
        mid = (low + high + 1) // 2
        if text_width(text[:mid] + ellipsis, size, bold) <= max_width:
            low = mid
        else:
            high = mid - 1
    return text[:low].rstrip() + ellipsis


def _rounded(size: tuple[int, int], radius: int) -> Image.Image:
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), radius=radius, fill=255)
    return mask


def _draw_mic(draw: ImageDraw.ImageDraw, box: tuple[float, float, float, float], theme: PillTheme, muted: bool) -> None:
    """A microphone drawn from three shapes, crossed out when muted."""
    x0, y0, x1, y1 = box
    w = x1 - x0
    h = y1 - y0
    colour = theme.icon_muted if muted else theme.icon_body
    width = max(1, int(round(1.5 * theme.scale)))
    # capsule
    capsule_w = w * 0.42
    capsule = (x0 + (w - capsule_w) / 2, y0 + h * 0.04, x0 + (w + capsule_w) / 2, y0 + h * 0.58)
    draw.rounded_rectangle(capsule, radius=capsule_w / 2, fill=colour)
    # the cradle
    draw.arc((x0 + w * 0.12, y0 + h * 0.22, x1 - w * 0.12, y0 + h * 0.78), start=20, end=160, fill=colour, width=width)
    # stem and base
    draw.line((x0 + w / 2, y0 + h * 0.78, x0 + w / 2, y0 + h * 0.94), fill=colour, width=width)
    draw.line((x0 + w * 0.3, y0 + h * 0.96, x0 + w * 0.7, y0 + h * 0.96), fill=colour, width=width)
    if muted:
        draw.line((x0 + w * 0.06, y0 + h * 0.08, x1 - w * 0.06, y1 - h * 0.08), fill=theme.icon_muted, width=width + 1)


# His artwork, placed rather than drawn. The eye on its white tile is the app
# icon he made; the seven state marks are the set he generated for the pill's
# states. Nothing here redraws, recolours, reshapes or animates them: they are
# opened once and pasted into the box the layout gives them.
ASSETS = Path(__file__).with_name("assets")
TILE = "drishti-tile.png"
# The panel's ground: the sky he sent, under a scrim sampled from its own deep
# plum. The flat ink underneath is the fallback for a build that ships without it.
GROUND = ASSETS / "sky.jpg"
GROUND_SCRIM = (0x1D, 0x1A, 0x4C, 190)
STATE_MARKS: dict[str, str] = {
    "hold": "state-hold.png",
    "listen": "state-listen.png",
    "confirm": "state-confirm.png",
    "say": "state-say.png",
    "plan": "state-plan.png",
    "stopped": "state-stopped.png",
    "error": "state-error.png",
}
# Which of his drawings a step row shows. A step that has not run is his eye at
# rest, dimmed; one that is running is the arc above the lid; one that finished
# is the settled lid; one that failed is the red-rust rim.
STEP_ART: dict[str, str] = {"pending": "hold", "running": "plan", "done": "confirm", "failed": "error"}


@lru_cache(maxsize=16)
def artwork(name: str) -> Image.Image:
    """One of his images, opened once. The alpha is his; nothing is keyed again here."""
    return Image.open(ASSETS / name).convert("RGBA")


@lru_cache(maxsize=16)
def ink_box(name: str) -> tuple[int, int, int, int]:
    """Where the drawing actually sits on its canvas, read from its own alpha.

    Every asset is a 506 px square with the drawing in a wide band across the
    middle: 460 x 241 for the settled eye, 460 x 288 for the plan's arc. Sizing a
    box on that square spends most of the box on margin, which is how his eye
    ended up 24 by 13 in a 26 px box. The box is sized on this instead.
    """
    source = artwork(name)
    return source.getchannel("A").getbbox() or (0, 0, source.width, source.height)


def _draw_artwork(
    draw: ImageDraw.ImageDraw,
    name: str,
    box: tuple[float, float, float, float],
    alpha: int = 255,
    fit: str = "box",
) -> None:
    """Place his artwork in a box, keeping its proportions and its own colours.

    The drawing is never stretched, recoloured or reshaped, and it is only ever
    scaled down. `fit` says what the box's width means: "box" fits the whole canvas
    into the box, which is right for the square tile; "ink" fits the drawing itself
    to the box's width, which is right for a row mark, where the box is the eye's
    own shape rather than the square around it.
    """
    x0, y0, x1, y1 = box
    width = max(1, int(round(x1 - x0)))
    height = max(1, int(round(y1 - y0)))
    source = artwork(name)
    ink = ink_box(name)
    if fit == "ink":
        factor = width / (ink[2] - ink[0])
    else:
        factor = min(width / source.width, height / source.height)
    size = (max(1, round(source.width * factor)), max(1, round(source.height * factor)))
    image = source.resize(size, Image.Resampling.LANCZOS) if size != source.size else source
    if alpha < 255:
        faded = image.copy()
        faded.putalpha(faded.getchannel("A").point(lambda value: value * alpha // 255))
        image = faded
    # The drawing's own centre goes to the box's centre, not the canvas's: the
    # margins are not part of what he drew.
    left = int(round((x0 + x1) / 2 - (ink[0] + ink[2]) / 2 * factor))
    top = int(round((y0 + y1) / 2 - (ink[1] + ink[3]) / 2 * factor))
    canvas = getattr(draw, "_image", None) or getattr(draw, "im", None)
    if canvas is None:  # pragma: no cover - an ImageDraw from somewhere else
        raise RuntimeError("the artwork needs the image the draw was made on")
    canvas.paste(image, (left, top), image)


def _draw_mark(
    draw: ImageDraw.ImageDraw,
    box: tuple[float, float, float, float],
    theme: PillTheme,
    state: MarkState,
) -> None:
    """His drawing for the state, placed in the box and scaled down to it.

    There is no shape drawn here. The seven states are his seven drawings, they
    are still pictures, and the only thing this function decides is which file
    and how big: the drawing keeps its own proportions and its own colours, and
    it is never stretched, recoloured or reshaped to fit.
    """
    _draw_artwork(draw, STATE_MARKS.get(state.phase, STATE_MARKS["hold"]), box, fit="box")



def _draw_wave(
    draw: ImageDraw.ImageDraw, model: PillModel, theme: PillTheme, left: float, mid_y: float, bars: int | None = None
) -> None:
    bar_w = theme.wave_width * theme.scale
    gap = theme.wave_gap * theme.scale
    min_h = theme.wave_min * theme.scale
    max_h = theme.wave_max * theme.scale
    colour = theme.wave_idle_colour if model.is_still() else theme.wave_colour
    levels = model.levels[-model.bars :][-(bars or model.bars) :]
    for i, value in enumerate(levels):
        height = max(min_h, max_h * max(0.0, min(1.0, value)))
        x = left + i * (bar_w + gap)
        # A bar at the floor is a dash, not a dot: a fully rounded stub the width
        # of the bar reads as a dotted line and makes the meter look like a
        # barcode instead of a level.
        radius = bar_w / 2 if height > bar_w * 1.5 else bar_w * 0.25
        draw.rounded_rectangle(
            (x, mid_y - height / 2, x + bar_w, mid_y + height / 2),
            radius=radius,
            fill=colour,
        )


def _draw_camera(draw: ImageDraw.ImageDraw, theme: PillTheme, cx: float, cy: float) -> None:
    """A small camera mark: a body with a lens, drawn from shapes."""
    size = theme.camera_size * theme.scale
    body = (cx - size / 2, cy - size * 0.32, cx + size / 2, cy + size * 0.32)
    draw.rounded_rectangle(
        body, radius=theme.inner_radius * theme.scale, outline=theme.camera_colour, width=max(1, int(2 * theme.scale))
    )
    # the lens
    radius = size * 0.20
    draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=theme.camera_colour)
    # the little viewfinder bump
    draw.rectangle((cx - size * 0.12, body[1] - size * 0.16, cx + size * 0.12, body[1]), fill=theme.camera_colour)


def _draw_gear(draw: ImageDraw.ImageDraw, theme: PillTheme, box: tuple[float, float, float, float]) -> None:
    """The settings affordance: a cog, drawn as one outlined polygon and a hole.

    At 16 px a gear has to be a shape, not a ring with spokes: eight thin spokes
    read as a sun at this size. The outline is a polygon that alternates between
    the tooth radius and the root radius, so the teeth are part of the silhouette
    and the hole in the middle is what says "this turns".
    """
    x0, y0, x1, y1 = box
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    outer = min(x1 - x0, y1 - y0) / 2
    root = outer * 0.72
    points: list[tuple[float, float]] = []
    teeth = 8
    for index in range(teeth):
        angle = 2 * math.pi * index / teeth
        half = 2 * math.pi / teeth / 4
        for radius, offset in ((outer, -half), (outer, half), (root, 2 * half)):
            points.append((cx + math.cos(angle + offset) * radius, cy + math.sin(angle + offset) * radius))
    draw.polygon(points, outline=theme.gear, width=max(1, int(round(1.3 * theme.scale))))
    hole = outer * 0.28
    draw.ellipse((cx - hole, cy - hole, cx + hole, cy + hole), outline=theme.gear, width=max(1, int(round(1.3 * theme.scale))))


def _draw_stop(draw: ImageDraw.ImageDraw, theme: PillTheme, cx: float, cy: float, height: float | None = None) -> None:
    size = theme.stop_size * theme.scale
    box = (cx - size / 2, cy - size / 2, cx + size / 2, cy + size / 2)
    draw.rounded_rectangle(box, radius=size * 0.28, outline=theme.stop_colour, width=max(1, int(2 * theme.scale)))
    inner = size * 0.30
    draw.rounded_rectangle(
        (cx - inner / 2, cy - inner / 2, cx + inner / 2, cy + inner / 2), radius=size * 0.08, fill=theme.stop_colour
    )


def _clock(seconds: float) -> str:
    seconds = max(0, int(seconds))
    return f"{seconds // 60}:{seconds % 60:02d}"


def more_line(model: PillModel, rows: list[dict[str, float]]) -> str | None:
    """The "+N more" line, or None when there is nothing behind the rows drawn.

    A line that says zero more is noise under a card that already shows every row
    it has, so the count is the difference between the steps and the rows that
    were actually drawn, and a zero count is no line at all.
    """
    count = len(model.steps) - len(rows)
    if count <= 0:
        return None
    return f"+{count} step" if count == 1 else f"+{count} steps"


def reason_width(theme: PillTheme) -> float:
    """The width a row's reason gets: from the text column to the card's right pad."""
    return theme.width - theme.padding_x * 4 - theme.row_mark_w - 8


def title_width(model: PillModel, theme: PillTheme) -> float:
    """The width the task's name gets: the card, less its padding, the clock, Stop, and the gaps.

    The clock's widest form is reserved rather than the one showing, so the name
    wraps the same way in the layout and in the drawing, and a clock that ticks
    over does not rewrap the line under the reader. Stop is reserved only while it
    is drawn: a stopped run offers no way out of a run that already ended.
    """
    pad = theme.padding_x
    clock_right = theme.width - pad - pad
    if model.phase == "plan" and not model.is_stopped():
        clock_right -= theme.stop_w + 10
    # The clock is measured at the size it is drawn, then put back into theme units:
    # the width and the padding are theme units and do not move with the scale.
    clock_w = text_width("00:00", theme.size("clock")) / theme.scale
    return clock_right - (pad + pad) - 8 - clock_w


def title_lines(model: PillModel, theme: PillTheme) -> list[str]:
    """The task's name, wrapped on words to two lines and cut with an ellipsis past that.

    The column is a theme-unit length and the font is a device-pixel size, so the
    column is scaled before it is measured against: measuring a 36 px font against
    a 246 unit column wraps the name into half the card and cuts it while the
    right third of the header sits empty. The unit mistake only shows above 125%,
    which is why it survived the scale sweep the panel tests already ran.
    """
    return wrap_text(
        model.task_line(),
        theme.size("title"),
        title_width(model, theme) * theme.scale,
        max_lines=theme.title_lines_max,
        bold=True,
    )


def head_height(model: PillModel, theme: PillTheme) -> float:
    """The Now card's head: tall enough for the name's lines, never shorter than one.

    The head already has room for one line, so a second line costs only the part of
    it that did not exist: two lines need 36 and the head is 30, which is six pixels
    at 100%, not a whole second line's worth of padding.
    """
    lines = title_lines(model, theme)
    if not lines:
        return float(theme.now_head_h)
    return max(float(theme.now_head_h), len(lines) * float(theme.title_line_h))


def first_title_cy(model: PillModel, theme: PillTheme) -> float:
    """The first title line's centre, in theme units below the card's own padding.

    The block of lines is centred in the head, so one line sits where it always did
    and two lines sit one line's height apart around it.
    """
    lines = title_lines(model, theme) or [""]
    block = len(lines) * theme.title_line_h
    top = (head_height(model, theme) - block) / 2
    return top + theme.title_line_h / 2


def reason_lines(text: str, theme: PillTheme) -> list[str]:
    """A failed row's reason, wrapped to the width its own words get.

    Three lines is a ceiling, not a cut: the reasons the client sends are one
    sentence, and the row grows with every line it takes.
    """
    return wrap_text(text, theme.size("note"), reason_width(theme) * theme.scale, max_lines=3)


def _draw_row_marker(draw: ImageDraw.ImageDraw, state: str, cx: float, cy: float, scale: float, theme: PillTheme) -> None:
    """A row shows his drawing for the row's state, and nothing moves.

    A row is a line of a list, not a second place for the mark to live: it is a
    still picture, chosen by the state, and the pill's own phases never reach it.
    A step that has not run is the same eye dimmed rather than a different glyph,
    because "waiting" is quieter, not another drawing.
    """
    w = theme.px_row_mark()
    h = theme.px_row_mark_h()
    box = (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
    _draw_artwork(
        draw,
        STATE_MARKS[STEP_ART.get(state, "hold")],
        box,
        150 if state == "pending" else 255,
        fit="ink",
    )


# --- where every row sits ----------------------------------------------------
# One function decides the panel's shape. The drawing code reads it and the tests
# read it, so "the rows do not overlap", "the panel is as tall as it says" and
# "the words fit" are questions about data rather than about a screenshot. Every
# number is in device-independent pixels; the caller multiplies by the scale.


def voice_line_width(theme: PillTheme) -> float:
    """How much of the voice row the words get, in device-independent pixels.

    The microphone and its ring take the left, the key badge the right, and the
    words get what is between them. When the badge is not on the row - because
    the row is carrying something the run said rather than the invitation - the
    words get the whole width.
    """
    mic = 10 + 13 * 2 + 10
    return theme.width - theme.padding_x * 2 - mic - 10


def voice_lines(model: PillModel, theme: PillTheme) -> list[str]:
    """The voice row's words, already wrapped to the row's width."""
    line = model.voice_line()
    if not line or model.phase == "listen":
        return []
    return wrap_text(line, theme.type_scale["prompt"], voice_line_width(theme), max_lines=5 if model.question else 2)


def voice_row_height(model: PillModel, theme: PillTheme) -> int:
    """The voice row's height: one line, or two when a transcript needs two."""
    return theme.voice_h + 16 * max(0, len(voice_lines(model, theme)) - 1)


def geometry_float(geo: dict[str, object], key: str) -> float:
    """A number out of the panel's geometry.

    `panel_geometry` returns a dict because its rows are not all the same shape, so
    the numbers arrive as `object`. They are narrowed here, once, at the boundary:
    a wrong one is a programming error inside this module, never a value from
    outside it.
    """
    value = geo[key]
    if not isinstance(value, (int, float)):
        raise TypeError(f"geometry {key} is {type(value).__name__}, not a number")
    return float(value)


def panel_height(model: PillModel, theme: PillTheme) -> float:
    """The panel's height in theme units, which is what the theme asks for when it sizes itself."""
    return geometry_float(panel_geometry(model, theme), "height")


def panel_geometry(model: PillModel, theme: PillTheme) -> dict[str, object]:
    """The panel's rows for this state: their y positions and the panel's height."""
    pad = theme.padding_x
    y = theme.padding_y
    header_y = y
    y += theme.header_h + theme.row_gap
    voice_y = y
    y += voice_row_height(model, theme) + theme.row_gap
    mode_y = y
    y += theme.mode_h + theme.note_gap
    note_y = y
    y += theme.note_h
    geometry: dict[str, object] = {
        "width": theme.width,
        "voice_h": voice_row_height(model, theme),
        "header_y": header_y,
        "voice_y": voice_y,
        "mode_y": mode_y,
        "note_y": note_y,
        "divider_y": None,
        "now_y": None,
        "card": None,
        "step_rows": [],
        "queue_y": None,
        "more_y": None,
        "head_h": float(theme.now_head_h),
        "decision_y": None,
        "height": 0.0,
    }
    if model.question:
        y += theme.row_gap
        geometry["decision_y"] = float(y)
        y += 32
    if not model.has_task():
        geometry["height"] = float(y + theme.padding_y)
        return geometry

    y += theme.section_gap
    geometry["divider_y"] = float(y)
    y += 1 + theme.section_gap
    geometry["now_y"] = float(y)
    y += theme.now_label_h + 4
    card_y = y
    card_x0, card_x1 = pad, theme.width - pad
    head_h = head_height(model, theme)
    geometry["head_h"] = head_h

    def card(shown_count: int) -> tuple[list[dict[str, float]], float | None, float | None, float]:
        """The card for this many step rows: the rows, the two foot lines, its height."""
        shown = model.steps[:shown_count]
        rows: list[dict[str, float]] = []
        row_y = card_y + theme.now_card_pad + head_h
        for step in shown:
            height = theme.step_h
            reason_y = None
            if step.state == "failed" and step.reason:
                # A failed row carries its reason under the row, on as many lines as
                # the sentence needs: it is what a person reads to know why the run
                # stopped, so it wraps and the row grows rather than being cut. It
                # sits a whole line below the row's own text, not 8px under it: the
                # two were close enough that the reason's ascenders rode over the
                # row's letters and the mark's lower edge.
                reason_y = row_y + theme.step_h + 1
                height += theme.reason_line_h * len(reason_lines(step.reason, theme))
            rows.append({"y": row_y, "h": height, "reason_y": reason_y if reason_y is not None else -1.0})
            row_y += height
        more_y = None
        if len(model.steps) > len(shown):
            more_y = row_y + theme.step_h / 2
            row_y += theme.step_h
        queue_y = None
        if model.queue:
            queue_y = row_y + theme.queue_h / 2
            row_y += theme.queue_h
        return rows, more_y, queue_y, row_y + theme.now_card_pad - card_y

    # The rows fold into "+N more" until the panel fits the desktop's share of
    # itself. One row always stays: a card with no steps in it says nothing.
    shown_count = min(len(model.steps), theme.max_steps)
    while True:
        rows, more_y, queue_y, card_h = card(shown_count)
        if card_y + card_h + theme.padding_y <= theme.max_height or shown_count <= 1:
            break
        shown_count -= 1
    geometry["step_rows"] = rows
    geometry["more_y"] = more_y
    geometry["queue_y"] = queue_y
    geometry["card"] = (card_x0, card_y, card_x1, card_y + card_h)
    geometry["height"] = float(card_y + card_h + theme.padding_y)
    return geometry


# --- the rows ----------------------------------------------------------------


def _row_box(theme: PillTheme, y: float, height: float) -> tuple[float, float, float, float]:
    """A full-width row of the panel, in pixels at the theme's scale."""
    pad = theme.padding_x * theme.scale
    return (pad, y, theme.width * theme.scale - pad, y + height)


def _draw_header(
    draw: ImageDraw.ImageDraw, model: PillModel, theme: PillTheme, geo: dict[str, object], now: float
) -> None:
    """The mark, the name, the state in one word, and the settings affordance."""
    scale = theme.scale
    top = geometry_float(geo, "header_y") * scale
    height = theme.header_h * scale
    cy = top + height / 2
    pad = theme.padding_x * scale

    # His eye on his white tile, at the size he named, used as drawn: the header
    # is where the product is named, so it carries his icon and nothing of ours.
    mark_size = theme.px_mark()
    _draw_artwork(draw, TILE, (pad, cy - mark_size / 2, pad + mark_size, cy + mark_size / 2))
    name_font = font(theme.size("name"), bold=True)
    name_x = pad + mark_size + 8 * scale
    draw.text((name_x, cy), "Drishti", font=name_font, fill=theme.text, anchor="lm")

    # Right to left: the gear, the state word, and the dot that carries the
    # state's colour. The state is words first, because a colour alone is not a
    # state anybody can read. The camera, when the lens is open, takes the place
    # between the word and the gear and pushes the word left rather than landing
    # on top of it.
    gear_size = 16 * scale
    gear_x0 = theme.width * scale - pad - gear_size
    _draw_gear(draw, theme, (gear_x0, cy - gear_size / 2, gear_x0 + gear_size, cy + gear_size / 2))
    right_edge = gear_x0 - 10 * scale
    if model.camera:
        camera_size = theme.camera_size * scale
        _draw_camera(draw, theme, right_edge - camera_size / 2, cy)
        right_edge -= camera_size + 8 * scale
    state_font = font(theme.size("state"))
    word = model.state_word()
    word_width = draw.textlength(word, font=state_font)
    word_x = right_edge - word_width
    dot_x = word_x - 9 * scale
    dot_colour = {
        "listen": theme.state_live,
        "plan": theme.state_live,
        "fetch": theme.state_live,
        "error": theme.state_error,
        "stopped": theme.state_stopped,
    }.get(model.phase, theme.state_quiet)
    radius = 3 * scale
    draw.ellipse((dot_x - radius, cy - radius, dot_x + radius, cy + radius), fill=dot_colour)
    draw.text((word_x, cy), word, font=state_font, fill=theme.text_dim if model.phase == "stopped" else theme.text, anchor="lm")



def _key_caps(draw: ImageDraw.ImageDraw, theme: PillTheme, right: float, cy: float) -> float:
    """The hotkey as one badge per key. Returns the badge's left edge."""
    cap_font = font(theme.size("chip"))
    height = 18 * theme.scale
    gap = 4 * theme.scale
    pad_x = 5 * theme.scale
    widths = [draw.textlength(cap, font=cap_font) + pad_x * 2 for cap in KEY_CAPS]
    x = right - sum(widths) - gap * (len(KEY_CAPS) - 1)
    left = x
    for cap, width in zip(KEY_CAPS, widths):
        draw.rounded_rectangle(
            (x, cy - height / 2, x + width, cy + height / 2),
            radius=theme.inner_radius * theme.scale,
            outline=theme.chip_border,
            width=max(1, int(round(theme.scale))),
        )
        draw.text((x + width / 2, cy), cap, font=cap_font, fill=theme.chip_text, anchor="mm")
        x += width + gap
    return left


def voice_glyph(model: PillModel) -> str:
    """The row's leading glyph, and only when the row is that thing.

    The microphone is the row's invitation and its listening state, and that is the only
    place it is true. It used to be drawn on every row, so a brain error was illustrated
    with a microphone - a small lie on the screen, and the kind that costs trust in
    everything else the panel says. A row carrying the run's own words is not listening,
    so it carries no glyph and gets the width back.
    """
    if model.voice_is_prompt() or model.phase == "listen":
        return "mic"
    return ""


def _draw_voice(draw: ImageDraw.ImageDraw, model: PillModel, theme: PillTheme, geo: dict[str, object]) -> None:
    """The microphone, the line, and the hotkey: the row you speak through."""
    scale = theme.scale
    row = _row_box(theme, geometry_float(geo, "voice_y") * scale, geometry_float(geo, "voice_h") * scale)
    # The prompt is not a text field, so it is not drawn as one. It used to be a rounded
    # box with placeholder-grey text in it, which is exactly what an input looks like: he
    # clicked it and typed, because nothing on screen said otherwise. A box means "type
    # here"; the row you speak to is the microphone and a line of words, and no frame.
    # A row that is carrying the run's own words keeps its frame, because then it is a
    # message and not an invitation.
    if not model.voice_is_prompt():
        draw.rounded_rectangle(
            row,
            radius=theme.inner_radius * scale,
            fill=theme.row_fill,
            outline=theme.row_border,
            width=max(1, int(round(theme.scale))),
        )
    cy = (row[1] + row[3]) / 2
    pad = theme.padding_x * scale

    # The microphone sits in a ring: it is the thing the user presses to be
    # heard, and the ring is the live colour while the pill is listening. Only while the
    # row is the microphone's row: see `voice_glyph`.
    mic_ring = 13 * scale
    mic_cx = pad + 10 * scale + mic_ring
    if voice_glyph(model) == "mic":
        draw.ellipse(
            (mic_cx - mic_ring, cy - mic_ring, mic_cx + mic_ring, cy + mic_ring),
            outline=theme.mic_ring if model.phase in ("listen", "confirm") else theme.chip_border,
            width=max(1, int(round(1.4 * scale))),
        )
        glyph = 13 * scale
        _draw_mic(draw, (mic_cx - glyph / 2, cy - glyph / 2, mic_cx + glyph / 2, cy + glyph / 2), theme, model.muted)

    # No key badge. The panel used to invite a person to hold Ctrl Alt Space, and the
    # installed client does not register that chord at all: `client/hotkey.py` is wired
    # in `talk.py` and `session_build.py`, the two CLI paths, and nowhere in
    # `src/drishti/client/`. A first line that instructs a person to press a chord the
    # product does not have is worse than a first line that says nothing, so the badge
    # comes back with the hook that makes the chord real and not before.
    show_badge = False
    if show_badge:
        badge_left = _key_caps(draw, theme, row[2] - 10 * scale, cy)
        text_right = badge_left - 10 * scale
    else:
        text_right = row[2] - 10 * scale
    text_x = mic_cx + mic_ring + 10 * scale if voice_glyph(model) == "mic" else row[0] + 10 * scale

    if model.phase == "listen" and not model.muted:
        _draw_wave(draw, model, theme, text_x, cy, bars=theme.voice_bars)
        return
    use_font = font(theme.size("prompt"))
    lines = voice_lines(model, theme)
    if show_badge:
        lines = [fit_text(draw, model.voice_line(), use_font, text_right - text_x)] if lines else []
    colour = theme.text if not model.voice_is_prompt() else theme.idle_text
    if model.phase == "hold" and model.muted:
        colour = theme.icon_muted
    if len(lines) == 1:
        draw.text((text_x, cy), lines[0], font=use_font, fill=colour, anchor="lm")
    elif lines:
        # Two lines of a transcript sit as one block around the row's middle, so
        # the mic, the ring and the words stay on one axis.
        line_gap = 16 * scale
        first = cy - line_gap * (len(lines) - 1) / 2
        for index, line in enumerate(lines):
            draw.text((text_x, first + index * line_gap), line, font=use_font, fill=colour, anchor="lm")


def decision_boxes(model: PillModel, theme: PillTheme) -> dict[bool, tuple[int, int, int, int]]:
    """Pixel hit boxes, shared by the renderer and the native window."""
    if not model.question:
        return {}
    y = geometry_float(panel_geometry(model, theme), "decision_y")
    right = theme.width - theme.padding_x

    def box(x0: float, x1: float) -> tuple[int, int, int, int]:
        scale = theme.scale
        return round(x0 * scale), round(y * scale), round(x1 * scale), round((y + 32) * scale)

    return {False: box(right - 170, right - 90), True: box(right - 80, right)}


def _draw_decision(draw: ImageDraw.ImageDraw, model: PillModel, theme: PillTheme, now: float) -> None:
    boxes = decision_boxes(model, theme)
    if not boxes:
        return
    use_font = font(theme.size("prompt"))
    for approved, bounds in boxes.items():
        x0, y0, x1, y1 = bounds
        draw.rounded_rectangle(bounds, radius=4 * theme.scale, fill=theme.row_fill, outline=theme.row_border)
        draw.text(
            ((x0 + x1) / 2, (y0 + y1) / 2), "Yes" if approved else "No", font=use_font, fill=theme.text, anchor="mm"
        )
    y0, y1 = boxes[False][1::2]
    draw.text(
        (theme.padding_x * theme.scale, (y0 + y1) / 2),
        f"{model.answer_seconds(now)} s left  ·  Esc twice stops",
        font=font(theme.size("note")),
        fill=theme.text_dim,
        anchor="lm",
    )


def _draw_modes(draw: ImageDraw.ImageDraw, model: PillModel, theme: PillTheme, geo: dict[str, object]) -> None:
    """Three modes, one track, the active one filled."""
    scale = theme.scale
    row = _row_box(theme, geometry_float(geo, "mode_y") * scale, theme.mode_h * scale)
    radius = theme.inner_radius * scale
    draw.rounded_rectangle(row, radius=radius, fill=theme.track_fill, outline=theme.track_border, width=max(1, int(round(theme.scale))))
    inner = 3 * scale
    span = (row[2] - row[0] - inner * 2) / len(MODES)
    use_font = font(theme.size("mode"))
    bold_font = font(theme.size("mode"), bold=True)
    for index, mode in enumerate(MODES):
        x0 = row[0] + inner + index * span
        x1 = x0 + span
        active = mode == model.mode
        if active:
            draw.rounded_rectangle(
                (x0, row[1] + inner, x1, row[3] - inner),
                radius=max(0, radius - inner),
                fill=theme.active_fill,
            )
        draw.text(
            ((x0 + x1) / 2, (row[1] + row[3]) / 2),
            model.mode_name() if active else {"dry-run": "Dry run", "background": "Background", "drive": "Drive"}[mode],
            font=bold_font if active else use_font,
            fill=theme.active_text if active else theme.idle_text,
            anchor="mm",
        )


def _draw_note(draw: ImageDraw.ImageDraw, model: PillModel, theme: PillTheme, geo: dict[str, object]) -> None:
    """What the active mode means for the person, in one line."""
    scale = theme.scale
    use_font = font(theme.size("note"))
    y = (geometry_float(geo, "note_y") + theme.note_h / 2) * scale
    text = fit_text(draw, model.mode_note(), use_font, (theme.width - theme.padding_x * 2) * scale)
    draw.text((theme.padding_x * scale, y), text, font=use_font, fill=theme.text_dim, anchor="lm")


def _draw_now(draw: ImageDraw.ImageDraw, model: PillModel, theme: PillTheme, geo: dict[str, object], now: float) -> None:
    """The task: its name, the elapsed time, Stop, and one row per step."""
    scale = theme.scale
    card = geo["card"]
    assert isinstance(card, tuple)
    x0, y0, x1, y1 = (value * scale for value in card)
    draw.rounded_rectangle(
        (x0, y0, x1, y1),
        radius=theme.inner_radius * scale,
        fill=theme.row_fill,
        outline=theme.row_border,
        width=max(1, int(round(theme.scale))),
    )
    pad = theme.padding_x * scale
    label_font = font(theme.size("label"))
    draw.text(
        (theme.padding_x * scale, (geometry_float(geo, "now_y") + theme.now_label_h / 2) * scale),
        "Now",
        font=label_font,
        fill=theme.text_dim,
        anchor="lm",
    )

    # The clock and Stop sit on the name's first line, so they stay level with the
    # words whether the name is one line or two.
    head_cy = y0 + (theme.now_card_pad + first_title_cy(model, theme)) * scale
    small = font(theme.size("clock"))
    title_font = font(theme.size("title"), bold=True)

    # Stop, at the card's right end. It is drawn in every running task, because a
    # run nobody can stop from the surface that shows it is a run that hides its
    # own way out. It is not drawn once the run has stopped: a refused step has
    # already stopped it, and a card that says "Stopped" while offering Stop is
    # saying two things at once. Resume and Restart are not drawn either, because
    # the window has no message pump and nothing in it can be clicked.
    stopped = model.is_stopped()
    stop_w, stop_h = theme.stop_w * scale, theme.stop_h * scale
    stop_x1 = x1 - pad
    stop_x0 = stop_x1 - stop_w
    if model.phase == "plan" and not stopped:
        draw.rounded_rectangle(
            (stop_x0, head_cy - stop_h / 2, stop_x1, head_cy + stop_h / 2),
            radius=theme.inner_radius * scale,
            fill=theme.stop_hover,
        )
        square = 7 * scale
        sx = stop_x0 + 11 * scale
        draw.rectangle((sx, head_cy - square / 2, sx + square, head_cy + square / 2), fill=theme.text)
        draw.text((sx + square + 6 * scale, head_cy), "Stop", font=small, fill=theme.text, anchor="lm")

    # The elapsed time, just left of Stop. A stopped run's clock is frozen at the
    # moment it stopped: it is the run's own time, and a stopped run is not running
    # into more of it.
    started = model.task_started
    elapsed = _clock(model.elapsed_at(now)) if started is not None else "0:00"
    clock_right = (stop_x0 - 10 * scale) if model.phase == "plan" and not stopped else stop_x1
    draw.text((clock_right, head_cy), elapsed, font=small, fill=theme.text_dim, anchor="rm")

    # The task's name, or what went wrong with it, on one line or two. Two lines
    # because the name is the task, and a name cut at 36 of 41 characters tells the
    # person less than the sentence they typed.
    for index, title_line in enumerate(title_lines(model, theme)):
        draw.text(
            (x0 + pad, head_cy + index * theme.title_line_h * scale),
            title_line,
            font=title_font,
            fill=theme.text,
            anchor="lm",
        )

    rows = geo["step_rows"]
    assert isinstance(rows, list)
    step_font = font(theme.size("step"))
    step_bold = font(theme.size("step"), bold=True)
    time_font = font(theme.size("time"))
    marker_x = x0 + pad + theme.px_row_mark() / 2
    text_x = marker_x + theme.px_row_mark() / 2 + 8 * scale
    time_right = x1 - pad

    # The line that joins the marks: the steps are one sequence, and a column of
    # separate circles reads as a list of unrelated things.
    if len(rows) > 1:
        draw.line(
            (marker_x, rows[0]["y"] * scale + theme.step_h * scale / 2, marker_x, rows[-1]["y"] * scale + theme.step_h * scale / 2),
            fill=theme.connector,
            width=max(1, int(round(theme.scale))),
        )

    # The rows that were actually drawn, not the row limit: the two differ when
    # the panel folded its last rows to stay inside its maximum, and counting the
    # limit instead printed "+0 more" under a card that had drawn every row it
    # could.
    shown = model.steps[: len(rows)]

    # The running row wears a band of its own, under everything else on it, so the
    # step that is happening now is the one the eye lands on before it reads a word.
    # The band is the only ground the card gives a row: a list where every row has a
    # tint is a table, and a table is what this state must not look like.
    for step, row in zip(shown, rows):
        if step.state != "running":
            continue
        band_top = row["y"] * scale + 1 * scale
        band_bottom = band_top + theme.step_h * scale - 2 * scale
        draw.rounded_rectangle(
            (x0 + pad * 0.45, band_top, x1 - pad * 0.45, band_bottom),
            radius=theme.inner_radius * scale * 0.6,
            fill=rgba(CREAM, 16),
        )

    for step, row in zip(shown, rows):
        cy = row["y"] * scale + theme.step_h * scale / 2
        running = step.state == "running"
        row_font = step_bold if running else step_font
        _draw_row_marker(draw, step.state, marker_x, cy, scale, theme)
        # The time column: how long a finished step took, the time left on the one
        # about to act, and nothing on a step that has not run. A step whose effect
        # nothing could vouch for says the word here instead of a number.
        when = step_time(step, now)
        # What is left for the row's words is what its own right-hand text does not
        # take. A time is short and keeps the row's old reserve; the word is longer
        # and takes the room it needs rather than running under the row's words.
        reserve = max(52 * scale, draw.textlength(when, font=time_font) + 10 * scale) if when else 52 * scale
        # A bold row is wider than the regular one, so the cut has to be measured in
        # the font the row is actually drawn in or a bold row runs under its time.
        # The row's words carry the state, because his drawing cannot: at 15 px the
        # arc and the lid are the same few pixels. The step that is running is the
        # only one in full ink and the only one set bold; a finished step steps back
        # to the dim ink, and a step nobody has reached is quieter still.
        if running:
            words_fill = theme.text
        elif step.state == "done":
            words_fill = theme.text_dim
        elif step.state == "pending":
            words_fill = theme.step_pending
        else:
            words_fill = theme.text
        draw.text(
            (text_x, cy),
            fit_text(draw, step.text, row_font, time_right - text_x - reserve),
            font=row_font,
            fill=words_fill,
            anchor="lm",
        )
        if when:
            draw.text(
                (time_right, cy),
                when,
                font=time_font,
                fill=theme.wave_colour if step.state == "running" else theme.text_dim,
                anchor="rm",
            )
        if step.state == "failed" and step.reason and row["reason_y"] >= 0:
            note = font(theme.size("note"))
            for index, reason_line in enumerate(reason_lines(step.reason, theme)):
                draw.text(
                    (text_x, (row["reason_y"] + index * theme.reason_line_h) * scale),
                    reason_line,
                    font=note,
                    fill=theme.text_dim,
                    anchor="lm",
                )

    line = more_line(model, rows)
    if geo["more_y"] is not None and line is not None:
        draw.text(
            (text_x, geometry_float(geo, "more_y") * scale),
            line,
            font=font(theme.size("note")),
            fill=theme.text_dim,
            anchor="lm",
        )
    if geo["queue_y"] is not None and model.queue:
        count = len(model.queue)
        first = " ".join(model.queue[0].split())
        if len(first) > 28:
            first = first[:27].rstrip() + "\u2026"
        line = f"next: {first}" + (f" \u00b7 {count - 1} more queued" if count > 1 else "")
        draw.text(
            (text_x, geometry_float(geo, "queue_y") * scale),
            fit_text(draw, line, font(theme.size("note")), time_right - text_x),
            font=font(theme.size("note")),
            fill=theme.text_dim,
            anchor="lm",
        )


@lru_cache(maxsize=8)
def ground_image(path: str, scrim: tuple[int, int, int, int] | None, size: tuple[int, int]) -> Image.Image:
    """The ground: a picture, cover-fitted to the panel, under a scrim.

    Cover, not stretch: the picture is scaled by its longer side so it fills the
    panel and the overflow is cropped from the middle, so the clouds keep their own
    shape. The scrim is a flat colour over the whole of it, sampled from the
    picture's own dark tones rather than a neutral black, and it is what makes cream
    text hold its contrast at the brightest point behind it.
    """
    picture = Image.open(path).convert("RGBA")
    width, height = size
    factor = max(width / picture.width, height / picture.height)
    scaled = picture.resize(
        (max(1, round(picture.width * factor)), max(1, round(picture.height * factor))), Image.Resampling.LANCZOS
    )
    left = (scaled.width - width) // 2
    top = (scaled.height - height) // 2
    ground = scaled.crop((left, top, left + width, top + height))
    if scrim is not None:
        ground = Image.alpha_composite(ground, Image.new("RGBA", size, scrim))
    return ground


def render(model: PillModel, theme: PillTheme | None = None, at: float | None = None) -> Image.Image:
    """The pill for this state, as an RGBA image at the theme's scale."""
    import time as _time

    theme = theme or PillTheme()
    now = _time.monotonic() if at is None else at
    geo = panel_geometry(model, theme)
    width = theme.px_width
    height = int(round(geometry_float(geo, "height") * theme.scale))
    scale = theme.scale
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))

    # A soft shadow under the pill, so it reads as floating above the desktop.
    shadow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    shadow_box = (int(2 * scale), int(4 * scale), width - int(2 * scale), height - int(1 * scale))
    ImageDraw.Draw(shadow).rounded_rectangle(shadow_box, radius=theme.px_radius, fill=theme.shadow)
    image.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(radius=3 * scale)))

    body = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    ground = theme.background_image
    if ground is None:
        ground = str(GROUND) if GROUND.is_file() else ""
    if ground:
        # A picture ground is clipped to the panel's own rounded shape, so the
        # corners are the same shape they were on the flat ink.
        body.paste(ground_image(ground, theme.background_scrim or GROUND_SCRIM, (width, height)), (0, 0))
        mask = Image.new("L", (width, height), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, width - 1, height - 1), radius=theme.px_radius, fill=255)
        body.putalpha(mask)
    else:
        ImageDraw.Draw(body).rounded_rectangle(
            (0, 0, width - 1, height - 1),
            radius=theme.px_radius,
            fill=theme.background,
            width=max(1, int(scale)),
        )
    image.alpha_composite(body)

    # The content is drawn on its own transparent layer and composited over the
    # body. Drawn straight onto the body, a colour carrying an alpha would REPLACE
    # the pixel it lands on, so every dim element in the pill - all of the dim text,
    # the quiet row marks, the border - would let the desktop through and read
    # lighter instead of dimmer on a light desktop. On a layer, the alpha survives
    # to the composite and dim means dim on every desktop.
    content = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(content)
    draw.rounded_rectangle(
        (int(round(0.5 * scale)), int(round(0.5 * scale)), width - int(round(0.5 * scale)), height - int(round(0.5 * scale))),
        radius=theme.px_radius,
        outline=theme.border,
        width=max(1, int(scale)),
    )

    _draw_header(draw, model, theme, geo, now)
    _draw_voice(draw, model, theme, geo)
    _draw_modes(draw, model, theme, geo)
    _draw_note(draw, model, theme, geo)
    _draw_decision(draw, model, theme, now)
    if geo["divider_y"] is not None:
        divider_y = geometry_float(geo, "divider_y") * scale
        draw.line(
            (theme.padding_x * scale, divider_y, width - theme.padding_x * scale, divider_y),
            fill=theme.divider,
            width=max(1, int(round(scale))),
        )
    if model.has_task():
        _draw_now(draw, model, theme, geo, now)
    image.alpha_composite(content)
    return image


def render_scaled(model: PillModel, scale: float = 2.0, at: float | None = None) -> Image.Image:
    """The same pill at a higher scale, for the preview and for high-DPI screens."""
    return render(model, PillTheme().scaled(scale), at=at)


def render_mark(state: MarkState, theme: PillTheme | None = None, *, size: int = 96) -> Image.Image:
    """The mark alone, large: how the design preview shows each animation state."""
    theme = theme or PillTheme().scaled(1.0)
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    # The box leaves room for the rim's outer half, and it is a fraction of the
    # size for the same reason every other length is: the mark is the same drawing
    # at 96 and at 192.
    pad = max(1, int(round(size * 0.06)))
    _draw_mark(ImageDraw.Draw(image), (pad, pad, size - pad, size - pad), theme, state)
    return image
