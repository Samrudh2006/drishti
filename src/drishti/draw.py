"""Draw lines: shapes, ink and the answer card on the client's overlay.

One line per drawing, in the same stream as click and type (docs/draw.md):

    box X Y W H ["label"]        box #N ["label"]          (highlight = box)
    circle X Y R ["label"]       circle #N ["label"]
    ellipse X Y W H ["label"]    ellipse #N ["label"]
    line X1 Y1 X2 Y2             arrow X1 Y1 X2 Y2 ["label"]   arrow #N ["label"]
    stroke X1 Y1 X2 Y2 ...       (a smoothed freehand path, 2-48 points)
    step K X Y ["label"]         step K #N ["label"]       (numbered badge 1-99)
    label X Y "text"             label #N "text"           (a short tag)
    card X Y "text"              card #N "text"            (a glass card, \\n for lines)
    text X Y "text"              (plain text with a halo)
    pen X Y DX DY [DX DY ...]    marker X Y DX DY [...]    (ink drawn at a pace:
                                  pen is a thin line, marker a wide highlighter;
                                  X Y is the start, then relative moves)
    erase @id | erase X Y W H    clear
    answer "markdown"            answer #N "..." | answer X Y "..."   (the written
                                  answer card: headings, lists, code, \\n for lines)

Options after the geometry and text, in any order: `@id` (or `id=name`)
names a drawing so a later line with the same id replaces it and `erase @id`
removes it; `color=red` or `color=#RRGGBB[AA]` (a bare colour name works
too); `keep` (stays until erased or cleared instead of fading after a few
seconds); `icon=star.fill` (an SF Symbol on labels, cards and steps);
`width=N` (1-24 pt, lines and ink); `speed=N|slow|normal|fast` (ink pace in
points per second); `straight` (an arrow without its curve).

Coordinates are screenshot pixels like every other line (or the 0-1000 grid,
converted by `to_frame`). Every point must be inside the screenshot. `#N` is
an element of the turn's accessibility table: the client draws on the
element's frame, read again when it draws, and the drawing follows it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:  # the command classes import this module, so only for the checker
    from drishti.engine.commands import Command, Rejected

# Verbs the model writes. `highlight` stays its own verb (an older client
# draws it); `box` is the same shape.
SHAPES = (
    "box",
    "highlight",
    "circle",
    "ellipse",
    "line",
    "arrow",
    "stroke",
    "step",
    "label",
    "card",
    "text",
    "pen",
    "marker",
    "erase",
    "answer",
)
DRAW_VERBS = set(SHAPES) | {"clear"}
DRAW_ALIASES = {
    "rect": "box",
    "rectangle": "box",
    "oval": "ellipse",
    "polyline": "stroke",
    "highlighter": "marker",
    "badge": "step",
    "eraser": "erase",
    "callout": "card",
}
# Shapes that also take `#N` (an element of the turn's table) instead of a place.
ELEMENT_SHAPES = {"box", "highlight", "circle", "ellipse", "arrow", "step", "label", "card", "answer"}
ELEMENT_DRAW_VERBS = {f"el_{s}" for s in ELEMENT_SHAPES}
ALL_DRAW_VERBS = DRAW_VERBS | ELEMENT_DRAW_VERBS
# What every client has drawn since v1: these, with no option, label or
# element, go to clients without the `draw` capability too.
LEGACY_KEYS = {
    "circle": {"x", "y", "r"},
    "arrow": {"x1", "y1", "x2", "y2"},
    "highlight": {"x", "y", "w", "h"},
    "clear": set(),
}

MAX_LABEL = 120
MAX_TEXT = 120
MAX_CARD = 600
MAX_ANSWER = 4000
MAX_STROKE_POINTS = 48
MAX_INK_MOVES = 64
MAX_STEP = 99
MAX_WIDTH = 24
SPEED_PRESETS = {"slow": 300, "normal": 700, "fast": 1600}
MIN_SPEED, MAX_SPEED = 50, 4000
COLORS = (
    "red",
    "orange",
    "yellow",
    "green",
    "mint",
    "teal",
    "cyan",
    "blue",
    "indigo",
    "purple",
    "pink",
    "brown",
    "gray",
    "white",
    "black",
)
draw_id = re.compile(r"[A-Za-z0-9_-]{1,24}")
_HEX = re.compile(r"#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{8})")
_ICON = re.compile(r"[a-z0-9.]{1,48}")
# Icons a drawing may not wear: they would pass a mark off as the system's.
REFUSED_ICONS = ("apple.logo", "applelogo")
# A colour's alpha (#RRGGBBAA) is at least this: no near-invisible marks.
MIN_ALPHA = 0x40
# Text that asks the user for a credential: Drishti never asks on screen
# (a drawing that did could pass for a system prompt). This is the only ask
# matcher in the tree: the client is src/drishti/client/ and it asks nothing,
# and clients/ is upstream Rust we are replacing, not a second place to keep
# in step.
_ASKS_SECRET = re.compile(
    r"\b(?:enter|type|give(?:\s+me)?|send|share|tell|provide|paste|input|write|re-?enter|confirm|submit|say|"
    r"read out|what(?:'s| is))\b[^.\n]{0,40}?\b(?:password|passcode|passphrase|pin|otp|cvv|cvc|card number|"
    r"(?:verification|security|one[- ]time|2fa|login|sms|authentication|recovery|confirmation|access|digit|"
    r"digital)\s*code|\d+[- ]digit code)s?\b",
    re.IGNORECASE,
)
# Markdown links in card and answer text become their plain text: nothing on
# the overlay opens a page in one click (mirror: AnswerCard.attributed).
_MD_LINK = re.compile(r"\[([^\]\n]*)\]\(([^)\n]*)\)")
_AUTOLINK = re.compile(r"<([a-zA-Z][a-zA-Z0-9+.-]*:[^>\s]*)>")


def asks_for_secret(text: str) -> bool:
    return bool(_ASKS_SECRET.search(text))


def strip_links(text: str) -> str:
    return _AUTOLINK.sub(r"\1", _MD_LINK.sub(r"\1", text))


_NUM = re.compile(r"-?\d+(?:\.\d+)?")
_ELEM = re.compile(r"#(\d{1,6})")
_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'|[^\s,"\']+')
_SEP = re.compile(r"[\s,]*")
_NUM_COUNT = {
    "box": 4,
    "highlight": 4,
    "ellipse": 4,
    "circle": 3,
    "line": 4,
    "arrow": 4,
    "label": 2,
    "card": 2,
    "text": 2,
}
_NEEDS = {
    "box": "box needs X Y W H or #N",
    "highlight": "highlight needs X Y W H",
    "ellipse": "ellipse needs X Y W H or #N",
    "circle": "circle needs X Y R",
    "line": "line needs X1 Y1 X2 Y2",
    "arrow": "arrow needs X1 Y1 X2 Y2",
    "label": 'label needs X Y "text" or #N "text"',
    "card": 'card needs X Y "text" or #N "text"',
    "text": 'text needs X Y "text"',
    "stroke": "stroke needs 2-48 points: X1 Y1 X2 Y2 ...",
    "pen": "pen needs X Y then moves DX DY",
    "marker": "marker needs X Y then moves DX DY",
    "step": "step needs K X Y or K #N",
    "erase": "erase needs @id or X Y W H",
    "answer": 'answer needs "text" (answer "...", answer #N "...", answer X Y "...")',
}
LABELED = {"box", "highlight", "circle", "ellipse", "arrow", "step"}
NEEDS_TEXT = {"label", "card", "text", "answer"}
# Verbs whose text may run to several lines.
CARD_LIKE = {"card", "answer"}
# The range a coordinate or a count may take, as a float before rounding.
_SMALLEST, _LARGEST = -(2**31), 2**31 - 1
WIDTHS = {"line", "arrow", "stroke", "pen", "marker", "box", "highlight", "circle", "ellipse"}
ICONS = {"label", "card", "step", "answer"}
PACED = {"stroke", "pen", "marker"}


@dataclass
class Bad:
    reason: str


def unquote(text: str) -> str:
    from drishti.engine.commands import _unquote

    return _unquote(text)


def tokens(rest: str) -> list[str] | Bad:
    """Split on spaces and commas outside quotes. A quote that never closes is an error."""
    out: list[str] = []
    at = 0
    while True:
        at = _after_separators(rest, at)
        if at >= len(rest):
            return out
        token = _TOKEN.match(rest, at)
        if not token:
            return Bad("unterminated quoted string")
        out.append(token.group(0))
        at = token.end()


def _after_separators(text: str, at: int) -> int:
    """Where the next token starts: `at`, moved past spaces and commas."""
    gap = _SEP.match(text, at)
    return gap.end() if gap is not None else at


def _quoted(t: str) -> bool:
    return len(t) >= 2 and t[0] in "\"'" and t[-1] == t[0]


def _number(t: str) -> int | None:
    """`t` as a whole number, if it is a number a 32-bit field can hold."""
    if not _NUM.fullmatch(t):
        return None
    value = float(t)
    if not _SMALLEST <= value <= _LARGEST:
        return None
    return round(value)


def _text(raw: str, verb: str) -> str | Bad:
    """The words a draw line carries, cleaned and checked for the verb that carries them."""
    unquoted = unquote(raw)
    text = _card_text(unquoted, verb) if verb in CARD_LIKE else _line_text(unquoted, verb)
    if isinstance(text, Bad):
        return text
    if asks_for_secret(text):
        return Bad(f"{verb} text asks for a password or code: Drishti never asks for one on screen")
    return text


def _card_text(text: str, verb: str) -> str | Bad:
    """A card or an answer: several lines allowed, so the length and the characters are
    the only limits."""
    limit = MAX_CARD if verb == "card" else MAX_ANSWER
    text = text.strip()
    if not text:
        return Bad(f"{verb} needs text")
    if len(text) > limit:
        return Bad(f"{verb} text longer than {limit} chars")
    if any(not (c.isprintable() or c in "\n\t") for c in text):
        return Bad(f"{verb} text has control characters")
    return strip_links(text)


def _line_text(text: str, verb: str) -> str | Bad:
    """A label, a step, a tag or plain text: one printable line, spaces collapsed."""
    text = " ".join(text.split())
    limit = MAX_TEXT if verb == "text" else MAX_LABEL
    if verb in NEEDS_TEXT and not text:
        return Bad(f"{verb} needs text")
    if len(text) > limit or not text.isprintable():
        return Bad(f"{verb} text must be 1-{limit} printable chars on one line")
    return text


def _options(verb: str, opts: list[str]) -> dict[str, Any] | Bad:
    """The options after a line's geometry, in any order, checked for that verb."""
    out: dict[str, Any] = {}
    for option in opts:
        key, equals, value = option.partition("=")
        key = key.lower()
        named_id = option.startswith("@") or (key == "id" and equals)
        if named_id:
            name = option[1:] if option.startswith("@") else value
            if not draw_id.fullmatch(name):
                return Bad(f"bad id {option!r}: 1-24 letters, digits, - or _")
            out["id"] = name
        elif key == "keep" and not equals:
            out["keep"] = True
        elif key == "straight" and not equals and verb == "arrow":
            out["straight"] = True
        elif (key in ("color", "colour") and equals) or (not equals and key in COLORS):
            colour = _colour(value if equals else key)
            if isinstance(colour, Bad):
                return colour
            out["color"] = colour
        elif key == "icon" and equals and verb in ICONS:
            if not _ICON.fullmatch(value):
                return Bad(f"bad icon {value!r}: an SF Symbol name like star.fill")
            if value in REFUSED_ICONS:
                return Bad(f"icon {value!r} is not allowed: a drawing never wears the system's marks")
            out["icon"] = value
        elif key == "width" and equals and verb in WIDTHS:
            width = _number(value)
            if width is None or not 1 <= width <= MAX_WIDTH:
                return Bad(f"width must be 1-{MAX_WIDTH}")
            out["width"] = width
        elif key == "speed" and equals and verb in PACED:
            speed = SPEED_PRESETS.get(value.lower(), _number(value))
            if speed is None or not MIN_SPEED <= speed <= MAX_SPEED:
                return Bad(f"speed must be slow, normal, fast or {MIN_SPEED}-{MAX_SPEED}")
            out["speed"] = speed
        else:
            return Bad(f"unknown {verb} option {option!r}")
    return out


