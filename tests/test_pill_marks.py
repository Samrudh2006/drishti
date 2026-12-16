"""The pill's step marks are shapes, at every scale, and a finished task shows as finished."""

from __future__ import annotations

from PIL import Image

from drishti.pill import draw
from drishti.pill.feed import PillFeed


def feed() -> PillFeed:
    f = PillFeed()
    f.plan_shown(['open "Notepad"', 'type "hello"', 'press return', 'done "ok"'])
    f.command('open "Notepad"')
    f.result(True)
    f.command('type "hello"')
    f.result(False)
    f.command("press return")
    return f


def mark_column_has_ink(img: Image.Image, scale: float) -> list[bool]:
    """For each of the four rows: is there anything drawn where the mark goes?"""
    out = []
    for index in range(4):
        y = int((76 + index * 24 + 12) * scale)
        # the marker column: left of where the step text starts, right of the margin
        box = (int(52 * scale), y - int(8 * scale), int(70 * scale), y + int(8 * scale))
        region = img.convert("RGB").crop(box)
        bg = region.getpixel((0, 0))
        out.append(any(px != bg for px in region.getdata()))
    return out


def test_every_state_draws_a_mark_at_both_scales() -> None:
    f = feed()
    for scale in (1.0, 2.0):
        img = draw.render(f.model) if scale == 1.0 else draw.render_scaled(f.model, 2.0)
        assert all(mark_column_has_ink(img, scale)), (scale, mark_column_has_ink(img, scale))


def test_the_marks_do_not_use_a_font_glyph() -> None:
    source = (draw.__file__).replace(".pyc", ".py")
    text = open(source, encoding="utf-8").read()
    for glyph in ("\\u2713", "\\u203a", "\\u2715"):
        assert glyph not in text, glyph


def test_a_finished_task_ticks_every_step_including_the_closing_done() -> None:
    f = feed()
    f.finished(ok=True)
    assert [s.state for s in f.model.steps] == ["done", "failed", "done", "done"]
