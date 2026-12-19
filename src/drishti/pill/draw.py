"""The surface: the eye, what it says, and the task it is doing.

What a person sees is the eye. At rest the surface is the eye and nothing else;
when there is something to say it grows downwards - a line of words under the
eye, then the task's own card - and when the task is over it collapses back to
the eye. Nothing slides sideways: one width for every state, so the eye stays
where the person left it looking.

Three rules hold the surface together, and every one of them is about not lying:

* **Nothing is drawn that nothing is doing.** The rows that used to sit here - the
  prompt you were supposed to speak into, the mode tabs, the note under them - are
  gone, because the eye's own state says what the run is doing, and a row that
  invites typing into a painted label is how tonight's confusion started.
* **The surface is as tall as its content.** `panel_geometry` decides the shape,
  the drawing reads it, and the tests read it, so "the words fit", "the rows do
  not overlap" and "the surface is as tall as it says" are questions about data
  rather than about a screenshot.
* **An ending is readable.** A failure's sentence is not on a timer and not part
  of a fade: it stays until the next state, because an app that says nothing is
  the complaint this whole surface exists to answer.

Everything is drawn on transparency: there is no panel body any more. The eye
carries its own colours, and the card and the caption carry the smallest ground
that makes their words readable on whatever is behind them.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .eye import draw as draw_eye
from .eye import pose as eye_pose
from .mark import MarkState
from .model import PillModel, Step, step_time
from .palette import CREAM, INK, KUMKUM, MARIGOLD, rgba
from .theme import PillTheme


_FONT_CANDIDATES = (
    ("C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/segoeuib.ttf"),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ("/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf", "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf"),
)


FontLike = ImageFont.FreeTypeFont | ImageFont.ImageFont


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
    """The words in as few lines as fit, cut with an ellipsis past `max_lines`.

    Every line is measured against the column on the way out, because a word with no
    spaces in it - a URL, a Windows path - is wider than the column on its own and the
    loop below puts it on a line whatever its width. Cutting it is the rule: a line
    that runs past its box is a line over someone else's pixels, and breaking a path
    mid-segment reads as corruption, so the cut is an ellipsis and the reason is the
    width.
    """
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
            return [fit_text_width(line, size, max_width, bold) for line in lines]
    if current:
        lines.append(current)
    return [fit_text_width(line, size, max_width, bold) for line in lines]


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


ASSETS = Path(__file__).with_name("assets")


STATE_MARKS: dict[str, str] = {
    "hold": "state-hold.png",
    "listen": "state-listen.png",
    "confirm": "state-confirm.png",
    "say": "state-say.png",
    "plan": "state-plan.png",
    "stopped": "state-stopped.png",
    "error": "state-error.png",
}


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
    over does not rewrap the line under the reader.
    """
    pad = theme.padding_x
    clock_right = theme.width - pad - pad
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


def note_under(step: Step) -> str:
    """The one sentence a row carries under it, if any.

    A failure's reason wins over the note about how the step ran: why the run stopped
    is what the person needs first, and the two never have to share the space.
    """
    if step.state == "failed" and step.reason:
        return step.reason
    if step.state in ("running", "done") and step.note:
        return step.note
    return ""


def reason_lines(text: str, theme: PillTheme) -> list[str]:
    """A failed row's reason, wrapped to the width its own words get.

    Three lines is a ceiling, not a cut: the reasons the client sends are one
    sentence, and the row grows with every line it takes.
    """
    return wrap_text(text, theme.size("note"), reason_width(theme) * theme.scale, max_lines=3)