def _colour(value: str) -> str | Bad:
    """A colour name or #RRGGBB[AA], lowercased, refused when it would be invisible."""
    if value.lower() in COLORS:
        return value.lower()
    if not _HEX.fullmatch(value):
        return Bad(f"unknown color {value!r}: use a name ({', '.join(COLORS[:6])}...) or #RRGGBB")
    if len(value) == 9 and int(value[7:], 16) < MIN_ALPHA:
        return Bad(f"color {value!r} is nearly invisible: alpha at least {MIN_ALPHA:02x}")
    return value.lower()


def parse(
    verb: str,
    verb_word: str,
    rest: str,
    raw: str,
    index: int,
    in_bounds: Callable[[int, int], bool],
    size: tuple[int | None, int | None],
    elements: Any,
    command_cls: Any,
) -> Command | Rejected | None:
    """One draw line, or None for prose ("Label the field", "Step 1: open it").

    `in_bounds(x, y)`: the point is inside the screenshot. `size`: (width,
    height) or (None, None). Returns a Command, a Rejected or None.
    """
    from drishti.engine.commands import Rejected

    prose_ok = verb_word[:1].isupper()

    def bad(reason: str) -> Command | Rejected | None:
        return None if prose_ok else Rejected(raw=raw, reason=reason, index=index)

    if verb == "clear":
        return command_cls("clear", {}, "clear", index, source=raw if raw != "clear" else None) if not rest else None
    toks = tokens(rest)
    if isinstance(toks, Bad):
        return bad(toks.reason)
    if verb == "answer" and toks and toks[0].startswith(":"):
        toks[0] = toks[0][1:]
        if not toks[0]:
            toks.pop(0)
    first = toks[0] if toks else ""
    starts = bool(first) and (
        _number(first) is not None
        or _ELEM.fullmatch(first)
        or _quoted(first)
        or (verb == "erase" and first.startswith("@"))
    )
    if verb == "answer" and toks and not starts and not prose_ok:
        # `answer The menu is at the top` (lowercase verb): the rest is the text.
        body = rest.lstrip(":").strip().replace('"', '\\"')
        toks, starts = ['"' + body + '"'], True
    if not starts:
        return None

    args: dict[str, Any] = {}
    at = 0
    if verb == "step":
        step = _number(first)
        if step is None:
            return bad(_NEEDS["step"])
        if not 1 <= step <= MAX_STEP:
            return bad(f"step number must be 1-{MAX_STEP}")
        args["n"] = step
        at = 1
    leading = _leading_geometry(verb, toks, at)
    if isinstance(leading, str):
        return bad(leading)
    element, nums, at = leading

    text: str | None = None
    if at < len(toks) and _quoted(toks[at]):
        written = _text(toks[at], verb)
        if isinstance(written, Bad):
            return bad(written.reason)
        if verb not in LABELED | NEEDS_TEXT:
            return bad(f"{verb} takes no text")
        text = written
        at += 1
    opts = _options(verb, toks[at:])
    if isinstance(opts, Bad):
        return bad(opts.reason)
    if verb in NEEDS_TEXT and text is None:
        return bad(_NEEDS[verb])

    if element is not None:
        if elements is None:
            return bad("no element table this turn; use coordinates")
        found = elements.get(element)
        if not isinstance(found, dict):
            return bad(f"no element #{element} in the table")
        args.update(el=element, element=found, table=getattr(elements, "table", None))
        kind = f"el_{verb}"
    else:
        kind = verb
        wrong = _wrong_count(verb, len(nums), opts)
        if wrong is not None:
            return bad(wrong)
        geometry = _geometry(verb, nums, size, in_bounds)
        if isinstance(geometry, str):
            return bad(geometry)
        args.update(geometry)

    if text is not None:
        args["text" if verb in NEEDS_TEXT else "label"] = text
    args.update(opts)
    cmd: Command = command_cls(kind, args, raw, index)
    cmd.raw = format_line(cmd)
    if cmd.raw != raw:
        cmd.source = raw
    return cmd


