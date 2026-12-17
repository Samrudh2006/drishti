"""The design preview image.

This is not a screenshot and says so in the image itself: no Windows machine has
run the widget yet. What it is, is the widget's own `render()` output for each of
its seven states, at 2x, laid out the way it will appear over a desktop - so the
geometry, the colours, the spacing and the wording can be judged before the first
Windows run, and the first Windows run can be compared against it.

The marks in it are his artwork, opened from the pill's own assets, so the preview
cannot drift from what the pill draws: it is the same file the panel pastes.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from .draw import STATE_MARKS, artwork, font, render_scaled
from .palette import CREAM, INK, MARIGOLD, SHADOW, rgba
from .model import PillModel
from .theme import PillTheme

# Tall enough for the seven states, the mark's own section and the footer under it:
# the footer used to be placed from the canvas edge and landed on the section above.
# The panel is a card now rather than a strip, so the seven of them need more room.
CANVAS = (1500, 3000)
# The desktop behind the pills: ink over black, so the gradient is still brand.
BACKGROUND_TOP = rgba(INK, 255)
BACKGROUND_BOTTOM = rgba(INK, 120)
CAPTION = rgba(CREAM, 170)
TITLE = rgba(CREAM, 255)
NOTE = rgba(CREAM, 150)
ACCENT = rgba(MARIGOLD, 255)


def _desktop(width: int, height: int) -> Image.Image:
    """A quiet simulated desktop: a gradient, and two soft window shapes behind."""
    canvas = Image.new("RGBA", (width, height), (*SHADOW, 255))
    draw = ImageDraw.Draw(canvas)
    for y in range(height):
        blend = y / max(1, height - 1)
        draw.line(
            (0, y, width, y),
            fill=(
                int(BACKGROUND_TOP[0] + (BACKGROUND_BOTTOM[0] - BACKGROUND_TOP[0]) * blend),
                int(BACKGROUND_TOP[1] + (BACKGROUND_BOTTOM[1] - BACKGROUND_TOP[1]) * blend),
                int(BACKGROUND_TOP[2] + (BACKGROUND_BOTTOM[2] - BACKGROUND_TOP[2]) * blend),
                255,
            ),
        )
    draw.rounded_rectangle((90, 560, 760, 960), radius=18, fill=rgba(INK, 220))
    draw.rounded_rectangle((820, 600, 1410, 940), radius=18, fill=rgba(INK, 190))
    return canvas


def state_models() -> list[tuple[str, PillModel, str]]:
    """The seven states, in the order the user meets them."""
    hold = PillModel()
    listening = PillModel().listening()
    listening.set_cursor(0.72, -0.38)
    for level in (
        0.04, 0.06, 0.05, 0.09, 0.16, 0.24, 0.13, 0.08, 0.19, 0.28, 0.22, 0.11,
        0.07, 0.12, 0.2, 0.26, 0.15, 0.09, 0.06, 0.14, 0.23, 0.31, 0.18, 0.1,
        0.07, 0.13, 0.21, 0.16,
    ):
        listening.level(level)
    heard = PillModel().heard("open chrome and search the railway timetable")
    plan = PillModel().heard("search the railway timetable").plan(
        ["open Chrome", "focus the address bar", "type the search", "press Enter"],
        queue=["open the calendar"],
    )
    plan.title = "search the railway timetable"
    plan.set_mode("background")
    plan.task_started = 95.0
    plan.steps[0].state, plan.steps[0].took = "done", 0.9
    plan.steps[1].state, plan.steps[1].took = "done", 1.1
    plan.steps[2].state, plan.steps[2].due_at = "running", 103.4
    stopped = PillModel().stopped("you stopped it").set_mode("drive")
    muted = PillModel(muted=True)
    camera = PillModel().set_camera(True)
    return [
        ("1  Ready", hold, "the header, the voice row, the run's mode"),
        ("2  Muted", muted, "the mic is crossed out, and the row says so"),
        ("3  Listening", listening, "the waveform is the real microphone level"),
        ("4  Heard", heard, "what it heard, before it acts"),
        ("5  Working", plan, "the task, its clock, Stop, and the steps"),
        ("6  Camera on", camera, "the lens is open, and the header says so"),
        ("7  Stopped", stopped, "why it stopped, and in which mode"),
    ]


def build_preview(scale: float = 1.5) -> Image.Image:
    width, height = CANVAS
    canvas = _desktop(width, height)
    draw = ImageDraw.Draw(canvas)

    title_font = font(34, bold=True)
    sub_font = font(19)
    note_font = font(16)
    caption_font = font(17, bold=True)
    detail_font = font(15)

    draw.text((70, 56), "DRISHTI", font=title_font, fill=TITLE)
    title_width = draw.textlength("DRISHTI", font=title_font)
    draw.text((70 + title_width + 18, 64), "listening pill", font=sub_font, fill=ACCENT)
    draw.text((70, 104), "DESIGN PREVIEW \u2014 not a screenshot", font=font(22, bold=True), fill=TITLE)
    theme_at_100 = PillTheme()
    resting = theme_at_100.height
    tallest = theme_at_100.plan_height(4, queued=1)
    draw.text(
        (70, 140),
        f"Rendered from the widget's own drawing code at {scale:g}x: the real geometry, colours and wording.",
        font=note_font,
        fill=NOTE,
    )
    draw.text(
        (70, 162),
        f"The panel is 420 x {resting} px at 100% scaling with nothing running, drawn here at "
        f"{int(420 * scale)} x {int(resting * scale)}; with a task and four steps it is 420 x {tallest}.",
        font=note_font,
        fill=NOTE,
    )
    draw.text(
        (70, 184),
        "No Windows machine has run this yet. The widget draws with Segoe UI; this preview uses DejaVu Sans.",
        font=note_font,
        fill=NOTE,
    )

    y = 268
    theme = PillTheme().scaled(scale)
    pill_w = theme.px_width
    for caption, model, detail in state_models():
        draw.text((70, y + 6), caption, font=caption_font, fill=TITLE)
        draw.text((70, y + 30), detail, font=detail_font, fill=CAPTION)
        pill = render_scaled(model, scale, at=100.0)
        canvas.alpha_composite(pill, (420, y))
        # A hairline box marks the widget's exact bounds, so the size is visible.
        draw.rounded_rectangle(
            (420, y, 420 + pill_w - 1, y + pill.height - 1), radius=theme.px_radius, outline=(255, 255, 255, 22)
        )
        y += max(theme.px_height, int(round(theme.height_for(model) * theme.scale))) + 32

    # His seven drawings, large, with what each one is. They are still pictures, so
    # there is no motion here to judge: this row is the whole vocabulary.
    draw.text((70, y + 6), "His seven marks", font=caption_font, fill=TITLE)
    draw.text(
        (70, y + 30),
        "his own drawings, one per state: the lid, the iris and the rim carry it, and nothing moves",
        font=detail_font,
        fill=CAPTION,
    )
    marks = [
        ("hold", "at rest, pupil centred"),
        ("listen", "a marigold ring on the iris"),
        ("confirm", "the lid lowered"),
        ("say", "half lid, brighter iris"),
        ("plan", "an arc above the lid"),
        ("stopped", "two bars in the pupil"),
        ("error", "a red-rust rim"),
    ]
    mark_y = y + 62
    mark_x = 420
    for name, note in marks:
        tile = artwork(STATE_MARKS[name]).resize((88, 88), Image.Resampling.LANCZOS)
        draw.rounded_rectangle((mark_x - 6, mark_y - 6, mark_x + 94, mark_y + 94), radius=14, fill=rgba(INK, 235))
        canvas.alpha_composite(tile, (mark_x, mark_y))
        draw.text((mark_x, mark_y + 100), name, font=caption_font, fill=TITLE)
        # The note wraps inside the column instead of running into its neighbour.
        words = note.split()
        line = ""
        line_y = mark_y + 122
        for word in words:
            trial = f"{line} {word}".strip()
            if draw.textlength(trial, font=detail_font) > 118 and line:
                draw.text((mark_x, line_y), line, font=detail_font, fill=CAPTION)
                line_y += 18
                line = word
            else:
                line = trial
        if line:
            draw.text((mark_x, line_y), line, font=detail_font, fill=CAPTION)
        mark_x += 148

    draw.text(
        (70, max(height - 54, mark_y + 150)),
        "The hairline marks the widget's exact pixel bounds. Nothing in the pill is decorative: "
        "the waveform is microphone level.",
        font=note_font,
        fill=NOTE,
    )
    return canvas


def write_preview(path: str | Path, scale: float = 1.5) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    build_preview(scale).convert("RGB").save(target, format="PNG")
    return target