def _draw_row_marker(
    draw: ImageDraw.ImageDraw,
    state: str,
    cx: float,
    cy: float,
    scale: float,
    theme: PillTheme,
    ground: tuple[int, int, int, int] | None = None,
) -> None:
    """A step's mark: a plain dot that fills as the step runs, and a tick when it is done.

    The eye is the surface, not a bullet. Four small eyes under one big one read as
    decoration and dilute the one mark that is supposed to mean something, so a row
    gets the plainest thing that can still say which state it is in: a hairline for
    a step nobody has reached, a filled dot with a ring for the step that is
    happening now, a tick for a step that finished, and his kumkum for a step that
    failed.
    """
    radius = 5 * scale
    ring = max(1, int(round(1.0 * scale)))

    # The marks sit on the card, so a translucent ring is laid on the card's own fill
    # first: drawn straight onto the frame it would be a hole, and the desktop behind
    # the card would decide how bright the mark is.
    def on(colour: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
        return _over(ground, colour) if ground is not None and colour[3] < 255 else colour

    if state == "running":
        draw.ellipse(
            (cx - radius - 3 * scale, cy - radius - 3 * scale, cx + radius + 3 * scale, cy + radius + 3 * scale),
            outline=on(rgba(MARIGOLD, 90)),
            width=ring,
        )
        draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=rgba(MARIGOLD, 255))
        return
    if state == "done":
        draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=on(rgba(CREAM, 235)))
        draw.line(
            (
                cx - 2.4 * scale,
                cy + 0.2 * scale,
                cx - 0.6 * scale,
                cy + 2.2 * scale,
                cx + 2.6 * scale,
                cy - 2.4 * scale,
            ),
            fill=rgba(INK, 255),
            width=max(1, int(round(1.6 * scale))),
            joint="curve",
        )
        return
    if state == "failed":
        draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=rgba(KUMKUM, 255))
        return
    draw.ellipse(
        (cx - radius, cy - radius, cx + radius, cy + radius),
        outline=on(rgba(CREAM, 70)),
        width=ring,
    )


def geometry_float(geo: dict[str, object], key: str) -> float:
    """A number out of the surface's geometry.

    `panel_geometry` returns a dict because its rows are not all the same shape, so
    the numbers arrive as `object`. They are narrowed here, once, at the boundary:
    a wrong one is a programming error inside this module, never a value from
    outside it.
    """
    value = geo[key]
    if not isinstance(value, (int, float)):
        raise TypeError(f"geometry {key} is {type(value).__name__}, not a number")
    return float(value)


def box_of(geometry: dict[str, object], key: str) -> tuple[float, float, float, float]:
    """A four-sided box out of the surface's geometry, narrowed once.

    The geometry's values are `object` because its rows are not all the same shape,
    so every reader would otherwise unpack `object` and hope. A wrong one is a
    programming error inside this module, and it says so here rather than three
    frames later.
    """
    value = geometry.get(key)
    if not (isinstance(value, tuple) and len(value) == 4):
        raise TypeError(f"geometry {key} is not a box: {value!r}")
    return (float(value[0]), float(value[1]), float(value[2]), float(value[3]))


def caption_width(theme: PillTheme) -> float:
    """How much width the words under the eye get, inside the scrim's own padding.

    The scrim is the words plus `caption_pad` on each side, and it may not be wider
    than the surface. So the column the words wrap to is the surface less its padding
    and less the scrim's: a line that used the whole surface would touch the edge of
    its own ground, which reads as a line that was cut rather than one that fitted.
    """
    return theme.width - theme.padding_x * 2 - theme.caption_pad * 2


def caption_lines(model: PillModel, theme: PillTheme, now: float | None = None) -> list[str]:
    """The line under the eye, wrapped and balanced. Empty when there is nothing to say.

    The words come from the model (`caption_now`), never from this module: what the
    eye says, and how long it says it for, is the model's business, and the fade is
    a number the model hands over rather than a second clock here.

    The wrap is balanced rather than greedy. A greedy wrap leaves one word alone on
    the second line - "folder" under a full line - and an orphaned word under a
    question makes the surface look careless at the exact moment it is asking the
    person to trust it. So the column narrows until the last line carries at least
    two words, which costs nothing and reads as if someone laid it out.
    """
    text = model.caption_now(now)[0]
    if not text:
        return []
    size = theme.size("caption")
    width = caption_width(theme) * theme.scale
    lines = wrap_text(text, size, width, max_lines=theme.caption_max_lines)
    if len(lines) < 2 or len(lines[-1].split()) > 1:
        return lines
    for share in (0.94, 0.9, 0.86, 0.82, 0.78, 0.74, 0.7):
        balanced = wrap_text(text, size, width * share, max_lines=theme.caption_max_lines)
        if len(balanced) == len(lines) and len(balanced[-1].split()) > 1:
            return balanced
    return lines


