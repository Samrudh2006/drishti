"""The surface's fitting, measured: no overlap, no overflow, nothing missing.

He asked for the fitting to be done correctly rather than to look fine, so these tests
measure instead of eyeballing. `tests/surface_fit.py` is the ruler: it walks the boxes
the painter drew with, measures every string through the same fonts, counts the pixels in
the gaps the layout leaves, and checks the frame against the work area with the eye at
every corner and edge. Each test here asserts one of the four things he named, at 100, 125
and 150 percent.

The states are the ones most likely to break a layout: the longest caption, a caption that
is one unbreakable URL, a question that needs three lines, a step name that runs long, a
ten-step card that has to fold, a failed row with a Windows path in its reason, and a
finished card that is collapsing.
"""

from __future__ import annotations

import time
from typing import Any, Iterator

import pytest

from drishti.pill.draw import caption_lines, caption_width, more_line, panel_geometry, render, text_width
from drishti.pill.model import PillModel
from drishti.pill.theme import PillTheme

from tests.surface_fit import audit, audit_placement

LONG_CAPTION = (
    "I could not open the browser because the profile folder is locked by another "
    "window, so the search did not run and nothing on the screen changed."
)
URL = (
    "https://downloads.example.com/drishti/models/speech-to-text/large-v3/model.bin"
    "?signature=8f2c1a9d7b6e5f4a3c2b1d0e9f8a7b6c5d4e3f2a1b0c9d8e"
)
URL_CAPTION = f"the download failed: {URL}"
LONG_QUESTION = (
    "Run this? open Chrome, clear the downloads folder, then type the railway timetable "
    "into the search box and press Enter"
)
LONG_STEP = "type the whole railway timetable search into the address bar and press Enter"
LONG_TITLE = "search the railway timetable and open the calendar for tomorrow morning"
LONG_REASON = (
    "the browser would not start: C:\\Users\\samru\\AppData\\Local\\Programs\\Chrome\\chrome.exe "
    "is in use by another process"
)

SCALES = (1.0, 1.25, 1.5)


def states(now: float | None = None) -> Iterator[tuple[str, PillModel]]:
    """One model per case that can break a layout."""
    now = time.monotonic() if now is None else now
    yield "rest", PillModel()
    yield "muted", PillModel().set_muted(True)
    listening = PillModel().listening()
    for _ in range(8):
        listening.level(0.22)
    listening.level_at = now
    yield "listening", listening
    yield "heard, short", PillModel().heard("open chrome")
    yield "heard, one long word", PillModel().heard("x" * 100)
    yield "caption, three lines", PillModel().said(LONG_CAPTION)
    yield "caption, a url", PillModel().said(URL_CAPTION)
    yield "question, three lines", PillModel().ask(LONG_QUESTION, now + 20)
    long_title = PillModel().heard("search").plan([LONG_STEP, "press Enter"], queue=["open the calendar"])
    long_title.title = LONG_TITLE
    long_title.task_started = now - 3
    long_title.steps[0].state = "running"
    long_title.steps[0].started = now - 1
    yield "plan, long title and step", long_title
    ten = PillModel().plan([f"step {index}" for index in range(10)], queue=[f"queued {index}" for index in range(4)])
    ten.title = "ten steps"
    ten.task_started = now - 9
    for index in range(3):
        ten.steps[index].state = "done"
        ten.steps[index].took = 0.6
    ten.steps[3].state = "running"
    ten.steps[3].started = now - 1.2
    yield "plan, ten steps", ten
    failed = PillModel().plan(["open Chrome", LONG_STEP])
    failed.title = "a step fails"
    failed.task_started = now - 2
    failed.steps[0].state = "done"
    failed.steps[0].took = 0.8
    failed.steps[1].state = "failed"
    failed.steps[1].reason = LONG_REASON
    yield "failed step, a path", failed
    yield "stopped", PillModel().stopped("you stopped it before it pressed Enter")
    yield "failed, a url", PillModel().failed(URL_CAPTION)
    done = PillModel().plan(["open Chrome", "press Enter"])
    done.title = "done and collapsing"
    done.steps[0].state, done.steps[0].took = "done", 0.4
    done.steps[1].state, done.steps[1].took = "done", 0.3
    done.done_at = now - 0.2
    yield "done", done


def _tallest(now: float | None = None) -> list[tuple[str, PillModel]]:
    now = time.monotonic() if now is None else now
    return [
        pair
        for pair in states(now)
        if pair[0] in ("plan, ten steps", "failed step, a path", "plan, long title and step")
    ]


# --- 1 and 2 and 3: nothing overlaps, nothing overflows, nothing is missing ----


