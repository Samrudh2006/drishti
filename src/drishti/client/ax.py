"""The element table the client sends, so the model can name a control.

The model is shown a picture and asked to act on it. When the client also sends the
accessibility tree of the window in front, the model can write `press #4` instead of
estimating a pixel, and a name cannot miss by 26 px. This module turns the reader's
elements into the wire payload the brain validates, and it does the one conversion
that matters: elements are read in screen pixels and the model thinks in the frame
it was shown, so their centres are expressed in frame space before they are sent.

Nothing is invented. An element with no usable box is dropped, an element whose
centre is outside the frame is dropped (the brain would drop it anyway), and a
reader that fails sends nothing at all rather than an empty table that would tell
the model the screen has no controls.
"""

from __future__ import annotations

from typing import Any, Iterable

# What the wire accepts, and what the prompt can show without burying the screen.
MAX_WIRE_ELEMENTS = 200

# Roles a person acts on. Everything else - panes, groups, static text - is
# structure, and listing it pushes the button the model needs further down.
#
# The names here are the vocabulary's (`structure.elements.ROLE_ACTIONS`), not each
# reader's own: AT-SPI calls a link a `hyperlink` and a page tab a `tabitem`, so with
# only the Windows spellings listed, a Linux window's links and tabs sorted behind its
# static text - and the table is capped, so the back of the list is the part a model
# never sees. Both spellings are here so the same roles come first whichever reader
# made the table.
ACTIONABLE = frozenset(
    {
        "button",
        "splitbutton",
        "checkbox",
        "combobox",
        "edit",
        "hyperlink",
        "link",
        "listitem",
        "menuitem",
        "radio",
        "slider",
        "spinbutton",
        "tab",
        "tabitem",
        "textfield",
        "toggle",
        "treeitem",
    }
)


def _int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value == value and value not in (float("inf"), float("-inf")):
        return int(value)
    return None


def _box(element: Any) -> tuple[int, int, int, int] | None:
    """An element's box in screen pixels, from either shape the readers hand back.

    `structure.elements.Element` carries a `Rect`; a plain test double may carry
    x/y/w/h. Run 50033048081 dropped 35 of 35 elements with a scale of 1.0 because the
    builder only knew the second shape, and the fake in the test was built to match the
    builder rather than the reader - so the test proved the fake, and the product
    dropped every element on a real desktop.
    """
    rect = getattr(element, "rect", None)
    if rect is not None:
        box = [_int(getattr(rect, name, None)) for name in ("x", "y", "width", "height")]
    else:
        box = [_int(getattr(element, name, None)) for name in ("x", "y", "w", "h")]
    if any(value is None for value in box):
        return None
    x, y, w, h = box
    assert x is not None and y is not None and w is not None and h is not None
    return x, y, w, h


def numbered(
    elements: Iterable[Any],
    *,
    frame: Any = None,
    display: Any = None,
    limit: int = MAX_WIRE_ELEMENTS,
) -> list[Any]:
    """The elements the wire table numbers, in the order it numbers them.

    One place decides which controls make the list and in what order, because two
    places deciding is how `press #4` and `wait enabled #4` end up meaning two
    different controls: the model is shown this list, the client presses by its
    numbers, and a wait that rebuilt the list its own way would wait on something
    else. With no frame the centre check is skipped, which is what a caller with no
    screenshot (a wait) needs: the drops that remain are the ones that are facts
    about the element itself.
    """
    kept: list[Any] = []
    for element in elements:
        if _drop_reason(element, frame=frame, display=display) is not None:
            continue
        kept.append(element)
        if len(kept) >= max(1, limit):
            break
    return kept


def _drop_reason(element: Any, *, frame: Any = None, display: Any = None) -> str | None:
    """Why `numbered` does not send this element, or None when it does.

    One function decides, so the reason a count reports and the reason a drop
    happens can never disagree. The four are the only drops that exist: the wire
    limit is applied separately, after this.
    """
    from drishti.engine.framespace import FRAME, SCREEN, convert, scale_for

    role = str(getattr(element, "role", "") or "").strip().lower()
    if not role:
        return "no role"
    box = _box(element)
    if box is None:
        return "no box"
    x, y, w, h = box
    if w <= 0 or h <= 0:
        return "empty box"
    if frame is not None:
        scale_x, scale_y = scale_for(frame, display) or (1.0, 1.0)
        frame_w = int(getattr(frame, "width", 0) or 0)
        frame_h = int(getattr(frame, "height", 0) or 0)
        # The box in the frame the model is looking at, so the brain's own check
        # ("the centre is inside the frame") means what it says. The conversion is
        # `framespace.convert`'s, the same one the pointer path uses - the numbers
        # here are screen space and the check is in frame space.
        fx, fy = convert(x, y, space_from=SCREEN, space_to=FRAME, frame=frame, display=display)
        fw, fh = max(1, round(w / scale_x)), max(1, round(h / scale_y))
        cx, cy = fx + fw // 2, fy + fh // 2
        if not (0 <= cx < frame_w and 0 <= cy < frame_h):
            return "outside the frame"
    return None


