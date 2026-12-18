"""Does the surface fit: no overlap, no overflow, nothing missing, at every scale.

He asked for the fitting to be done correctly - no overlaps, no overflow, no missing -
and for measurements rather than a look. So this measures: every box against the box
below it, every string against the width it is given, every element against the frame,
and the frame against the work area at the four corners and both edges, at 100, 125 and
150 percent.

The audit returns a list of problems, so a test can assert the list is empty and a script
can print the numbers. It measures through the same fonts and the same `wrap_text` the
painter uses, so a string that the audit says fits is a string the painter drew.
"""

from __future__ import annotations

import time
from typing import Any

from PIL import Image, ImageDraw

from drishti.pill import draw
from drishti.pill.draw import (
    caption_lines,
    fit_text,
    more_line,
    panel_geometry,
    text_width,
    title_lines,
)
from drishti.pill.model import PillModel, step_time
from drishti.pill.theme import PillTheme

_SCALE = ImageDraw.Draw(Image.new("RGBA", (8, 8)))


def ink_counter(alpha: Any) -> Any:
    """Count the pixels above a faint threshold in a box, so a gap can be checked."""

    def count(x0: int, y0: int, x1: int, y1: int) -> int:
        if x1 <= x0 or y1 <= y0:
            return 0
        region = alpha.crop((max(0, x0), max(0, y0), x1, y1))
        return sum(1 for value in region.get_flattened_data() if value > 8)

    return count


def _box(geo: dict[str, Any], key: str) -> tuple[float, float, float, float] | None:
    value = geo.get(key)
    if isinstance(value, tuple) and len(value) == 4:
        return (float(value[0]), float(value[1]), float(value[2]), float(value[3]))
    return None