def caption_height(model: PillModel, theme: PillTheme, now: float | None = None) -> int:
    """The caption's height: its lines plus the padding that makes its scrim a ground."""
    lines = caption_lines(model, theme, now)
    if not lines:
        return 0
    return len(lines) * theme.caption_line_h + theme.caption_pad * 2


# --- where everything sits ---------------------------------------------------
# One function decides the surface's shape. The drawing code reads it and the
# tests read it, so "the rows do not overlap", "the surface is as tall as it says"
# and "the words fit" are questions about data rather than about a screenshot.
# Every number is in device-independent pixels; the caller multiplies by the scale.


def panel_geometry(model: PillModel, theme: PillTheme, now: float | None = None) -> dict[str, object]:
    """The surface's boxes for this state, and its height.

    The eye is always first and always the same size, centred, at the top. What
    grows is below it: a caption when the eye has something to say, and the task's
    card when there is a task. Nothing above the eye ever grows, which is what
    makes the surface safe to place near the top of the work area: it expands
    downwards, and the only thing that can run out of room is the card, which
    folds its own rows rather than pushing the surface past `max_height`.
    """
    pad = theme.padding_x
    eye_w, eye_h = theme.eye_w, theme.eye_h
    # The resting box hugs the eye; the open one is the full width. The eye's own
    # offset from the top is the same in both, because a surface that opens by
    # nudging its eye down 8px is a surface whose eye moves.
    resting = not model.question and not model.shows_task(now) and caption_height(model, theme, now) == 0
    width = theme.eye_w + theme.rest_margin * 2 if resting else theme.width
    top = theme.rest_margin
    eye = ((width - eye_w) / 2, top, (width + eye_w) / 2, top + eye_h)

    geometry: dict[str, object] = {
        "width": width,
        "eye": eye,
        "caption": None,
        "card": None,
        "step_rows": [],
        "more_y": None,
        "queue_y": None,
        "decision_y": None,
        "footer_y": None,
        "height": float(eye[3] + (theme.rest_margin if resting else theme.padding_y)),
    }

    y = eye[3] + theme.caption_gap
    height = caption_height(model, theme, now)
    if height:
        geometry["caption"] = (pad, y, width - pad, y + height)
        y += height + theme.row_gap
        geometry["height"] = float(y - theme.row_gap + theme.padding_y)

    if model.question:
        decision_y = geometry_float(geometry, "height") - pad + theme.row_gap
        geometry["decision_y"] = float(decision_y)
        geometry["height"] = float(decision_y + 32 + pad)
        # The answers' own boxes, in the geometry rather than worked out again by
        # whoever needs them: the painter draws these and the hit test answers from
        # them, so a button cannot move without its target moving with it.
        boxes = decision_boxes_at(geometry, theme)
        geometry["decision"] = boxes[True]
        geometry["decision_no"] = boxes[False]
        return geometry

    if not model.shows_task(now):
        return geometry

    # The task's card. Its own rows fold into "+N more" until the surface fits the
    # desktop's share of itself; one row always stays, because a card with no steps
    # in it says nothing.
    card_y = y
    card_x0, card_x1 = pad, width - pad
    head_h = head_height(model, theme)
    geometry["head_h"] = head_h

    def card(
        shown_count: int,
    ) -> tuple[list[dict[str, float]], float | None, float | None, float, float]:
        """The card for this many step rows: the rows, the two foot lines, its height."""
        shown = model.steps[:shown_count]
        rows: list[dict[str, float]] = []
        row_y = card_y + theme.now_card_pad + head_h
        for step in shown:
            row_height = theme.step_h
            reason_y = None
            under = note_under(step)
            if under:
                # A row can carry one sentence under it: a failure's reason, which is
                # what a person reads to know why the run stopped, or the note about how
                # the step ran (Background mode's "no pointer moved" / "took the
                # mouse"). It wraps and the row grows rather than cutting it.
                reason_y = row_y + theme.step_h + 1
                row_height += theme.reason_line_h * len(reason_lines(under, theme))
            rows.append({"y": row_y, "h": row_height, "reason_y": reason_y if reason_y is not None else -1.0})
            row_y += row_height
        more_y = None
        if len(model.steps) > len(shown):
            more_y = row_y + theme.step_h / 2
            row_y += theme.step_h
        queue_y = None
        if model.queue:
            queue_y = row_y + theme.queue_h / 2
            row_y += theme.queue_h
        footer_y = row_y + theme.footer_h / 2
        row_y += theme.footer_h
        return rows, more_y, queue_y, footer_y, row_y + theme.now_card_pad - card_y

    shown_count = min(len(model.steps), theme.max_steps)
    while True:
        rows, more_y, queue_y, footer_y, card_h = card(shown_count)
        if card_y + card_h + theme.padding_y <= theme.max_height or shown_count <= 1:
            break
        shown_count -= 1
    # The mode word in the footer is a target: the surface shows which mode the run
    # is in, and a mode nobody can change is a mode that lies about being a choice.
    # Its box is measured from the words that get drawn, in pixels, the same way the
    # answers' boxes are, so the press and the picture cannot disagree.
    mode_text = model.mode_name()
    mode_w = text_width(mode_text, theme.size("note")) / theme.scale
    footer_top = footer_y - theme.footer_h / 2
    geometry["mode_box"] = (
        round(pad * theme.scale),
        round(footer_top * theme.scale),
        round((pad + mode_w) * theme.scale),
        round((footer_top + theme.footer_h) * theme.scale),
    )
    geometry["step_rows"] = rows
    geometry["more_y"] = more_y
    geometry["queue_y"] = queue_y
    geometry["footer_y"] = footer_y
    geometry["card"] = (card_x0, card_y, card_x1, card_y + card_h)
    geometry["height"] = float(card_y + card_h + theme.padding_y)
    return geometry