def frame_and_element_report(elements: Iterable[Any], *, frame: Any, display: Any) -> str:
    """The numbers behind a "dropped N outside the frame": one element, both spaces.

    A coordinate mismatch is a ratio, and a ratio is obvious the moment the four
    numbers sit next to each other - the frame's size, the display's, the scale
    between them, and the box and centre of an element that did not fit. On 19
    December the lane reported 16 of 35 dropped for this reason and nothing said
    which of the three it was: a smaller capture, a different scale, or a different
    display.
    """
    from drishti.engine.framespace import FRAME, SCREEN, convert, scale_for

    scale_x, scale_y = scale_for(frame, display) or (1.0, 1.0)
    frame_w = int(getattr(frame, "width", 0) or 0)
    frame_h = int(getattr(frame, "height", 0) or 0)
    display_w = getattr(display, "width_pt", None)
    display_h = getattr(display, "height_pt", None)
    parts = [
        f"the frame is {frame_w}x{frame_h}",
        f"the display is {display_w}x{display_h}",
        f"the scale is {scale_x:.3f}x{scale_y:.3f}",
    ]
    if display is None:
        # Never silent: the condition is worth more than its consequence. A missing
        # display record is why the scale fell back to the frame's own meta, and it is
        # the fact the next reader needs before they read the drop count.
        parts.append("the display record is missing, so the scale is the frame's own meta['scale']")
    for element in elements:
        if _drop_reason(element, frame=frame, display=display) != "outside the frame":
            continue
        box = _box(element)
        if box is None:
            continue
        x, y, w, h = box
        fx, fy = convert(x, y, space_from=SCREEN, space_to=FRAME, frame=frame, display=display)
        fw, fh = max(1, round(w / scale_x)), max(1, round(h / scale_y))
        parts.append(
            f"one dropped {str(getattr(element, 'role', '?'))!r} has its screen box at "
            f"{x},{y} {w}x{h} and its frame box at {fx},{fy} {fw}x{fh}, "
            f"centre {fx + fw // 2},{fy + fh // 2}, which is outside {frame_w}x{frame_h}"
        )
        break
    return "; ".join(parts)


def dropped(elements: Iterable[Any], *, frame: Any = None, display: Any = None) -> dict[str, int]:
    """How many elements each drop reason removed, in the order they are checked.

    `the reader found 35` and `the table carries 19 of 35` say sixteen went
    somewhere. This says where, because a number nobody can act on is how the
    sixteen stayed unexplained.
    """
    counts = {"no role": 0, "no box": 0, "empty box": 0, "outside the frame": 0}
    for element in elements:
        reason = _drop_reason(element, frame=frame, display=display)
        if reason is not None:
            counts[reason] += 1
    return counts