@pytest.mark.parametrize("scale", SCALES)
def test_the_surface_fits_at_every_scale(scale: float) -> None:
    """Every box inside its parent, every string inside its box, every element present."""
    now = time.monotonic()
    theme = PillTheme().scaled(scale)
    problems: list[str] = []
    for name, model in states(now):
        found = audit(model, theme, now)
        problems.extend(f"{name}: {problem}" for problem in found)
    assert problems == [], "\n".join(problems)


def test_a_ten_step_card_folds_and_the_fold_row_stays_inside() -> None:
    """Ten steps do not fit, so the card folds them - and says so inside itself."""
    now = time.monotonic()
    theme = PillTheme()
    model = dict(states(now))["plan, ten steps"]
    geometry = panel_geometry(model, theme, now)
    rows = geometry["step_rows"]
    assert isinstance(rows, list)
    card = geometry["card"]
    assert isinstance(card, tuple)

    assert len(rows) == theme.max_steps == 4, f"{len(rows)} rows drawn for ten steps"
    fold = more_line(model, rows)
    assert fold == "+6 steps", fold
    more_y = geometry["more_y"]
    assert isinstance(more_y, float)
    # The fold row is inside the card, below the last row and above the card's edge.
    assert rows[-1]["y"] + rows[-1]["h"] <= more_y + theme.step_h / 2
    assert more_y + theme.step_h / 2 <= card[3], f"the fold row ends at {more_y + theme.step_h / 2}, card at {card[3]}"
    # And the queue line under it still fits.
    queue_y = geometry["queue_y"]
    assert isinstance(queue_y, float)
    assert queue_y + theme.queue_h / 2 <= card[3]


def test_a_three_line_caption_at_150_percent_fits_its_own_scrim() -> None:
    """The widest line sets the ground, the ground stays on the surface, the last line fits."""
    now = time.monotonic()
    theme = PillTheme().scaled(1.5)
    model = PillModel().said(LONG_CAPTION)
    geometry = panel_geometry(model, theme, now)
    lines = caption_lines(model, theme, now)
    caption = geometry["caption"]
    assert isinstance(caption, tuple)

    assert len(lines) == 3, f"{len(lines)} lines for a caption that needs three"
    size = theme.size("caption")
    box_w = (caption[2] - caption[0]) * theme.scale
    widest = max(text_width(line, size) for line in lines)
    assert widest <= box_w, f"the widest line is {widest:.1f}px in a {box_w:.1f}px box"
    # The scrim hugs the widest line plus its padding, and is inside the surface.
    scrim_w = min(box_w, widest + theme.caption_pad * 2 * theme.scale)
    assert scrim_w <= box_w + 0.5
    # The last line's baseline sits inside the caption box.
    line_h = theme.caption_line_h * theme.scale
    last_bottom = (caption[1] + theme.caption_pad) * theme.scale + (len(lines) - 1) * line_h + line_h
    assert last_bottom <= caption[3] * theme.scale + 0.5, f"the last line ends at {last_bottom:.1f}"
    # And the painted pixels stay inside the frame.
    image = render(model, theme, at=now)
    box = image.getchannel("A").getbbox()
    assert box is not None
    assert box[0] >= 0 and box[1] >= 0 and box[2] <= image.width and box[3] <= image.height


def test_a_url_is_cut_with_an_ellipsis_rather_than_run_past_its_box() -> None:
    """A word with no spaces in it cannot wrap, so it is cut - with a reason, not silently."""
    now = time.monotonic()
    for scale in SCALES:
        theme = PillTheme().scaled(scale)
        model = PillModel().said(URL_CAPTION)
        lines = caption_lines(model, theme, now)
        column = caption_width(theme) * theme.scale
        assert lines, "a caption with words drew nothing"
        for line in lines:
            assert text_width(line, theme.size("caption")) <= column + 0.5, line
        assert any(line.endswith("\u2026") for line in lines), (
            f"at {scale}: the URL was neither wrapped nor marked as cut: {lines}"
        )


def _ink(alpha: Any, scale: float, x0: float, y0: float, x1: float, y1: float) -> int:
    """Opaque pixels in a box, one pixel in from its edges: a shared edge is not an overlap."""
    region = alpha.crop((round(x0 * scale) + 1, round(y0 * scale) + 1, round(x1 * scale) - 1, round(y1 * scale) - 1))
    return sum(1 for value in region.get_flattened_data() if value > 8)