def _overlaps(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def audit(model: PillModel, theme: PillTheme, now: float | None = None) -> list[str]:
    """Everything wrong with this frame's fitting, in words. Empty is the good answer."""
    now = time.monotonic() if now is None else now
    problems: list[str] = []
    geo = panel_geometry(model, theme, now)
    scale = theme.scale
    width = float(geo["width"])
    height = float(geo["height"])
    pad = theme.padding_x
    tag = f"{model.phase}@{int(round(scale * 100))}%"

    # --- the frame itself ---------------------------------------------------
    if height > theme.max_height + 0.5:
        problems.append(f"{tag}: the frame is {height:.0f} tall, past its {theme.max_height} ceiling")
    if width > theme.width + 0.5:
        problems.append(f"{tag}: the frame is {width:.0f} wide, past the {theme.width} it may use")

    eye = _box(geo, "eye")
    assert eye is not None
    if eye[2] - eye[0] != theme.eye_w or eye[3] - eye[1] != theme.eye_h:
        problems.append(f"{tag}: the eye is {eye[2] - eye[0]:.0f}x{eye[3] - eye[1]:.0f}, not its own size")
    if abs((eye[0] + eye[2]) / 2 - width / 2) > 0.5:
        problems.append(f"{tag}: the eye is not centred")
    if eye[0] < 0 or eye[2] > width or eye[3] > height:
        problems.append(f"{tag}: the eye is outside the frame")

    # --- nothing is drawn over the eye --------------------------------------
    for key in ("caption", "card", "decision", "decision_no"):
        box = _box(geo, key)
        if box is not None and box[1] < eye[3]:
            problems.append(f"{tag}: {key} starts at y={box[1]:.0f}, over the eye that ends at {eye[3]:.0f}")

    # --- the caption --------------------------------------------------------
    caption = _box(geo, "caption")
    lines = caption_lines(model, theme, now)
    if caption is not None:
        if not lines:
            problems.append(f"{tag}: the caption box exists with no words in it")
        box_w = (caption[2] - caption[0]) * scale
        box_h = (caption[3] - caption[1]) * scale
        size = theme.size("caption")
        if len(lines) > theme.caption_max_lines:
            problems.append(f"{tag}: {len(lines)} caption lines, past the {theme.caption_max_lines} ceiling")
        for line in lines:
            measured = text_width(line, size)
            if measured > box_w + 0.5:
                problems.append(f"{tag}: caption line {measured:.1f}px wide in a {box_w:.1f}px box: {line!r}")
        widest = max((text_width(line, size) for line in lines), default=0.0)
        half = min(box_w / 2, widest / 2 + theme.caption_pad * scale)
        if widest > 2 * half + 0.5:
            problems.append(f"{tag}: the scrim is {2 * half:.1f} wide and the widest line is {widest:.1f}")
        want = len(lines) * theme.caption_line_h + theme.caption_pad * 2
        if abs(box_h - want * scale) > 0.5:
            problems.append(f"{tag}: the caption box is {box_h:.1f} tall, its lines need {want * scale:.1f}")
        if caption[0] < 0 or caption[2] > width:
            problems.append(f"{tag}: the caption box leaves the frame")
    elif lines:
        problems.append(f"{tag}: there are caption words but no box to hold them")

    # --- the question -------------------------------------------------------
    if model.question:
        for key in ("decision", "decision_no"):
            box = _box(geo, key)
            if box is None:
                problems.append(f"{tag}: a question with no {key} box")
                continue
            if box[0] < 0 or box[2] > width * scale or box[3] > height * scale:
                problems.append(f"{tag}: {key} leaves the frame")
        yes, no = _box(geo, "decision"), _box(geo, "decision_no")
        if yes is not None and no is not None:
            if _overlaps(yes, no):
                problems.append(f"{tag}: Yes and No overlap")
            if yes[0] < no[2]:
                problems.append(f"{tag}: Yes is not to the right of No")
        if no is not None:
            left_text = f"{model.answer_seconds(now)} s left  \u00b7  Esc twice stops"
            room = no[0] / scale - pad
            if text_width(left_text, theme.size("note")) > room * scale + 0.5:
                problems.append(
                    f"{tag}: the countdown {text_width(left_text, theme.size('note')):.1f}px wide has {room * scale:.1f}px"
                )
    elif geo.get("decision_y") is not None:
        problems.append(f"{tag}: an answer row on a frame that asks nothing")

    # --- the card -----------------------------------------------------------
    card = _box(geo, "card")
    if model.shows_task(now) and not model.question:
        if card is None:
            problems.append(f"{tag}: a task with no card")
        else:
            if card[0] < 0 or card[2] > width or card[3] > height:
                problems.append(f"{tag}: the card leaves the frame")
            rows = geo["step_rows"]
            assert isinstance(rows, list)
            if not rows:
                problems.append(f"{tag}: a card with no step rows")
            if len(rows) > theme.max_steps:
                problems.append(f"{tag}: {len(rows)} rows drawn, past the {theme.max_steps} ceiling")
            head_h = float(geo["head_h"])  # type: ignore[arg-type]
            title = title_lines(model, theme)
            if len(title) > theme.title_lines_max:
                problems.append(f"{tag}: {len(title)} title lines, past the {theme.title_lines_max} ceiling")
            if not title:
                problems.append(f"{tag}: a card with no name")
            for line in title:
                if text_width(line, theme.size("title"), bold=True) > draw.title_width(model, theme) * scale + 0.5:
                    problems.append(f"{tag}: title line too wide: {line!r}")
            first_row_top = card[1] + theme.now_card_pad + head_h
            if rows and rows[0]["y"] < first_row_top - 0.5:
                problems.append(f"{tag}: the first row starts under the title")
            for index, row in enumerate(rows):
                if row["y"] + row["h"] > card[3] + 0.5:
                    problems.append(f"{tag}: row {index} runs past the card")
                if index and row["y"] < rows[index - 1]["y"] + rows[index - 1]["h"] - 0.5:
                    problems.append(f"{tag}: row {index} overlaps row {index - 1}")
            # every row's words fit the column they are given
            marker_x = card[0] + pad + theme.row_mark_w / 2
            text_x = marker_x + theme.row_mark_w / 2 + 8
            time_right = card[2] - pad
            for index, step in enumerate(model.steps[: len(rows)]):
                when = step_time(step, now)
                reserve = max(52, text_width(when, theme.size("time")) / scale + 10) if when else 52
                room = (time_right - text_x - reserve) * scale
                if room <= 0:
                    problems.append(f"{tag}: row {index} has no room for its words")
                    continue
                shown = fit_text(_SCALE, step.text, draw.font(theme.size("step")), room)
                if step.text and not shown:
                    problems.append(f"{tag}: row {index} drew nothing for {step.text!r}")
                if _SCALE.textlength(shown, font=draw.font(theme.size("step"))) > room + 0.5:
                    problems.append(f"{tag}: row {index} words overflow: {shown!r}")
                if when and text_x + room / scale + 4 > time_right:
                    problems.append(f"{tag}: row {index}'s time column overlaps its words")
            # the fold row
            line = more_line(model, rows)
            more_y = geo["more_y"]
            if more_y is not None and line is not None:
                if more_y + theme.step_h / 2 > card[3]:
                    problems.append(f"{tag}: the fold row {line!r} runs past the card")
                if text_width(line, theme.size("note")) > (time_right - text_x) * scale + 0.5:
                    problems.append(f"{tag}: the fold row {line!r} is wider than the card")
                if len(model.steps) <= len(rows):
                    problems.append(f"{tag}: a fold row with nothing folded")
            if len(model.steps) > len(rows) and more_y is None:
                problems.append(f"{tag}: {len(model.steps) - len(rows)} steps are hidden with no fold row")
            # the queue line
            queue_y = geo["queue_y"]
            if model.queue and queue_y is None:
                problems.append(f"{tag}: a queue with no line")
            if queue_y is not None and model.queue:
                if queue_y + theme.queue_h / 2 > card[3]:
                    problems.append(f"{tag}: the queue line runs past the card")
            # the footer: the mode word and the hint do not collide
            footer_y = geo["footer_y"]
            if footer_y is None:
                problems.append(f"{tag}: a card with no footer")
            else:
                mode_text = model.mode_name()
                mode_w = text_width(mode_text, theme.size("note"))
                hint_w = text_width("Esc twice stops", theme.size("note"))
                if mode_w + hint_w + 2 * pad * scale + 8 > width * scale:
                    problems.append(f"{tag}: the mode word and the hint collide")
                # The mode's target is in pixels - a press arrives in pixels - while the
                # card is in theme units. Compare in pixels, or the audit lies at 125%.
                box = _box(geo, "mode_box")
                card_px = (card[0] * scale, card[1] * scale, card[2] * scale, card[3] * scale)
                if box is None:
                    problems.append(f"{tag}: the mode word has no target")
                else:
                    if box[0] < 0 or box[2] > width * scale:
                        problems.append(f"{tag}: the mode word's target leaves the frame")
                    if abs((box[2] - box[0]) - mode_w) > 1.5:
                        problems.append(
                            f"{tag}: the mode target is {box[2] - box[0]:.1f}px wide, the word is {mode_w:.1f}px"
                        )
                    if box[1] < card_px[1] or box[3] > card_px[3]:
                        problems.append(f"{tag}: the mode target is outside the card")
    elif card is not None:
        problems.append(f"{tag}: a card on a frame with nothing to show")

    # --- ink where there must be none ---------------------------------------
    # Boxes that touch in the geometry can still bleed in the paint: a glyph taller
    # than its row, a title line under its head, a row drawn past the card. So the
    # gaps the layout leaves are checked for pixels, not for numbers.
    image = draw.render(model, theme, at=now)
    alpha = image.getchannel("A")
    ink = ink_counter(alpha)

    def band(x0: float, y0: float, x1: float, y1: float) -> int:
        # One pixel in from every edge: the box edges are shared with the thing that
        # ends there, and a card's last row of pixels is inside the card, not in the
        # gap below it. An overflow is many pixels; this keeps the audit honest about
        # the difference between a shared edge and a line that left its box.
        return ink(round(x0 * scale) + 1, round(y0 * scale) + 1, round(x1 * scale) - 1, round(y1 * scale) - 1)

    gaps: list[tuple[str, float, float, float, float]] = []
    next_top = height
    for key in ("caption", "card"):
        box = _box(geo, key)
        if box is not None:
            next_top = min(next_top, box[1])
    if next_top > eye[3] + 0.5:
        gaps.append(("between the eye and what follows", 0.0, eye[3], width, next_top))
    caption_box = _box(geo, "caption")
    card_box = _box(geo, "card")
    if caption_box is not None and card_box is not None and card_box[1] > caption_box[3]:
        gaps.append(("between the caption and the card", 0.0, caption_box[3], width, card_box[1]))
    if card_box is not None and card_box[3] < height:
        gaps.append(("below the card", 0.0, card_box[3], width, height))
    for name, x0, y0, x1, y1 in gaps:
        found = band(x0, y0, x1, y1)
        if found:
            problems.append(f"{tag}: {found} pixels drawn in the gap {name}")
    if card_box is not None:
        for side, (x0, x1) in (("left", (0.0, pad)), ("right", (width - pad, width))):
            found = band(x0, card_box[1], x1, card_box[3])
            if found:
                problems.append(f"{tag}: {found} pixels drawn in the {side} margin of the card")

    # --- the resting frame --------------------------------------------------
    if not model.question and not model.shows_task(now) and not lines:
        if width != theme.eye_w + theme.rest_margin * 2:
            problems.append(f"{tag}: a resting frame {width:.0f} wide is not the eye's own box")
        if height != theme.eye_h + theme.rest_margin * 2:
            problems.append(f"{tag}: a resting frame {height:.0f} tall is not the eye's own box")
    return problems


def audit_placement(
    model: PillModel, theme: PillTheme, work: tuple[int, int, int, int], now: float | None = None
) -> list[str]:
    """Does the opened frame stay wholly on the work area wherever the eye was put?

    The corners and the middle of each edge, because those are the places a person
    drags a thing to and the places a frame that grows around it can leave the screen.
    """
    from drishti.pill import win

    now = time.monotonic() if now is None else now
    problems: list[str] = []
    left, top, right, bottom = work
    geo = panel_geometry(model, theme, now)
    # In pixels: the geometry is in theme units, and the window is placed from the frame
    # it is about to paint, which is those units times the scale.
    width = int(round(float(geo["width"]) * theme.scale))
    height = int(round(float(geo["height"]) * theme.scale))
    eye = _box(geo, "eye")
    assert eye is not None
    eye_w, eye_h = theme.px_eye()
    places = [
        ("top left", (left, top)),
        ("top middle", ((left + right) // 2, top)),
        ("top right", (right - eye_w, top)),
        ("middle left", (left, (top + bottom) // 2)),
        ("middle right", (right - eye_w, (top + bottom) // 2)),
        ("bottom left", (left, bottom - eye_h)),
        ("bottom middle", ((left + right) // 2, bottom - eye_h)),
        ("bottom right", (right - eye_w, bottom - eye_h)),
    ]
    for name, (ax, ay) in places:
        window = win.PillWindow(theme, dlls=_work_area_loader(work))
        window.set_anchor(ax, ay)
        x, y = window.position(right - left, bottom - top, height=height, width=width)
        tag = f"{model.phase}@{int(round(theme.scale * 100))}% at the {name}"
        if x < left or x + width > right:
            problems.append(f"{tag}: the frame runs off horizontally ({x}..{x + width} of {left}..{right})")
        if y < top or y + height > bottom:
            problems.append(f"{tag}: the frame runs off vertically ({y}..{y + height} of {top}..{bottom})")
        # And the eye, which is the handle, is on the screen whatever happened.
        eye_x = x + int(round(eye[0] * theme.scale))
        eye_y = y + int(round(eye[1] * theme.scale))
        if eye_x < left or eye_x + eye_w > right or eye_y < top or eye_y + eye_h > bottom:
            problems.append(f"{tag}: the eye itself left the work area")
    return problems


def _work_area_loader(work: tuple[int, int, int, int]) -> Any:
    """A user32 whose work area is this one, without importing the tests' fakes."""
    import ctypes
    from ctypes import wintypes

    from drishti.pill.win import WindowUnavailable

    left, top, right, bottom = work

    class User32:
        def SystemParametersInfoW(self, action: int, param: int, ptr: Any, winini: int) -> int:
            rect = ctypes.cast(ptr, ctypes.POINTER(wintypes.RECT)).contents
            rect.left, rect.top, rect.right, rect.bottom = left, top, right, bottom
            return 1

    user32 = User32()

    def load(name: str) -> Any:
        if name == "user32":
            return user32
        raise WindowUnavailable(name)

    return load