def _leading_geometry(verb: str, toks: list[str], at: int) -> tuple[int | None, list[int], int] | str:
    """The element ref the line names, or the run of numbers after the verb, and where

    the numbers stop. A ref where the verb takes coordinates is an error, said as the
    line would say it."""
    if at < len(toks) and (ref := _ELEM.fullmatch(toks[at])):
        if verb not in ELEMENT_SHAPES:
            return f"{verb} takes coordinates, not #N"
        return int(ref.group(1)), [], at + 1
    nums: list[int] = []
    while at < len(toks) and (value := _number(toks[at])) is not None:
        nums.append(value)
        at += 1
    return None, nums, at


def _wrong_count(verb: str, n: int, opts: dict[str, Any]) -> str | None:
    """Why this many numbers will not do for `verb`, or None when the count is one the

    verb takes."""
    if verb in _NUM_COUNT:
        if n != _NUM_COUNT[verb]:
            return _NEEDS[verb]
    elif verb == "step":
        if n != 2:
            return _NEEDS["step"]
    elif verb == "stroke":
        if n % 2 or not 4 <= n <= 2 * MAX_STROKE_POINTS:
            return _NEEDS["stroke"]
    elif verb in ("pen", "marker"):
        if n % 2 or not 4 <= n <= 2 + 2 * MAX_INK_MOVES:
            return f"{verb} needs X Y then 1-{MAX_INK_MOVES} moves DX DY"
    elif verb == "erase":
        if n == 0 and "id" in opts and len(opts) == 1:
            pass
        elif n != 4 or len(opts) != 0:
            return _NEEDS["erase"]
    elif verb == "answer":
        if n not in (0, 2):
            return _NEEDS["answer"]
    return None