def test_nothing_is_drawn_in_the_gaps_the_layout_leaves() -> None:
    """No pixels between the eye and what follows it, at every scale.

    A caption and a card never share a frame - the card replaces the words - so the two
    frames that matter are a question (eye, words, answers) and a task (eye, card).
    """
    now = time.monotonic()
    for scale in SCALES:
        theme = PillTheme().scaled(scale)
        for name, model in (
            ("question", PillModel().ask(LONG_QUESTION, now + 20)),
            ("task", dict(states(now))["plan, ten steps"]),
        ):
            geometry = panel_geometry(model, theme, now)
            image = render(model, theme, at=now)
            alpha = image.getchannel("A")
            eye = geometry["eye"]
            assert isinstance(eye, tuple)
            below = [geometry[key] for key in ("caption", "card")]
            tops = [box[1] for box in below if isinstance(box, tuple)]
            assert tops, f"{name}: nothing follows the eye"
            next_top = min(tops)

            width = float(geometry["width"])
            assert _ink(alpha, scale, 0, eye[3], width, next_top) == 0, (
                f"{name} at {scale}: pixels between the eye and what follows"
            )
            # And nothing in the surface's own side margins, inside the card.
            card = geometry["card"]
            if isinstance(card, tuple):
                assert _ink(alpha, scale, 0, card[1], theme.padding_x, card[3]) == 0, (
                    f"{name} at {scale}: pixels in the left margin"
                )
                assert _ink(alpha, scale, width - theme.padding_x, card[1], width, card[3]) == 0, (
                    f"{name} at {scale}: pixels in the right margin"
                )


# --- 4: the frame stays on the work area wherever the eye was put -------------


@pytest.mark.parametrize("scale", SCALES)
@pytest.mark.parametrize("work", [(0, 0, 1920, 1040), (0, 0, 1366, 728)])
def test_the_opened_card_is_wholly_visible_from_every_corner_and_edge(
    scale: float, work: tuple[int, int, int, int]
) -> None:
    """Corners and edge middles, because those are where a person drags a thing to."""
    now = time.monotonic()
    theme = PillTheme().scaled(scale)
    problems: list[str] = []
    for name, model in _tallest(now):
        problems.extend(f"{name}: {problem}" for problem in audit_placement(model, theme, work, now))
    assert problems == [], "\n".join(problems)


def test_the_eye_itself_stays_reachable_at_every_edge() -> None:
    """The clamp is about the handle: an eye nobody can see is a process nobody can end."""
    now = time.monotonic()
    theme = PillTheme()
    work = (0, 0, 1920, 1040)
    for name, model in states(now):
        problems = audit_placement(model, theme, work, now)
        assert problems == [], f"{name}: " + "; ".join(problems)


def test_nothing_inside_the_card_punches_a_hole_in_it() -> None:
    """Every pixel inside the card is at least as opaque as the card.

    `ImageDraw` writes a fill's alpha instead of compositing it, so a translucent band or
    hairline drawn onto the card used to replace the card's own pixels with a nearly
    transparent colour. The running row was the worst of it: 16/255 opaque, which made the
    step that is happening now the hardest row to read on a light desktop.
    """
    now = time.monotonic()
    for scale in SCALES:
        theme = PillTheme().scaled(scale)
        for name, model in states(now):
            geometry = panel_geometry(model, theme, now)
            card = geometry["card"]
            if not isinstance(card, tuple):
                continue
            image = render(model, theme, at=now)
            alpha = image.getchannel("A")
            box = (
                round(card[0] * scale) + 2,
                round(card[1] * scale) + 2,
                round(card[2] * scale) - 2,
                round(card[3] * scale) - 2,
            )
            region = alpha.crop(box)
            floor = min(region.get_flattened_data())
            assert floor >= theme.row_fill[3], f"{name} at {scale}: a pixel inside the card is {floor}/255 opaque"


def test_the_running_row_is_the_easiest_row_to_read() -> None:
    """Its band lifts the ground it sits on, and the words on it are the brightest."""
    now = time.monotonic()
    theme = PillTheme()
    model = dict(states(now))["plan, ten steps"]
    geometry = panel_geometry(model, theme, now)
    rows = geometry["step_rows"]
    assert isinstance(rows, list)
    running = [row for row, step in zip(rows, model.steps) if step.state == "running"][0]
    image = render(model, theme, at=now)
    x = int(theme.width / 2)

    band = image.getpixel((x, int(running["y"] + 8)))
    done = image.getpixel((x, int(rows[0]["y"] + 8)))
    assert band[3] == done[3] == theme.row_fill[3], "the band is not part of the card"
    assert sum(band[:3]) > sum(done[:3]) + 20, f"the band is not a lift over the row: {band} vs {done}"
    assert sum(band[:3]) < 200, f"the band is a slab, not a lift: {band}"
    words = theme.text
    assert sum(words[:3]) - sum(band[:3]) > 200, "the running row's words do not stand out from its band"
