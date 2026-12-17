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
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .mark import GRID, MARKS, STROKE, MarkState, icon_for, step_icon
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


def _cap(draw: ImageDraw.ImageDraw, x: float, y: float, colour: Any, width: int) -> None:
    """A round end on a stroke, so a mark does not end in a squared-off cut."""
    r = width / 2
    draw.ellipse((x - r, y - r, x + r, y + r), fill=colour)


def _draw_icon(draw: ImageDraw.ImageDraw, name: str, cx: float, cy: float, size: float, theme: PillTheme) -> None:
    """One state mark, drawn from its geometry on the 24 unit grid.

    The grid is scaled to `size`, so the stroke keeps its weight relative to the
    mark at every size instead of thinning out as the mark gets bigger.
    """
    u = size / GRID
    width = max(1, int(round(STROKE * u)))
    left = cx - size / 2
    top = cy - size / 2
    geom = MARKS[name]
    stroke = theme.mark_stroke
    for points in geom["strokes"]:
        px = [(left + x * u, top + y * u) for x, y in points]
        draw.line(px, fill=stroke, width=width, joint="curve")
        _cap(draw, px[0][0], px[0][1], stroke, width)
        _cap(draw, px[-1][0], px[-1][1], stroke, width)
    for gx, gy, r, start_angle, end_angle in geom["arcs"]:
        draw.arc(
            (left + (gx - r) * u, top + (gy - r) * u, left + (gx + r) * u, top + (gy + r) * u),
            start=start_angle,
            end=end_angle,
            fill=stroke,
            width=width,
        )
        for angle in (start_angle, end_angle):
            rad = math.radians(angle)
            _cap(draw, left + (gx + r * math.cos(rad)) * u, top + (gy + r * math.sin(rad)) * u, stroke, width)
    for gx, gy, r, accent in geom["dots"]:
        colour = theme.mark_accent if accent else stroke
        draw.ellipse(
            (left + (gx - r) * u, top + (gy - r) * u, left + (gx + r) * u, top + (gy + r) * u),
            fill=colour,
        )


def _draw_mark(
    draw: ImageDraw.ImageDraw, box: tuple[float, float, float, float], theme: PillTheme, state: MarkState
) -> None:
    """The state's own mark, drawn at the size the box gives it."""
    x0, y0, x1, y1 = box
    size = min(x1 - x0, y1 - y0)
    _draw_icon(draw, icon_for(state.phase), (x0 + x1) / 2, (y0 + y1) / 2, size, theme)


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


def _draw_step_mark(draw: ImageDraw.ImageDraw, state: str, x: float, y: float, scale: float, colour: Any) -> None:
    """A step's mark, drawn as shapes: no font has to contain it.

    The marks used to be characters (a tick, a chevron), and the chevron came out as
    an empty box on Windows because the font had no glyph for it. A shape cannot be
    missing from a font, and it scales with the pill.
    """
    u = scale
    width = max(1, round(1.6 * u))
    cx = x + 4 * u  # the mark sits in a 9px column; the step text starts 16px in
    if state == "done":
        draw.line([(cx - 3.5 * u, y), (cx - 1 * u, y + 3 * u), (cx + 4 * u, y - 3.5 * u)], fill=colour, width=width, joint="curve")
    elif state == "running":
        draw.line([(cx - 2 * u, y - 4 * u), (cx + 2.5 * u, y), (cx - 2 * u, y + 4 * u)], fill=colour, width=width, joint="curve")
    elif state == "failed":
        draw.line([(cx - 3 * u, y - 3 * u), (cx + 3 * u, y + 3 * u)], fill=colour, width=width)
        draw.line([(cx - 3 * u, y + 3 * u), (cx + 3 * u, y - 3 * u)], fill=colour, width=width)
    else:
        r = 1.4 * u
        draw.ellipse([(cx - r, y - r), (cx + r, y + r)], fill=colour)


def _draw_steps(draw: ImageDraw.ImageDraw, model: PillModel, theme: PillTheme, left: float, right_limit: float) -> None:
    """The plan as a list under a small heading: done, running, pending, each marked."""
    scale = theme.scale
    size = int(theme.font_small * scale)
    line_font = font(size)
    draw.text(
        (left, 22 * scale),
        "Running your plan",
        font=font(int(theme.font_small * scale)),
        fill=theme.text_dim,
        anchor="lm",
    )
    top = 46 * scale
    shown = model.steps[: theme.max_steps]
    for index, step in enumerate(shown):
        y = top + index * 22 * scale
        if step.state == "done":
            colour = theme.step_done
        elif step.state == "running":
            colour = theme.step_running
        elif step.state == "failed":
            colour = theme.stop_hover
        else:
            colour = theme.step_pending
        _draw_step_mark(draw, step.state, left, y, scale, colour)
        text = fit_text(draw, step.text, line_font, right_limit - left - 16 * scale)
        draw.text((left + 16 * scale, y), text, font=line_font, fill=colour, anchor="lm")
    if len(model.steps) > len(shown):
        draw.text(
            (left, top + len(shown) * 22 * scale),
            f"+{len(model.steps) - len(shown)} more",
            font=line_font,
            fill=theme.text_dim,
            anchor="lm",
        )


def _clock(seconds: float) -> str:
    seconds = max(0, int(seconds))
    return f"{seconds // 60}:{seconds % 60:02d}"


def _took(seconds: float) -> str:
    return f"{seconds:.1f} s"


def _draw_row_marker(draw: ImageDraw.ImageDraw, state: str, cx: float, cy: float, scale: float, theme: PillTheme) -> None:
    """Done, running and failed draw their own mark. Pending is a quiet ring."""
    size = theme.px_row_mark()
    r = size / 2
    name = step_icon(state)
    if name is None:
        # No mark of its own: a pending step says "not yet" with a ring that does
        # not ask to be read, and nothing else.
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), outline=theme.text_dim, width=max(1, round(1.2 * scale)))
        return
    _draw_icon(draw, name, cx, cy, size, theme)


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
    colour = theme.stop_hover if worst == "failed" else theme.text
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
        row_colour = theme.text_dim if dim else (theme.stop_hover if step.state == "failed" else theme.text)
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
        outline=theme.border,
        width=max(1, int(scale)),
    )
    image.alpha_composite(body)

    draw = ImageDraw.Draw(image)
    mid_y = height / 2
    pad = theme.px_padding
    cursor = float(pad)

    mark_size = theme.px_mark_plan() if model.phase == "plan" else theme.px_mark()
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
    return image


def render_scaled(model: PillModel, scale: float = 2.0, at: float | None = None) -> Image.Image:
    """The same pill at a higher scale, for the preview and for high-DPI screens."""
    return render(model, PillTheme().scaled(scale), at=at)


def render_mark(state: MarkState, theme: PillTheme | None = None, *, size: int = 96) -> Image.Image:
    """The mark alone, large: how the design preview shows each animation state."""
    theme = theme or PillTheme().scaled(1.0)
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    _draw_mark(ImageDraw.Draw(image), (4, 4, size - 4, size - 4), theme, state)
    return image
