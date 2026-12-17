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


def marker_box(model: object, scale: float, index: int) -> tuple[int, int, int, int]:
    """Where the mark of row `index` sits, read from the panel's own geometry.

    The panel's rows moved when the panel became a card, so this asks the layout
    where a row is rather than carrying a copy of last week's numbers.
    """
    from drishti.pill.theme import PillTheme

    theme = PillTheme()
    geo = draw.panel_geometry(model, theme)  # type: ignore[arg-type]
    rows = geo["step_rows"]
    assert isinstance(rows, list) and index < len(rows), f"no row {index} in {rows}"
    # The marker column: the card's own left padding, then the mark.
    cx = theme.padding_x + theme.padding_x + theme.row_mark_size / 2
    cy = float(rows[index]["y"]) + theme.step_h / 2
    half = theme.row_mark_size / 2
    return (
        int((cx - half) * scale),
        int((cy - half) * scale),
        int((cx + half) * scale),
        int((cy + half) * scale),
    )


def mark_column_has_ink(img: Image.Image, scale: float, model: object) -> list[bool]:
    """For each of the four rows: is there anything drawn where the mark goes?"""
    out = []
    for index in range(4):
        region = img.convert("RGB").crop(marker_box(model, scale, index))
        bg = region.getpixel((0, 0))
        out.append(any(px != bg for px in region.getdata()))
    return out


def test_every_state_draws_a_mark_at_both_scales() -> None:
    f = feed()
    for scale in (1.0, 2.0):
        img = draw.render(f.model) if scale == 1.0 else draw.render_scaled(f.model, 2.0)
        assert all(mark_column_has_ink(img, scale, f.model)), (scale, mark_column_has_ink(img, scale, f.model))


def test_the_marks_do_not_use_a_font_glyph() -> None:
    source = (draw.__file__).replace(".pyc", ".py")
    text = open(source, encoding="utf-8").read()
    for glyph in ("\\u2713", "\\u203a", "\\u2715"):
        assert glyph not in text, glyph


def test_a_finished_task_ticks_every_step_including_the_closing_done() -> None:
    f = feed()
    f.finished(ok=True)
    assert [s.state for s in f.model.steps] == ["done", "failed", "done", "done"]


def test_the_row_marks_are_the_eye_and_need_no_image_asset() -> None:
    """Every row draws the mark the pill header draws, so there is one vocabulary."""
    from pathlib import Path

    from drishti.pill import mark

    assert set(mark.STEP_MARKS) == {"done", "running", "failed", "pending"}
    assert set(mark.STEP_MARKS.values()) <= set(mark.PHASES)
    assert mark.step_mark("pending") == "idle"  # a step waiting on the user is HOLD
    assert mark.step_mark("nothing") is None
    root = Path(__file__).resolve().parents[1]
    assert not (root / "src" / "drishti" / "pill" / "marks").exists(), "the orb PNGs are gone"
    assert not (root / "src" / "drishti" / "pill" / "icons.py").exists(), "no second vocabulary"
    spec = (root / "packaging" / "drishti.spec").read_text(encoding="utf-8")
    assert "pill/marks" not in spec, "the marks are drawn now, so nothing has to ship them"
    pyproject = (root / "pyproject.toml").read_text(encoding="utf-8")
    assert "marks/*.png" not in pyproject


def _marker_region(img: Image.Image, scale: float, index: int, model: object = None) -> Image.Image:
    return img.convert("RGB").crop(marker_box(model if model is not None else feed().model, scale, index))


def test_a_pending_row_draws_the_hold_mark_and_not_a_ring() -> None:
    """The ring it used to draw had a hole in the middle and was a mark of its own.

    The HOLD mark is the eye, so the middle of the mark is drawn: the pupil.
    """
    f = feed()
    img = draw.render_scaled(f.model, 2.0)
    region = _marker_region(img, 2.0, 3, f.model)  # the fourth row, which has not run
    bg = region.getpixel((0, 0))
    ink = [(x, y) for x in range(region.width) for y in range(region.height) if region.getpixel((x, y)) != bg]
    assert ink, "the pending row still draws a mark"
    xs = [p[0] for p in ink]
    ys = [p[1] for p in ink]
    centre = region.getpixel(((min(xs) + max(xs)) // 2, (min(ys) + max(ys)) // 2))
    assert centre != bg, "the middle of the mark is filled: an eye, not a ring"


def test_the_pending_mark_is_dim_on_a_light_desktop_too() -> None:
    """Dim has to mean dimmer on every desktop, not only over a dark one.

    This is the pattern that made every alpha fill in the pill read lighter instead
    of dimmer: a colour carrying an alpha drew over the pill's ink and replaced it,
    so a white desktop came through the mark. The content is composited now, so the
    pending row is the quietest mark whatever is behind the pill.
    """
    from PIL import Image

    f = feed()
    raw = draw.render_scaled(f.model, 2.0)
    for name, ground in (("white", (255, 255, 255, 255)), ("black", (0, 0, 0, 255)), ("grey", (128, 128, 128, 255))):
        seen = Image.alpha_composite(Image.new("RGBA", raw.size, ground), raw).convert("RGB")
        pending = _marker_region(seen, 2.0, 3, f.model)
        done = _marker_region(seen, 2.0, 0, f.model)
        # Against the finished row, which is the same HOLD eye at full cream: the
        # running row is marigold, and a saturated hue's channel sum says nothing
        # about how bright it reads next to cream.
        assert max(sum(p) for p in pending.getdata()) < max(sum(p) for p in done.getdata()), name


def test_a_running_row_takes_the_live_marigold_and_a_done_row_does_not() -> None:
    """Done and running are the same eye at rest, so running carries the live colour.

    The acting eye and the thinking eye differ only in what the pupil does over
    time, so a still frame of the two is the same drawing. Running takes the
    marigold the listening mark already wears, which is the brand's live colour and
    is already in the palette, and keeps its leaf pupil.
    """
    from PIL import ImageDraw

    from drishti.pill import palette
    from drishti.pill.theme import PillTheme

    theme = PillTheme().scaled(2.0)
    marigold = palette.rgb(palette.MARIGOLD)[:3]
    leaf = palette.rgb(palette.LEAF)[:3]

    def marker(state: str) -> set[tuple[int, int, int]]:
        img = Image.new("RGBA", (80, 80), (0, 0, 0, 0))
        draw._draw_row_marker(ImageDraw.Draw(img), state, 40, 40, 2.0, theme)
        return {p[:3] for p in img.getdata() if p[3]}

    assert marigold in marker("running"), "a running step wears the live lens"
    assert leaf in marker("running"), "and keeps its leaf pupil"
    assert marigold not in marker("done"), "a finished step is cream"


def test_a_stopped_row_carries_its_reason_on_its_own_line() -> None:
    f = feed()
    f.failed("nothing reached the client")
    img = draw.render_scaled(f.model, 2.0)
    # The reason is drawn under the failed row, so the panel is taller than the
    # same list without one.
    plain = feed()
    plain.model.steps[1].reason = ""
    assert img.height > draw.render_scaled(plain.model, 2.0).height
