"""The pill's step marks are his drawings, at every scale, and a finished task shows as finished."""

from __future__ import annotations

from PIL import Image, ImageDraw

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
    cx = theme.padding_x + theme.padding_x + theme.row_mark_w / 2
    cy = float(rows[index]["y"]) + theme.step_h / 2
    half_w = theme.row_mark_w / 2
    half_h = theme.row_mark_h / 2
    return (
        int((cx - half_w) * scale),
        int((cy - half_h) * scale),
        int((cx + half_w) * scale),
        int((cy + half_h) * scale),
    )


def mark_column_has_ink(img: Image.Image, scale: float, model: object) -> list[bool]:
    """For each of the four rows: is there anything drawn where the mark goes?"""
    out = []
    for index in range(4):
        region = img.convert("RGB").crop(marker_box(model, scale, index))
        bg = region.getpixel((0, 0))
        out.append(any(px != bg for px in region.getdata()))
    return out


def test_the_eye_is_drawn_at_its_own_size_inside_a_row() -> None:
    """The number that was wrong: his eye was 24 by 13 in a 26 px square box.

    The asset is a 506 px square with the drawing in a 460 px band, so a square box
    spent most of itself on margin and the eye came out a bead. The box is the
    eye's own 44 by 26 now and the drawing is fitted by its width, so this measures
    what a row actually draws: the marker alone, on its own layer, without the
    connector that runs down the same column.
    """
    from PIL import Image, ImageDraw

    from drishti.pill.theme import PillTheme

    theme = PillTheme()
    w, h = theme.px_row_mark(), theme.px_row_mark_h()
    for state in ("done", "failed", "running", "pending"):
        layer = Image.new("RGBA", (w * 3, h * 3), (0, 0, 0, 0))
        draw._draw_row_marker(ImageDraw.Draw(layer), state, w * 1.5, h * 1.5, 1.0, theme)
        alpha = layer.getchannel("A")
        pts = [(x, y) for y in range(layer.height) for x in range(layer.width) if alpha.getpixel((x, y)) > 8]
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        width, height = max(xs) + 1 - min(xs), max(ys) + 1 - min(ys)
        print(f"the {state} row draws his eye {width} x {height} px in a {w} x {h} box")
        assert width >= w - 2, f"the {state} row's eye is {width} wide, not {w}"
        assert height >= 20, f"the {state} row's eye is {height} tall, not an eye"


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
    assert mark.step_mark("pending") == "hold"  # a step waiting on the user is HOLD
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


def test_every_row_state_draws_his_own_mark_for_that_state() -> None:
    """The rows use his seven drawings, one per state, and nothing is recoloured.

    A finished row is the settled lid, a running row the arc above the lid, a
    waiting row the eye at rest dimmed, and a failed row the red-rust rim. The
    four are four different pictures, and the waiting one is quieter than the
    finished one rather than a different shape.
    """
    from PIL import ImageDraw

    from drishti.pill.theme import PillTheme

    theme = PillTheme().scaled(2.0)

    def marker(state: str) -> Image.Image:
        img = Image.new("RGBA", (80, 80), (0, 0, 0, 0))
        draw._draw_row_marker(ImageDraw.Draw(img), state, 40, 40, 2.0, theme)
        return img

    shots = {state: marker(state) for state in ("pending", "running", "done", "failed")}
    seen: dict[bytes, str] = {}
    for state, image in shots.items():
        assert any(pixel[3] for pixel in image.getdata()), f"the {state} row has no mark"
        digest = image.tobytes()
        assert digest not in seen, f"{state} draws the same mark as {seen[digest]}"
        seen[digest] = state

    def ink(image: Image.Image) -> int:
        return sum(pixel[3] for pixel in image.getdata())

    assert ink(shots["pending"]) < ink(shots["done"]), "a waiting row is dimmer than a finished one"
    reds = [p for p in shots["failed"].getdata() if p[3] > 200 and p[0] > p[1] + 40]
    assert len(reds) > 20, "the failed row keeps his red-rust rim"


def test_a_stopped_row_carries_its_reason_on_its_own_line() -> None:
    f = feed()
    f.failed("nothing reached the client")
    img = draw.render_scaled(f.model, 2.0)
    # The reason is drawn under the failed row, so the panel is taller than the
    # same list without one.
    plain = feed()
    plain.model.steps[1].reason = ""
    assert img.height > draw.render_scaled(plain.model, 2.0).height


INK_GROUND = (29, 27, 25)
WHITE_GROUND = (255, 255, 255)


def _row_mark_on(state: str, ground: tuple[int, int, int], scale: float = 1.0):
    """One row's mark, at the row's own size, composited on the ground it sits on."""
    from PIL import ImageDraw

    from drishti.pill.theme import PillTheme

    theme = PillTheme().scaled(scale)
    size = theme.px_row_mark()  # the mark's own box, so the share is of the mark
    mark = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw._draw_row_marker(ImageDraw.Draw(mark), state, size / 2, size / 2, scale, theme)
    base = Image.new("RGBA", (size, size), (*ground, 255))
    base.alpha_composite(mark)
    return base.convert("RGB")


