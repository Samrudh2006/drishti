"""Drawing the pill.

The same function draws the widget on screen and the design preview image, which
is why the preview can be trusted as a picture of the real thing: it is the real
drawing code, at the real geometry and colours, only supersampled for a clean
edge.

Everything is drawn from shapes: the microphone, the waveform, the stop control.
There is no image asset to ship, and nothing here needs a display.
"""

from __future__ import annotations


import math
from functools import lru_cache


from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .mark import MarkState, eye, mark_tint, pulse_lift, pulse_progress, step_mark
from .model import PillModel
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
    width = max(1, int(round(2 * theme.scale)))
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


def _draw_mark(
    draw: ImageDraw.ImageDraw,
    box: tuple[float, float, float, float],
    theme: PillTheme,
    state: MarkState,
    colour: tuple[int, int, int, int] | None = None,
    tint: tuple[int, int, int, int] | None = None,
) -> None:
    """The living mark: a round lens with an iris ring, a dark pupil and a catchlight.

    Every length comes from `mark.eye()`, which builds the shape out of fractions
    of this box, so the same mark keeps its rim, its iris ring and its catchlight at
    any size it is drawn at. The strokes are part of that: a fixed two pixels reads
    as a heavy rim at 30 px and disappears at 280 px, which is exactly how a lens
    turns into a green disc.

    Two overrides, for the two step rows that need one. `tint` recolours the rim,
    the iris ring and the catchlight, which is how a running row takes the live
    marigold. `colour` recolours the whole mark, pupil included, which is how a
    pending row draws the HOLD mark dimmed.
    """
    if colour is not None:
        tint = colour
    elif tint is None:
        tint = mark_tint(state, theme)
    shape = eye(box, state, theme)
    draw.ellipse(shape.lens, fill=theme.mark_lens_fill)
    draw.ellipse(shape.lens, outline=tint, width=shape.rim)
    iris_x, iris_y, iris_radius = shape.iris
    draw.ellipse(
        (iris_x - iris_radius, iris_y - iris_radius, iris_x + iris_radius, iris_y + iris_radius),
        outline=tint,
        width=shape.inner,
    )
    pupil_x, pupil_y, pupil_radius = shape.pupil
    pupil = colour if colour is not None else theme.pupil_fill
    draw.ellipse((pupil_x - pupil_radius, pupil_y - pupil_radius, pupil_x + pupil_radius, pupil_y + pupil_radius), fill=pupil)
    glint_x, glint_y, glint_radius = shape.glint
    # The catchlight is the light, not the phase. Drawn in the phase colour it
    # vanished where that colour sits on the leaf lens: kumkum is 1.54:1 against
    # the lens and marigold 3.65:1, so at 18 px the error and listen marks lost the
    # one highlight that tells them apart from a flat disc. It stays cream, which
    # is 7.10:1 on the lens, and keeps the phase colour only where a caller has
    # asked for a whole-mark recolour (the dimmed pending row).
    glint_fill = colour if colour is not None else theme.mark_lens
    if pulse_lift(pulse_progress(state, theme), theme) > 0.0:
        # Only while an action is pulsing: the antialiased edge is what makes each
        # frame of the lift a different picture, and the mark at rest keeps the
        # crisp edge it has always had.
        _soft_disc(draw, glint_x, glint_y, glint_radius, glint_fill)
    else:
        draw.ellipse(
            (glint_x - glint_radius, glint_y - glint_radius, glint_x + glint_radius, glint_y + glint_radius),
            fill=glint_fill,
        )


def _soft_disc(draw: ImageDraw.ImageDraw, cx: float, cy: float, radius: float, fill: tuple[int, ...]) -> None:
    """A disc with an antialiased edge, at a fractional radius.

    `draw.ellipse` rounds its box to whole pixels, so a catchlight growing over a
    pulse drew the same disc for three frames and then jumped: a person watching
    sees a light turning on rather than lifting. This computes each pixel's
    coverage from the exact distance to the centre instead, so every frame of the
    pulse is a slightly different picture and the edge is soft only where the
    light actually is - the rest of the mark stays a crisp shape.

    The tile is the disc's own box, so the cost is a few hundred pixels a frame:
    measured at 0.05 ms for a 6 px catchlight.
    """
    image = getattr(draw, "_image", None) or getattr(draw, "im", None)
    if image is None:  # pragma: no cover - a draw object with no image behind it
        draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=fill)
        return
    span = int(radius) + 2
    left = int(math.floor(cx - span))
    top = int(math.floor(cy - span))
    size = max(1, span * 2 + 1)
    tile = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    pixels = tile.load()
    alpha = fill[3] if len(fill) > 3 else 255
    for y in range(size):
        dy = top + y + 0.5 - cy
        for x in range(size):
            dx = left + x + 0.5 - cx
            coverage = radius - math.hypot(dx, dy) + 0.5
            if coverage <= 0:
                continue
            pixels[x, y] = (fill[0], fill[1], fill[2], int(alpha * min(1.0, coverage)))
    image.alpha_composite(tile, dest=(left, top))