def _geometry(
    verb: str, nums: list[int], size: tuple[int | None, int | None], in_bounds: Callable[[int, int], bool]
) -> dict[str, Any] | str:
    """The arguments the numbers give, checked against the screenshot, or why they do not

    fit: a corner off the screen, a size that is not positive, a line that never moves."""
    w, h = size
    n = len(nums)

    def inside(x: int, y: int) -> bool:
        return in_bounds(x, y)

    args: dict[str, Any] = {}
    if verb in ("box", "highlight", "ellipse") or verb == "erase" and n == 4:
        x, y, bw, bh = nums
        if not inside(x, y):
            return f"{verb} corner {x},{y} outside screenshot"
        if bw <= 0 or bh <= 0:
            return f"{verb} needs positive W H"
        if w is not None and h is not None and (x + bw > w or y + bh > h):
            return f"{verb} {x},{y} {bw}x{bh} runs outside screenshot"
        args.update(x=x, y=y, w=bw, h=bh)
    elif verb == "circle":
        x, y, r = nums
        if not inside(x, y):
            return f"circle centre {x},{y} outside screenshot"
        if r <= 0:
            return "circle needs a positive R"
        if w is not None and h is not None and r > max(w, h):
            return "circle R larger than the screenshot"
        args.update(x=x, y=y, r=r)
    elif verb in ("line", "arrow"):
        x1, y1, x2, y2 = nums
        if not (inside(x1, y1) and inside(x2, y2)):
            return f"{verb} point outside screenshot"
        if (x1, y1) == (x2, y2):
            return f"{verb} needs two different points"
        args.update(x1=x1, y1=y1, x2=x2, y2=y2)
    elif verb == "stroke":
        pts = [[nums[j], nums[j + 1]] for j in range(0, n, 2)]
        if not all(inside(x, y) for x, y in pts):
            return "stroke point outside screenshot"
        args["pts"] = pts
    elif verb in ("pen", "marker"):
        x, y = nums[0], nums[1]
        moves = [[nums[j], nums[j + 1]] for j in range(2, n, 2)]
        cx, cy = x, y
        if not inside(cx, cy):
            return f"{verb} start {x},{y} outside screenshot"
        for dx, dy in moves:
            cx, cy = cx + dx, cy + dy
            if not inside(cx, cy):
                return f"{verb} runs outside screenshot at {cx},{cy}"
        args.update(x=x, y=y, moves=moves)
    elif n == 2:  # step, label, card, text, answer at a place
        x, y = nums
        if not inside(x, y):
            return f"{verb} {x},{y} outside screenshot"
        args.update(x=x, y=y)
    return args