# What the row marks actually measure, recorded rather than aimed at. His arc is a
# thin line at the row's size, so running and done differ in a small share of the
# row's pixels; that is his drawing, not a defect to tune away, and the floor is the
# measurement so a change that makes it worse fails here.
ROW_MARK_BASELINE = {"ink": 0.315, "white": 0.375}
PENDING_CONTRAST_BASELINE = {"ink": 41.5, "white": 80.5}


def test_a_running_row_differs_from_a_finished_one_at_the_row_size() -> None:
    """Measured and printed, not engineered: his art as sliced, at the row's size.

    The running mark is his arc above the lid and the finished one is his settled
    lid. At 26px, inside the mark's own box, they differ in about a third of its
    pixels on the panel's ink and a bit more on white. Nothing thickens or darkens
    his stroke to move that number; the size is the lever, and the numbers below
    are the record of what his drawing gives at that size.
    """
    for ground, name in ((INK_GROUND, "ink"), (WHITE_GROUND, "white")):
        running = _row_mark_on("running", ground).tobytes()
        done = _row_mark_on("done", ground).tobytes()
        pixels = len(running) // 3
        differing = sum(
            1
            for index in range(pixels)
            if max(abs(running[index * 3 + channel] - done[index * 3 + channel]) for channel in range(3)) > 8
        )
        share = differing / pixels
        print(f"running vs done at the row size on {name}: {share:.1%} of the row's pixels")
        assert share >= ROW_MARK_BASELINE[name], f"running and done differ in only {share:.1%} on {name}"


def test_a_waiting_row_is_dimmer_than_a_resting_one_and_still_visible() -> None:
    """The 150/255 dimming has to be quieter than a resting mark and not invisible."""

    def contrast(image) -> float:
        ground = image.getpixel((0, 0))
        ground_lum = 0.2126 * ground[0] + 0.7152 * ground[1] + 0.0722 * ground[2]
        return max(
            abs(0.2126 * pixel[0] + 0.7152 * pixel[1] + 0.0722 * pixel[2] - ground_lum)
            for pixel in image.getdata()
        )

    for ground, name in ((INK_GROUND, "ink"), (WHITE_GROUND, "white")):
        waiting = contrast(_row_mark_on("pending", ground))
        resting = contrast(_row_mark_on("hold", ground))
        print(f"waiting {waiting:.1f} against resting {resting:.1f} on {name}")
        assert waiting >= PENDING_CONTRAST_BASELINE[name], f"a waiting row faded on {name}: {waiting:.1f}"
        assert waiting <= resting * 0.5, f"a waiting row is not quieter than a resting one on {name}"

def test_all_seven_states_are_drawn_from_his_seven_files() -> None:
    """Seven states, seven drawings, at the sizes the pill actually draws.

    A missing state cannot pass this: the seven names are written out here, and a
    state whose file is gone, or whose drawing is blank, or which quietly borrows
    another state's drawing, fails on its own name rather than on a count.

    The sizes are the ones a person sees first - 44x26 is the step row's mark,
    36 and 48 are the pill header's at 100% and 125% - and then the two the design
    preview uses.
    """
    from drishti.pill import draw as pill_draw
    from drishti.pill.mark import PHASES

    seven = ("hold", "listen", "confirm", "say", "plan", "stopped", "error")
    assert PHASES == seven
    assert set(pill_draw.STATE_MARKS) == set(seven)

    drawn: dict[tuple[str, str], bytes] = {}
    for phase in seven:
        name = pill_draw.STATE_MARKS[phase]
        assert (pill_draw.ASSETS / name).is_file(), f"{phase} has no drawing: {name}"
        for label, box in (
            ("row", (0.0, 0.0, 44.0, 26.0)),
            ("header", (0.0, 0.0, 36.0, 36.0)),
            ("header125", (0.0, 0.0, 48.0, 48.0)),
            ("preview", (0.0, 0.0, 96.0, 96.0)),
            ("large", (0.0, 0.0, 280.0, 280.0)),
        ):
            layer = Image.new("RGBA", (int(box[2]) or 1, int(box[3]) or 1), (0, 0, 0, 0))
            pill_draw._draw_artwork(ImageDraw.Draw(layer), name, box, fit="ink" if label == "row" else "box")
            ink = [p for p in layer.convert("RGBA").getdata() if p[3] > 8]
            assert ink, f"{phase} drew nothing at {label}"
            drawn[(phase, label)] = layer.tobytes()

    for label in ("row", "header", "header125", "preview", "large"):
        seen: dict[bytes, str] = {}
        for phase in seven:
            picture = drawn[(phase, label)]
            assert picture not in seen, f"{phase} and {seen[picture]} are the same drawing at {label}"
            seen[picture] = phase