def _draw_wave(draw: ImageDraw.ImageDraw, model: PillModel, theme: PillTheme, left: float, mid_y: float) -> None:
    bar_w = theme.wave_width * theme.scale
    gap = theme.wave_gap * theme.scale
    min_h = theme.wave_min * theme.scale
    max_h = theme.wave_max * theme.scale
    colour = theme.wave_idle_colour if model.is_still() else theme.wave_colour
    levels = model.levels[-model.bars :]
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


def _draw_queue(draw: ImageDraw.ImageDraw, model: PillModel, theme: PillTheme, left: float, y: float) -> None:
    """What is waiting behind this plan, in one dim line.

    Several instructions given in one breath all run, one after another. Without
    this line the pill shows the first and the rest look dropped.
    """
    if not model.queue:
        return
    scale = theme.scale
    count = len(model.queue)
    head = f"then {count} more" if count > 1 else "then 1 more"
    first = " ".join(model.queue[0].split())
    if len(first) > 30:
        first = first[:29].rstrip() + "\u2026"
    text = f"{head} \u00b7 next: {first}"
    font_used = font(int(theme.font_small * scale))
    fitted = fit_text(draw, text, font_used, max(40.0, theme.px_width - left - theme.px_padding))
    draw.text((left, y), fitted, font=font_used, fill=theme.text_dim, anchor="lm")


def _draw_camera(draw: ImageDraw.ImageDraw, theme: PillTheme, cx: float, cy: float) -> None:
    """A small camera mark: a body with a lens, drawn from shapes."""
    size = theme.camera_size * theme.scale
    body = (cx - size / 2, cy - size * 0.32, cx + size / 2, cy + size * 0.32)
    draw.rounded_rectangle(body, radius=size * 0.18, outline=theme.camera_colour, width=max(1, int(2 * theme.scale)))
    # the lens
    radius = size * 0.20
    draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=theme.camera_colour)
    # the little viewfinder bump
    draw.rectangle((cx - size * 0.12, body[1] - size * 0.16, cx + size * 0.12, body[1]), fill=theme.camera_colour)


def _draw_stop(draw: ImageDraw.ImageDraw, theme: PillTheme, cx: float, cy: float) -> None:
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


def _took(seconds: float) -> str:
    return f"{seconds:.1f} s"


def _draw_row_marker(draw: ImageDraw.ImageDraw, state: str, cx: float, cy: float, scale: float, theme: PillTheme) -> None:
    """A row shows the eye, in the phase that matches the row.

    done is the thinking eye, running the acting eye, failed the error eye, and a
    pending step is the HOLD eye dimmed, because a step that has not run is waiting
    on the user. No row gets a shape of its own: the widget has one vocabulary.
    """
    size = theme.px_row_mark()
    phase = step_mark(state)
    box = (cx - size / 2, cy - size / 2, cx + size / 2, cy + size / 2)
    if phase is None:
        draw.ellipse(box, outline=theme.text_dim, width=max(1, round(1.2 * scale)))
        return
    if state == "pending":
        _draw_mark(draw, box, theme, MarkState(phase), colour=theme.text_dim)
        return
    if state == "running":
        # The live marigold the listening mark already uses. The acting eye and the
        # thinking eye differ only in what the pupil does over time, so at rest a
        # finished step and a running one would look the same; the live colour is
        # the brand's own and separates them without inventing a shape.
        _draw_mark(draw, box, theme, MarkState(phase), tint=theme.wave_colour)
        return
    _draw_mark(draw, box, theme, MarkState(phase))