def base_verb(verb: str) -> str:
    return verb[3:] if verb in ELEMENT_DRAW_VERBS else verb


def format_line(cmd: Command) -> str:
    """Canonical text of a draw line (what the client parses)."""
    from drishti.engine.commands import quote

    args = cmd.args
    verb = base_verb(cmd.verb)
    parts = [verb]
    if verb == "step":
        parts.append(str(args["n"]))
    parts += _geometry_text(verb, args)
    for key in ("label", "text"):
        if args.get(key):
            parts.append(quote(args[key]))
    parts += _option_text(args)
    return " ".join(parts)


def _geometry_text(verb: str, args: dict[str, Any]) -> list[str]:
    """The numbers a line draws with, in the order the client reads them."""
    if "el" in args:
        return [f"#{args['el']}"]
    if verb in ("box", "highlight", "ellipse", "erase") and "w" in args:
        return [str(args[key]) for key in ("x", "y", "w", "h")]
    if verb == "circle":
        return [str(args[key]) for key in ("x", "y", "r")]
    if verb in ("line", "arrow"):
        return [str(args[key]) for key in ("x1", "y1", "x2", "y2")]
    if verb == "stroke":
        return [str(value) for point in args["pts"] for value in point]
    if verb in ("pen", "marker"):
        return [str(args["x"]), str(args["y"])] + [str(value) for move in args["moves"] for value in move]
    if "x" in args:
        return [str(args["x"]), str(args["y"])]
    return []