def panel_height(model: PillModel, theme: PillTheme) -> float:
    """The surface's height in theme units, which is what the theme asks for when it sizes itself."""
    return geometry_float(panel_geometry(model, theme), "height")


# --- the eye -----------------------------------------------------------------


def _draw_eye(
    draw: ImageDraw.ImageDraw, model: PillModel, theme: PillTheme, geo: dict[str, object], now: float
) -> None:
    """The eye, at the size the surface gives it, in the state the run is in.

    It is drawn rather than pasted because a picture cannot blink, breathe on the
    microphone or pass light across itself once per step. The drawing itself is
    `pill.eye`, and the colours are his, sampled from the artwork this replaces.
    """
    x0, y0, x1, y1 = box_of(geo, "eye")
    scale = theme.scale
    box = (x0 * scale, y0 * scale, x1 * scale, y1 * scale)
    draw_eye(draw, box, eye_pose(model, now, theme), theme)
    if model.camera:
        # The lens is open, and it says so where it cannot be missed: on the eye's
        # own top corner rather than in a row of its own.
        size = theme.camera_size * scale
        _draw_camera(draw, theme, box[2] - size * 0.4, box[1] + size * 0.6)


# --- the caption -------------------------------------------------------------


def _draw_caption(
    draw: ImageDraw.ImageDraw, model: PillModel, theme: PillTheme, geo: dict[str, object], now: float
) -> None:
    """The words under the eye, on the smallest ground that makes them readable.

    The words sit on the person's desktop, not on a panel: cream on a white page is
    unreadable, so the caption carries its own scrim. The alpha comes from the model
    with the text, because a transcript fades and a failure does not.
    """
    caption = geo["caption"]
    if caption is None:
        return
    text, alpha = model.caption_now(now)
    lines = caption_lines(model, theme, now)
    if not lines or alpha <= 0:
        return
    scale = theme.scale
    x0, y0, x1, y1 = (value * scale for value in box_of(geo, "caption"))
    use_font = font(theme.size("caption"))
    # The scrim hugs the words rather than spanning the surface: a full-width bar
    # over someone's work is the panel this surface stopped being. It is measured
    # from the widest line, so a short "Done" gets a short ground.
    widest = max(draw.textlength(line, font=use_font) for line in lines)
    half = min((x1 - x0) / 2, widest / 2 + theme.caption_pad * scale)
    middle = (x0 + x1) / 2
    scrim = theme.caption_scrim
    draw.rounded_rectangle(
        (middle - half, y0, middle + half, y1),
        radius=theme.inner_radius * scale,
        fill=(scrim[0], scrim[1], scrim[2], int(round(scrim[3] * alpha))),
    )
    line_h = theme.caption_line_h * scale
    first = y0 + theme.caption_pad * scale + line_h / 2
    for index, line in enumerate(lines):
        draw.text(
            ((x0 + x1) / 2, first + index * line_h),
            line,
            font=use_font,
            fill=rgba(CREAM, int(round(255 * alpha))),
            anchor="mm",
        )