def _draw_panel(draw: ImageDraw.ImageDraw, model: PillModel, theme: PillTheme, left: float, right_edge: float, now: float) -> None:
    """The task as a panel: its name and clock, a Stop pill, then one row per step.

    Header: the user's own name for the task on the left, the elapsed time, and a
    red Stop pill. Rows: a marker, the step in words, and a fixed-width column of
    time (how long a finished step took, a countdown on the current one, nothing on
    a pending one). The header follows the worst outcome in the list, so a failed
    step never sits under a header that says it is running.
    """
    scale = theme.scale
    small = font(int(theme.font_small * scale))
    big = font(int(theme.font_size * scale))
    worst = model.worst()

    # The Stop pill, far right.
    pill_w, pill_h = 68 * scale, 26 * scale
    px1 = right_edge
    px0 = px1 - pill_w
    py0 = 12 * scale
    draw.rounded_rectangle((px0, py0, px1, py0 + pill_h), radius=pill_h / 2, fill=theme.stop_hover)
    sq = 9 * scale
    sx, sy = px0 + 12 * scale, py0 + pill_h / 2
    draw.rounded_rectangle((sx, sy - sq / 2, sx + sq, sy + sq / 2), radius=1.5 * scale, fill=theme.text)
    draw.text((sx + sq + 7 * scale, sy), "Stop", font=small, fill=theme.text, anchor="lm")

    # The elapsed time, just left of the Stop pill.
    started = model.task_started
    elapsed = _clock(now - started) if started is not None else "0:00"
    clock_w = draw.textlength(elapsed, font=small)
    clock_x = px0 - 12 * scale - clock_w
    draw.text((clock_x, py0 + pill_h / 2), elapsed, font=small, fill=theme.text_dim, anchor="lm")

    # The task's name, or what went wrong with it.
    title = model.title or "Working"
    if worst == "failed":
        title = f"Stopped: {title}"
    # A failed run's words are cream, not kumkum: kumkum on the pill body is
    # 3.32:1, under the 4.5:1 WCAG AA floor for text at this size, so the words
    # were the one thing on the panel a person with ordinary eyesight could lose.
    # Kumkum keeps its meaning on the row marker, where it is a mark and not a word.
    colour = theme.text
    draw.text(
        (left, py0 + pill_h / 2),
        fit_text(draw, title, big, clock_x - left - 12 * scale),
        font=big,
        fill=colour,
        anchor="lm",
    )

    # The section label.
    label = {"failed": "Stopped", "done": "Done"}.get(worst, "Now")
    draw.text((left, 56 * scale), label, font=small, fill=theme.text_dim, anchor="lm")

    time_w = 60 * scale
    text_left = left + theme.px_row_mark() + 8 * scale
    text_right = right_edge - time_w - 8 * scale
    y = 76 * scale + 12 * scale
    shown = model.steps[: theme.max_steps]
    for step in shown:
        dim = step.state == "pending"
        # Same rule as the header: a failed step's words stay cream and the
        # kumkum moves to its marker, so the state is still unmistakable at 12 px
        # and the sentence the client sent is still readable.
        row_colour = theme.text_dim if dim else theme.text
        _draw_row_marker(draw, step.state, left + theme.px_row_mark() / 2, y, scale, theme)
        draw.text((text_left, y), fit_text(draw, step.text, small, text_right - text_left), font=small, fill=row_colour, anchor="lm")
        # The timing column: how long a finished step took, a countdown on the one
        # about to act, and nothing on a step that never ran. A failed step has no
        # duration worth printing, and 0.0 s reads as a measurement of nothing.
        if step.state == "done" and step.took is not None:
            draw.text((right_edge, y), _took(step.took), font=small, fill=theme.text_dim, anchor="rm")
        elif step.state == "running" and step.due_at is not None:
            draw.text((right_edge, y), f"in {max(0, int(round(step.due_at - now)))} s", font=small, fill=theme.text_dim, anchor="rm")
        if step.state == "failed" and step.reason:
            # The reason is the one thing a person needs when something stopped, so
            # it gets its own line under the row rather than being cut off in the
            # middle of a word in the row's own width.
            y += 14 * scale
            draw.text(
                (text_left, y),
                fit_text(draw, step.reason, small, right_edge - text_left),
                font=small,
                fill=theme.text_dim,
                anchor="lm",
            )
        y += 24 * scale
    if len(model.steps) > len(shown):
        draw.text((left, y), f"+{len(model.steps) - len(shown)} more", font=small, fill=theme.text_dim, anchor="lm")


