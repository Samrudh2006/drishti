"""The design preview image.

This is not a screenshot and says so in the image itself: no Windows machine has
run the widget yet. What it is, is the surface's own `render()` output for the
states a person meets, at the preview's scale, laid out the way it will appear
over a desktop - so the geometry, the colours, the spacing and the wording can be
judged before the first Windows run, and the first Windows run can be compared
against it.

Everything here is the widget's own drawing: the eye is `pill.eye`, the surface is
`draw.render`, and the seven marks are his artwork opened from the pill's own
assets. The preview cannot drift from the product because it does not draw any of
it a second time.
"""

from __future__ import annotations

import time
from pathlib import Path

from PIL import Image, ImageDraw

from .draw import STATE_MARKS, artwork, font, render_scaled
from .model import PillModel
from .palette import CREAM, INK, MARIGOLD, SHADOW, rgba
from .theme import PillTheme

# Tall enough for the states, the eye's own row and the footer under it.
CANVAS = (1500, 2600)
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
    draw.rounded_rectangle((90, 700, 760, 1100), radius=18, fill=rgba(INK, 220))
    draw.rounded_rectangle((820, 740, 1410, 1080), radius=18, fill=rgba(INK, 190))
    return canvas


def state_models() -> list[tuple[str, PillModel, str]]:
    """The states a person meets, in the order they meet them, and what each one shows."""
    now = time.monotonic()

    listening = PillModel().listening()
    for level in (0.06, 0.1, 0.18, 0.26, 0.19, 0.12, 0.2, 0.3, 0.22, 0.14):
        listening.level(level)
    listening.level_at = now

    heard = PillModel().heard("open chrome and search the railway timetable")

    plan = (
        PillModel()
        .heard("search the railway timetable")
        .plan(
            ["open Chrome", "focus the address bar", "type the search", "press Enter"],
            queue=["open the calendar"],
        )
    )
    plan.title = "search the railway timetable"
    plan.set_mode("background")
    plan.task_started = now - 4.2
    plan.steps[0].state, plan.steps[0].took = "done", 0.9
    plan.steps[1].state, plan.steps[1].took = "done", 1.1
    plan.steps[2].state, plan.steps[2].started = "running", now - 1.2

    approval = PillModel().ask("Run this? open chrome and clear the downloads folder", now + 20)

    done = PillModel().plan(["open Chrome", "press Enter"])
    done.title = "open Chrome"
    done.steps[0].state, done.steps[0].took = "done", 0.8
    done.steps[1].state, done.steps[1].took = "done", 0.4
    done.done_at = now - 0.4
    done.blink(now - 0.12)

    failed = PillModel().failed("the browser would not start")

    return [
        ("1  At rest", PillModel(), "the eye and nothing else: no wordmark, no rows, no tabs"),
        ("2  Listening", listening, "the pupil opens, the ring breathes on the real microphone level"),
        ("3  Heard", heard, "what it heard, under the eye, then it fades"),
        ("4  Working", plan, "the task in full: its name, its steps, the one that is running"),
        ("5  Needs you", approval, "the question, the two answers, and the seconds left"),
        ("6  Done", done, "one blink, then the card folds back to the eye"),
        ("7  Failed", failed, "the eye narrows and the sentence stays until the next state"),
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
    draw.text((70 + title_width + 18, 64), "the eye", font=sub_font, fill=ACCENT)
    draw.text((70, 104), "DESIGN PREVIEW \u2014 not a screenshot", font=font(22, bold=True), fill=TITLE)
    theme_at_100 = PillTheme()
    resting = theme_at_100.height
    tallest = theme_at_100.height_for(PillModel().plan(["a", "b", "c", "d"], queue=["another one after this"]))
    draw.text(
        (70, 140),
        f"Rendered from the widget's own drawing code at {scale:g}x: the real geometry, colours and wording.",
        font=note_font,
        fill=NOTE,
    )
    draw.text(
        (70, 162),
        f"The surface is 420 x {resting} at rest with the eye 148 x 84, and 420 x {tallest} with a task, "
        f"a queue line and four steps.",
        font=note_font,
        fill=NOTE,
    )
    draw.text(
        (70, 184),
        "No Windows machine has run this yet. The widget draws with Segoe UI; this preview uses DejaVu Sans.",
        font=note_font,
        fill=NOTE,
    )

    y = 250
    theme = PillTheme().scaled(scale)
    surface_w = theme.px_width
    for caption, model, detail in state_models():
        draw.text((70, y + 6), caption, font=caption_font, fill=TITLE)
        draw.text((70, y + 30), detail, font=detail_font, fill=CAPTION)
        surface = render_scaled(model, scale, at=time.monotonic())
        canvas.alpha_composite(surface, (420, y))
        # A hairline box marks the widget's exact bounds, so the size is visible.
        draw.rounded_rectangle(
            (420, y, 420 + surface_w - 1, y + surface.height - 1),
            radius=theme.px_radius,
            outline=(255, 255, 255, 22),
        )
        y += surface.height + 34

    # His seven drawings, large, with what each one is. They are still pictures and
    # they are the rows' vocabulary now, not the surface's: the eye is the surface.
    draw.text((70, y + 6), "His seven marks", font=caption_font, fill=TITLE)
    draw.text(
        (70, y + 30),
        "his own drawings, one per state of a step row: the lid, the iris and the rim carry it",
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
        "The hairline marks the widget's exact pixel bounds. Nothing on the surface is decorative: "
        "the eye's motion is the run's own state.",
        font=note_font,
        fill=NOTE,
    )
    return canvas


def write_preview(path: str | Path, scale: float = 1.5) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    build_preview(scale).convert("RGB").save(target, format="PNG")
    return target
