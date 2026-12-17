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


def test_the_marks_are_drawn_from_geometry_and_need_no_image_asset() -> None:
    """Every mark is shapes on a grid, so there is no file to ship or to go missing."""
    from pathlib import Path

    from drishti.pill import mark

    for state in mark.STATES:
        geometry = mark.geometry(state)
        assert geometry["strokes"] or geometry["arcs"], state
        assert all(len(points) >= 2 for points in geometry["strokes"]), state
        assert all(radius > 0 for _, _, radius, _ in geometry["dots"]), state
    root = Path(__file__).resolve().parents[1]
    spec = (root / "packaging" / "drishti.spec").read_text(encoding="utf-8")
    assert "pill/marks" not in spec, "the marks are drawn now, so nothing has to ship them"
    pyproject = (root / "pyproject.toml").read_text(encoding="utf-8")
    assert "marks/*.png" not in pyproject


def test_the_mark_is_bigger_than_it_was_and_still_fits_the_pill() -> None:
    """He said the glyph was too small. 48 px beside the prompt, inside a 64 px pill."""
    from drishti.pill.theme import PillTheme

    theme = PillTheme()
    assert theme.px_mark() == 48
    assert theme.px_mark() + 8 <= theme.height


def test_the_plan_panel_keeps_its_own_mark_size() -> None:
    """The panel is denser: its heading line, not the pill's height, sets the limit."""
    from drishti.pill.theme import PillTheme

    theme = PillTheme()
    assert theme.px_mark_plan() == 26
    assert theme.px_mark_plan() < theme.px_mark()


def test_a_row_mark_is_the_size_the_row_allows() -> None:
    from drishti.pill.theme import PillTheme

    theme = PillTheme()
    assert theme.px_row_mark() == 18
    assert theme.px_row_mark() < 24, "a row is 24 px tall, so its mark has to fit inside one"


def test_a_stopped_row_carries_its_reason_on_its_own_line() -> None:
    f = feed()
    f.failed("nothing reached the client")
    img = draw.render_scaled(f.model, 2.0)
    # The reason is drawn under the failed row, so the panel is taller than the
    # same list without one.
    plain = feed()
    plain.model.steps[1].reason = ""
    assert img.height > draw.render_scaled(plain.model, 2.0).height