def render(model: PillModel, theme: PillTheme | None = None, at: float | None = None) -> Image.Image:
    """The pill for this state, as an RGBA image at the theme's scale."""
    theme = theme or PillTheme()
    width = theme.px_width
    height = int(round(theme.height_for(model) * theme.scale))
    scale = theme.scale
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))

    # A soft shadow under the pill, so it reads as floating above the desktop.
    shadow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    shadow_box = (int(2 * scale), int(4 * scale), width - int(2 * scale), height - int(1 * scale))
    ImageDraw.Draw(shadow).rounded_rectangle(shadow_box, radius=theme.px_radius, fill=theme.shadow)
    image.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(radius=3 * scale)))

    body = Image.new("RGBA", (width, height), (0, 0, 0, 0))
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
    mid_y = height / 2
    pad = theme.px_padding
    cursor = float(pad)

    mark_size = theme.px_mark()
    # In the plan the pill is taller, so the mark sits on the heading line and
    # the steps run beside it instead of underneath it.
    mark_cy = 22 * scale if model.phase == "plan" else mid_y
    _draw_mark(
        draw, (cursor, mark_cy - mark_size / 2, cursor + mark_size, mark_cy + mark_size / 2), theme, model.mark(at)
    )
    cursor += mark_size + 10 * scale

    if model.shows_mic():
        icon = theme.icon_size * scale
        _draw_mic(draw, (cursor, mid_y - icon / 2, cursor + icon, mid_y + icon / 2), theme, model.muted)
        cursor += icon + 12 * scale

    stop_space = theme.stop_size * scale + 26 * scale if model.shows_stop() and model.phase != "plan" else 0
    right_limit = width - pad - stop_space

    if model.phase == "plan":
        import time as _time

        _draw_panel(draw, model, theme, cursor, width - pad, at if at is not None else _time.monotonic())
        if model.queue:
            rows = max(1, min(len(model.steps), theme.max_steps))
            _draw_queue(draw, model, theme, cursor, 76 * scale + rows * 24 * scale + 14 * scale)
    elif model.shows_wave() and not model.muted:
        _draw_wave(draw, model, theme, cursor, mid_y)
        cursor += theme.wave_span() * scale + 12 * scale
        text = fit_text(draw, "Listening\u2026", font(int(theme.font_small * scale)), right_limit - cursor)
        if text:
            draw.text((cursor, mid_y), text, font=font(int(theme.font_small * scale)), fill=theme.text_dim, anchor="lm")
    else:
        headline = model.headline()
        detail = model.detail()
        use_font = font(int(theme.font_size * scale))
        if detail:
            # Two lines: the headline above the middle, the detail below it.
            headline_y = mid_y - 10 * scale
            detail_y = mid_y + 12 * scale
            colour = theme.text if model.phase not in ("stopped", "error") else theme.text
            draw.text(
                (cursor, headline_y),
                fit_text(draw, headline, use_font, right_limit - cursor),
                font=use_font,
                fill=colour,
                anchor="lm",
            )
            draw.text(
                (cursor, detail_y),
                fit_text(draw, detail, font(int(theme.font_small * scale)), right_limit - cursor),
                font=font(int(theme.font_small * scale)),
                fill=theme.text_dim if model.phase != "error" else theme.stop_hover,
                anchor="lm",
            )
        else:
            colour = theme.text
            if model.phase == "hold" and model.muted:
                colour = theme.icon_muted
            draw.text(
                (cursor, mid_y),
                fit_text(draw, headline, use_font, right_limit - cursor),
                font=use_font,
                fill=colour,
                anchor="lm",
            )

    if model.camera:
        # The indicator sits at the far right in every state the camera can be on
        # in, because a lens that is open has to be visible wherever the pill is.
        camera_y = 22 * scale if model.phase == "plan" else mid_y
        _draw_camera(draw, theme, width - pad - (theme.camera_size * scale) / 2, camera_y)
    if model.shows_stop() and model.phase != "plan":
        _draw_stop(draw, theme, width - pad - (theme.stop_size * scale) / 2, theme.px_height / 2)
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