def table_payload(
    elements: Iterable[Any],
    *,
    frame: Any,
    display: Any,
    frame_seq: int,
    table_id: str,
    limit: int = MAX_WIRE_ELEMENTS,
) -> dict[str, Any]:
    """The `ax.elements` payload for one frame, or a payload with no elements.

    `elements` are the reader's own objects (role, title, box in screen pixels).
    """
    from drishti.engine.framespace import FRAME, SCREEN, convert, scale_for

    frame_w = int(getattr(frame, "width", 0) or 0)
    frame_h = int(getattr(frame, "height", 0) or 0)
    scale = scale_for(frame, display) or (1.0, 1.0)
    scale_x, scale_y = scale
    out: list[dict[str, Any]] = []
    for element in numbered(elements, frame=frame, display=display, limit=limit):
        role = str(getattr(element, "role", "") or "").strip().lower()
        box = _box(element)
        if not role or box is None:  # numbered() already dropped these; kept as a guard
            continue
        x, y, w, h = box
        # The box in the frame the model is looking at, so the brain's own check
        # ("the centre is inside the frame") means what it says. The conversion
        # subtracts the monitor's origin, because the frame starts at that
        # monitor's corner and the reader's box starts at the desktop's.
        fx, fy = convert(x, y, space_from=SCREEN, space_to=FRAME, frame=frame, display=display)
        fw, fh = max(1, round(w / scale_x)), max(1, round(h / scale_y))
        # Two spaces, named, because one name carried two beliefs: `x, y, w, h` is the
        # frame the model was shown, and `sx, sy, sw, sh` is the same box in screen
        # pixels - what a pointer can actually reach. The click reads the screen box;
        # before this, it read the frame box as though it were screen, so on any
        # downscaled capture every press landed somewhere between the control and the
        # top-left corner of the screen.
        item: dict[str, Any] = {
            "n": len(out) + 1,
            "role": role,
            "x": fx,
            "y": fy,
            "w": fw,
            "h": fh,
            "sx": x,
            "sy": y,
            "sw": w,
            "sh": h,
        }
        # The reader's Element calls it `name`; only a fake calls it `title`. Reading
        # one name was the same fault as reading x/y/w/h: the table went to the model
        # with roles and boxes and no titles at all, which is the one thing a click by
        # name needs.
        title = str(getattr(element, "name", None) or getattr(element, "title", "") or "").strip()
        if title:
            item["title"] = title[:120]
        # The text inside a field, which the reader has always read (`uia_win._value`
        # asks GetValuePattern for edit, combobox, document, spinner and text roles)
        # and this payload has never carried. Without it the done-verdict cannot see
        # what was typed: it looks for the requested word among the table's values,
        # finds no `value` key anywhere, and ends a real run "the screen does not show
        # it yet". On 19 December that is exactly how `type hello into Notepad` ended
        # unverified on a real Windows desktop, with the word in the field.
        value = str(getattr(element, "value", "") or "").strip()
        if value:
            item["value"] = value[:120]
        # A row read from a picture says so on the row itself. `subrole` is a field the
        # brain has always accepted (elements.TEXT_KEYS); what is new is a client
        # filling it in for text a person can press. It travels because the brain needs
        # it to price and to speak the line: `text "Save"` is a word in a picture and
        # `button "Save"` is a control the app named, and they are not the same claim.
        if str(getattr(element, "eid", "") or "").startswith("ocr:"):
            item["subrole"] = "ocr"
        dialog = str(getattr(element, "dialog", "") or "").strip()
        if dialog:
            item["dialog"] = dialog[:120]
        out.append(item)
    return {"table": table_id, "frame_seq": int(frame_seq), "frame": [frame_w, frame_h], "elements": out}


def why_empty(elements: Iterable[Any], *, frame: Any, display: Any) -> str:
    """One line saying why a table came out empty.

    Run 50032626775: "the reader found 35", "the table carries 0 of 35", "the store now
    holds 0". The builder drops an element whose centre is outside the frame, and a
    whole table of them is not a crop - it is a scale or an origin. This prints the two
    numbers the drop compares, and the first element's box next to the centre computed
    from it, so the next run says which of the three it is instead of leaving it to be
    worked out from the code.
    """
    from drishti.engine.framespace import FRAME, SCREEN, convert, scale_for

    items = list(elements)
    frame_w = int(getattr(frame, "width", 0) or 0)
    frame_h = int(getattr(frame, "height", 0) or 0)
    scale_x, scale_y = scale_for(frame, display) or (1.0, 1.0)
    display_note = (
        f"display={getattr(display, 'display_id', getattr(display, 'id', '?'))} "
        f"display_size={getattr(display, 'width_pt', '?')}x{getattr(display, 'height_pt', '?')} "
        f"display_scale={getattr(display, 'scale', '?')}"
    )
    first = ""
    for element in items:
        box = _box(element)
        if box is None:
            continue
        x, y, w, h = box
        fx, fy = convert(x, y, space_from=SCREEN, space_to=FRAME, frame=frame, display=display)
        cx = fx + max(1, round(w / scale_x)) // 2
        cy = fy + max(1, round(h / scale_y)) // 2
        first = (
            f"; first element role={getattr(element, 'role', '?')!r} "
            f"box=({x},{y},{w},{h}) in screen pixels, centre=({cx},{cy}) in frame pixels"
        )
        break
    return f"frame={frame_w}x{frame_h} scale={scale_x:.3f}x{scale_y:.3f} {display_note}{first}"


def actionable(elements: Iterable[Any]) -> list[Any]:
    """The elements worth naming first, in the reader's own order.

    The reader walks the tree, so a window's controls come before the static text
    inside them; this only moves the roles a person acts on ahead of the structure,
    which is what the brain's prompt asks the model to prefer.
    """
    actionable_first: list[Any] = []
    rest: list[Any] = []
    for element in elements:
        role = str(getattr(element, "role", "") or "").strip().lower()
        (actionable_first if role in ACTIONABLE else rest).append(element)
    return actionable_first + rest