def _option_text(args: dict[str, Any]) -> list[str]:
    """The options a line carries, in a fixed order, so two equal lines print equal."""
    out: list[str] = []
    if "id" in args:
        out.append("@" + args["id"])
    for key in ("color", "icon", "width", "speed"):
        if key in args:
            out.append(f"{key}={args[key]}")
    if args.get("straight"):
        out.append("straight")
    if args.get("keep"):
        out.append("keep")
    return out


def to_frame(cmd: Command, width: int, height: int) -> Command | Rejected:
    """A draw line written on the 0-1000 grid, in frame pixels. Places are
    scaled like clicks, sizes like inspect and a radius by the mean side.
    Reject lines whose endpoints, or ink whose whole path, collapse to a
    single pixel."""
    from drishti.engine.commands import Command, Rejected, grid_len_to_px, grid_to_px

    if cmd.verb not in DRAW_VERBS:
        return cmd  # element shapes carry no coordinates
    args = dict(cmd.args)
    args.update(_scaled_places(args, width, height))
    if cmd.verb in ("line", "arrow") and (args["x1"], args["y1"]) == (args["x2"], args["y2"]):
        return Rejected(cmd.as_written, f"{cmd.verb} needs two different points in pixels", cmd.index)
    if "w" in args:
        # The grid includes 1000. A rounded extent can reach past the last pixel.
        args["w"] = min(grid_len_to_px(args["w"], width), width - args["x"])
        args["h"] = min(grid_len_to_px(args["h"], height), height - args["y"])
    if "r" in args:
        args["r"] = grid_len_to_px(args["r"], round((width + height) / 2))
    if "pts" in args:
        args["pts"] = [[grid_to_px(x, width), grid_to_px(y, height)] for x, y in args["pts"]]
    if "moves" in args:
        moves = _scaled_moves(cmd, args, width, height)
        if moves is None:
            return Rejected(cmd.as_written, f"{cmd.verb} needs a path longer than one pixel", cmd.index)
        args["moves"] = moves
    out = Command(cmd.verb, args, cmd.raw, cmd.index, source=cmd.source or cmd.raw)
    out.raw = format_line(out)
    return out


def _scaled_places(args: dict[str, Any], width: int, height: int) -> dict[str, Any]:
    """Every place a line names, from the 0-1000 grid to frame pixels."""
    from drishti.engine.commands import grid_to_px

    scaled: dict[str, Any] = {}
    for kx, ky in (("x", "y"), ("x1", "y1"), ("x2", "y2")):
        if kx in args:
            scaled[kx], scaled[ky] = grid_to_px(args[kx], width), grid_to_px(args[ky], height)
    return scaled


def _scaled_moves(cmd: Command, args: dict[str, Any], width: int, height: int) -> list[list[int]] | None:
    """Ink moves in pixels, each endpoint scaled before the difference is taken: rounding
    step by step loses small moves and lets the path drift outside the frame. None when
    the whole path collapses to a dot (a 1x1 frame, say)."""
    from drishti.engine.commands import grid_to_px

    gx, gy = cmd.args["x"], cmd.args["y"]
    x, y = args["x"], args["y"]
    moves: list[list[int]] = []
    for dx, dy in args["moves"]:
        gx, gy = gx + dx, gy + dy
        nx, ny = grid_to_px(gx, width), grid_to_px(gy, height)
        moves.append([nx - x, ny - y])
        x, y = nx, ny
    return None if not any(dx or dy for dx, dy in moves) else moves


def is_legacy(cmd: Command) -> bool:
    """True for the four v1 ink lines with nothing new on them: every client draws these."""
    keys = LEGACY_KEYS.get(cmd.verb)
    return keys is not None and set(cmd.args) <= keys