# --- the task's card ---------------------------------------------------------


def _over(base: tuple[int, int, int, int], tint: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """A translucent tint laid over an opaque ground, as one colour.

    `ImageDraw` writes a fill's own alpha into an RGBA frame instead of compositing it,
    so a translucent band drawn onto the card punches a hole in the card and lets the
    desktop through: the running row's band was 16/255 opaque, which made the step that
    is happening now the least legible row on the surface on a light desktop. Laying the
    tint on the card's own fill here keeps the card opaque and its words legible.
    """
    share = tint[3] / 255.0
    return (
        int(round(base[0] + (tint[0] - base[0]) * share)),
        int(round(base[1] + (tint[1] - base[1]) * share)),
        int(round(base[2] + (tint[2] - base[2]) * share)),
        base[3],
    )


def _draw_now(
    draw: ImageDraw.ImageDraw, model: PillModel, theme: PillTheme, geo: dict[str, object], now: float
) -> None:
    """The task: its name, its clock, one row per step, and the run's mode."""
    scale = theme.scale
    x0, y0, x1, y1 = (value * scale for value in box_of(geo, "card"))
    draw.rounded_rectangle(
        (x0, y0, x1, y1),
        radius=theme.inner_radius * scale,
        fill=theme.row_fill,
        outline=_over(theme.row_fill, theme.row_border),
        width=max(1, int(round(theme.scale))),
    )
    pad = theme.padding_x * scale
    small = font(theme.size("clock"))
    title_font = font(theme.size("title"), bold=True)

    def on_card(colour: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
        """A colour as it looks on the card, so the desktop behind it cannot change it.

        `ImageDraw` writes a fill's alpha rather than compositing it, so a dim word
        drawn straight onto the frame is not dim on the card: it is the desktop showing
        through the word. On a white page the quiet rows came out brighter than the
        running one. Laid on the card's fill first, the hierarchy holds on any desktop.
        """
        return _over(theme.row_fill, colour) if colour[3] < 255 else colour

    # The clock sits on the name's first line, so it stays level with the words
    # whether the name is one line or two.
    head_cy = y0 + (theme.now_card_pad + first_title_cy(model, theme)) * scale
    started = model.task_started
    elapsed = _clock(model.elapsed_at(now)) if started is not None else "0:00"
    draw.text((x1 - pad, head_cy), elapsed, font=small, fill=on_card(theme.text_dim), anchor="rm")

    for index, title_line in enumerate(title_lines(model, theme)):
        draw.text(
            (x0 + pad, head_cy + index * theme.title_line_h * scale),
            title_line,
            font=title_font,
            fill=on_card(theme.text),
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
            (
                marker_x,
                rows[0]["y"] * scale + theme.step_h * scale / 2,
                marker_x,
                rows[-1]["y"] * scale + theme.step_h * scale / 2,
            ),
            fill=_over(theme.row_fill, theme.connector),
            width=max(1, int(round(theme.scale))),
        )

    shown = model.steps[: len(rows)]

    # The running row wears a band of its own, under everything else on it, so the
    # step that is happening now is the one the eye lands on before it reads a word.
    for step, row in zip(shown, rows):
        if step.state != "running":
            continue
        band_top = row["y"] * scale + 1 * scale
        band_bottom = band_top + theme.step_h * scale - 2 * scale
        draw.rounded_rectangle(
            (x0 + pad * 0.45, band_top, x1 - pad * 0.45, band_bottom),
            radius=theme.inner_radius * scale * 0.6,
            fill=_over(theme.row_fill, rgba(CREAM, 16)),
        )

    for step, row in zip(shown, rows):
        cy = row["y"] * scale + theme.step_h * scale / 2
        running = step.state == "running"
        row_font = step_bold if running else step_font
        _draw_row_marker(draw, step.state, marker_x, cy, scale, theme, theme.row_fill)
        when = step_time(step, now)
        reserve = max(52 * scale, draw.textlength(when, font=time_font) + 10 * scale) if when else 52 * scale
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
            fill=on_card(words_fill),
            anchor="lm",
        )
        if when:
            draw.text(
                (time_right, cy),
                when,
                font=time_font,
                fill=on_card(theme.step_time_live if running else theme.text_dim),
                anchor="rm",
            )
        if note_under(step) and row["reason_y"] >= 0:
            note = font(theme.size("note"))
            for index, reason_line in enumerate(reason_lines(note_under(step), theme)):
                draw.text(
                    (text_x, (row["reason_y"] + index * theme.reason_line_h) * scale),
                    reason_line,
                    font=note,
                    fill=on_card(theme.text_dim),
                    anchor="lm",
                )

    line = more_line(model, rows)
    if geo["more_y"] is not None and line is not None:
        draw.text(
            (text_x, geometry_float(geo, "more_y") * scale),
            line,
            font=font(theme.size("note")),
            fill=on_card(theme.text_dim),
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
            fill=on_card(theme.text_dim),
            anchor="lm",
        )

    # The run's mode, where it belongs now: not a row of tabs on the face, but one
    # line at the foot of the card, read once per task. A person must be able to
    # see whether this run will touch the machine; they do not need to choose it
    # every time they look.
    if geo["footer_y"] is not None:
        footer = font(theme.size("note"))
        footer_y = geometry_float(geo, "footer_y") * scale
        mode_text = model.mode_name()
        # Cream, with a hairline under it: the two things that say "this is a value
        # you can change" without drawing a button on a surface that has no buttons.
        # No caret: a triangle promises a list, and this press moves to the next mode
        # instead, so the mark would be promising something the control does not do.
        draw.text((x0 + pad, footer_y), mode_text, font=footer, fill=on_card(theme.text), anchor="lm")
        mode_w = draw.textlength(mode_text, font=footer)
        draw.line(
            (
                x0 + pad,
                footer_y + theme.footer_h * scale * 0.42,
                x0 + pad + mode_w,
                footer_y + theme.footer_h * scale * 0.42,
            ),
            fill=_over(theme.row_fill, rgba(CREAM, 60)),
            width=max(1, int(round(scale))),
        )
        draw.text(
            (x1 - pad, geometry_float(geo, "footer_y") * scale),
            "Esc twice stops",
            font=footer,
            fill=on_card(theme.text_dim),
            anchor="rm",
        )


# --- the question ------------------------------------------------------------


def decision_boxes_at(geometry: dict[str, object], theme: PillTheme) -> dict[bool, tuple[int, int, int, int]]:
    """The two answers' pixel boxes, from the geometry the frame was painted with.

    One source for the picture and the target: the painter draws these and the hit
    test answers from them, so a button cannot move without its target moving with
    it. Empty when this state is not asking a question.
    """
    if geometry.get("decision_y") is None:
        return {}
    y = geometry_float(geometry, "decision_y")
    right = theme.width - theme.padding_x

    def box(x0: float, x1: float) -> tuple[int, int, int, int]:
        scale = theme.scale
        return round(x0 * scale), round(y * scale), round(x1 * scale), round((y + 32) * scale)

    # Yes is the widest thing on the row and No is beside it, smaller: the answer
    # that lets the run touch the machine has to be the one the eye lands on.
    return {False: box(right - 184, right - 112), True: box(right - 100, right)}


def decision_boxes(model: PillModel, theme: PillTheme) -> dict[bool, tuple[int, int, int, int]]:
    """Pixel hit boxes for this model's question, shared by the renderer and the window."""
    if not model.question:
        return {}
    return decision_boxes_at(panel_geometry(model, theme), theme)


def _draw_decision(draw: ImageDraw.ImageDraw, model: PillModel, theme: PillTheme, now: float) -> None:
    """The two answers to a question, with Yes as the one that is obviously the answer.

    This is the one moment the surface asks a person to authorise an action, so the
    two buttons may not look like the same weight: Yes is filled with cream and its
    word is ink, and No is a hairline with a quiet word in it. A person who cannot
    tell which one to press presses neither, and then the safest-looking thing to do
    is to do nothing while the question runs out.
    """
    boxes = decision_boxes(model, theme)
    if not boxes:
        return
    yes_font = font(theme.size("caption"), bold=True)
    no_font = font(theme.size("caption"))
    for approved, bounds in boxes.items():
        x0, y0, x1, y1 = bounds
        if approved:
            draw.rounded_rectangle(bounds, radius=4 * theme.scale, fill=rgba(CREAM, 255))
            draw.text(((x0 + x1) / 2, (y0 + y1) / 2), "Yes", font=yes_font, fill=rgba(INK, 255), anchor="mm")
        else:
            draw.rounded_rectangle(
                bounds,
                radius=4 * theme.scale,
                outline=rgba(CREAM, 90),
                width=max(1, int(round(theme.scale))),
            )
            draw.text(((x0 + x1) / 2, (y0 + y1) / 2), "No", font=no_font, fill=rgba(CREAM, 190), anchor="mm")
    y0, y1 = boxes[False][1::2]
    draw.text(
        (theme.padding_x * theme.scale, (y0 + y1) / 2),
        f"{model.answer_seconds(now)} s left  \u00b7  Esc twice stops",
        font=font(theme.size("note")),
        fill=theme.text_dim,
        anchor="lm",
    )


# --- the surface -------------------------------------------------------------


def render(model: PillModel, theme: PillTheme | None = None, at: float | None = None) -> Image.Image:
    """The surface for this state, as an RGBA image at the theme's scale.

    One path, drawn in the order a person reads it: the eye, the line under it, the
    task's card, the question. There is no panel body behind any of it - the window
    is layered and transparent, so the eye floats over the desktop the way a small
    object should, and the card and the caption carry only the ground their own
    words need.
    """
    import time as _time

    theme = theme or PillTheme()
    now = _time.monotonic() if at is None else at
    geo = panel_geometry(model, theme, now)
    width = int(round(geometry_float(geo, "width") * theme.scale))
    height = int(round(geometry_float(geo, "height") * theme.scale))
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    _draw_eye(draw, model, theme, geo, now)
    _draw_caption(draw, model, theme, geo, now)
    if geo["card"] is not None:
        _draw_now(draw, model, theme, geo, now)
    _draw_decision(draw, model, theme, now)
    return image


def render_scaled(model: PillModel, scale: float = 2.0, at: float | None = None) -> Image.Image:
    """The same surface at a higher scale, for the preview and for high-DPI screens."""
    return render(model, PillTheme().scaled(scale), at=at)


def render_mark(state: MarkState, theme: PillTheme | None = None, *, size: int = 96) -> Image.Image:
    """A row's mark alone, large: how the design preview shows each of the seven."""
    theme = theme or PillTheme().scaled(1.0)
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    pad = max(1, int(round(size * 0.06)))
    _draw_mark(ImageDraw.Draw(image), (pad, pad, size - pad, size - pad), theme, state)
    return image