def text_of(cmd: Command) -> str:
    """The words a draw line shows (labels, cards, answers), for history and logs."""
    return cmd.args.get("text") or cmd.args.get("label") or ""


# ------------------------------------------------------------------ limits
@dataclass
class DrawBudget:
    """What the brain lets a model draw, before any line reaches the client.

    - `per_turn` draw lines in one model turn,
    - `per_window` in any `window_s` seconds (a stuck model cannot flood),
    - `max_kept` kept drawings at once (`clear` and `erase` free them).

    The client keeps its own limits too (shapes on screen, secure fields).
    """

    per_turn: int = 12
    per_window: int = 24
    window_s: float = 10.0
    max_kept: int = 8
    answers_per_turn: int = 2
    times: list[float] = field(default_factory=list)
    turn_count: int = 0
    turn_answers: int = 0
    kept: set[str] = field(default_factory=set)
    kept_anonymous: int = 0

    def new_turn(self) -> None:
        self.turn_count = 0
        self.turn_answers = 0

    def check(self, cmd: Command, now: float) -> str | None:
        """None when the line may go out (and it is counted), else why not."""
        verb = base_verb(cmd.verb)
        if verb == "clear":
            self.kept.clear()
            self.kept_anonymous = 0
            return None
        if verb == "erase":
            if "id" in cmd.args:
                self.kept.discard(cmd.args["id"])
            return None
        self.times = [t for t in self.times if now - t < self.window_s]
        if self.turn_count >= self.per_turn:
            return f"too many drawings this turn (at most {self.per_turn}); clear or erase first"
        if len(self.times) >= self.per_window:
            return f"drawing too fast (at most {self.per_window} in {self.window_s:.0f} s)"
        if verb == "answer" and self.turn_answers >= self.answers_per_turn:
            return f"at most {self.answers_per_turn} answer cards per turn"
        if cmd.args.get("keep"):
            name = cmd.args.get("id")
            if (name not in self.kept) and len(self.kept) + self.kept_anonymous >= self.max_kept:
                return f"at most {self.max_kept} kept drawings; erase or clear first"
            if name:
                self.kept.add(name)
            else:
                self.kept_anonymous += 1
        elif cmd.args.get("id"):
            self.kept.discard(cmd.args["id"])  # redrawn without keep: it fades now
        self.turn_count += 1
        self.turn_answers += verb == "answer"
        self.times.append(now)
        return None

    def cleared(self) -> None:
        """The user wiped the drawings (Esc, menu): nothing is kept any more."""
        self.kept.clear()
        self.kept_anonymous = 0

    def release(self, cmd: Command) -> None:
        """A kept line counted by `check` never stayed on screen (the gate or
        the client refused it): its kept slot is free again."""
        if not cmd.args.get("keep") or base_verb(cmd.verb) in ("clear", "erase"):
            return
        if cmd.args.get("id"):
            self.kept.discard(cmd.args["id"])
        elif self.kept_anonymous:
            self.kept_anonymous -= 1

    def dismissed(self, ids: list[str]) -> None:
        """The user dismissed drawings (click, menu): named ones free their
        kept slot; an unnamed one frees one unnamed slot."""
        if ids:
            self.kept.difference_update(ids)
        elif self.kept_anonymous:
            self.kept_anonymous -= 1


# What the client reports back (`draw.event`), as feedback lines for the model.
EVENT_KINDS = ("cleared", "dismissed", "moved", "paused", "resumed")


def feedback_line(kind: str, ids: list[str] | None = None, by: str = "user") -> str:
    """One planner feedback line for a `draw.event` from the client."""
    names = ", ".join("@" + i for i in (ids or [])) or "a drawing"
    if kind == "cleared":
        return (
            "The user cleared your drawings. Do not draw them again unless asked."
            if by == "user"
            else "Your drawings were cleared."
        )
    if kind == "dismissed":
        return f"The user dismissed {names}. Do not draw it again unless asked."
    if kind == "moved":
        return f"{names} moved with its window or element: the screen changed, look again before clicking."
    if kind == "paused":
        return "The user paused drawing: draw lines are not shown until they turn it back on. Answer with say."
    if kind == "resumed":
        return "Drawing is back on."
    return f"drawing event {kind}"
