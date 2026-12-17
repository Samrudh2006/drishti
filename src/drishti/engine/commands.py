"""The command language: what a model's line means, and when it is refused.

A planner answers in short lines - `click 640 360`, `type "hello"`, `press #2`,
`box 1 2 30 40 "here"` - and this module is the only place that says what each one
means. Everything downstream trusts it: the safety gate judges a `Command`, the
client receives a line this module formatted, and a person reading a failure reads
a `Rejected` reason written here.

Three rules the grammar keeps, and they are why it looks fussy:

* a line that is prose is not a command. "Move the mouse to the button" is the
  model talking, and refusing it would fill the log with errors nobody can act on;
* a line that is *meant* as a command but cannot be run is refused in words the
  model can answer for, because a silently dropped line is a task that did nothing;
* numbers are validated against the frame when the frame is known, so a click
  outside the screenshot never reaches the client.

The drawing verbs live in the drawing module; this one hands them over rather than
re-implementing their grammar, and that module is still the vendored one - it is
the next item on the replacement list, and until then its parser is borrowed, not
owned.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Union

from drishti import draw
from drishti.engine.keys import MODIFIERS, normalize_key, parse_combo
from drishti.open_links import link_error

# ----------------------------------------------------------------- the surface
# The drawing module owns its own verbs and aliases; this module only needs to
# know they exist so that `ink box ...` and `box ...` reach it.
INK_VERBS = draw.DRAW_VERBS

VERBS = {
    "move",
    "click",
    "double",
    "drag",
    "scroll",
    "type",
    "press",
    "hold",
    "release",
    "wait",
    "inspect",
    "say",
    "done",
    "task",
    "note",
    "point",
    "focus",
    "open",
    "ink",
    "copy",
} | INK_VERBS

# The names a model uses for a verb it means, mapped to the verb we run.
VERB_ALIASES = {
    "doubleclick": "double",
    "double_click": "double",
    "dblclick": "double",
    "rightclick": "click",
    "right_click": "click",
    "mouse_move": "move",
    "hover": "move",
    "key": "press",
    "hotkey": "press",
    "keypress": "press",
    "sleep": "wait",
    "finish": "done",
    "write": "type",
} | draw.DRAW_ALIASES

# Element lines are internal verbs: the wire carries `press #N`, `type #N "..."`,
# `focus #N`, and the client resolves the id in the table the model was shown.
ELEMENT_VERBS = {"el_press", "el_type", "el_focus"}
# Lines that change the outside world. The safety gate and the timings read this.
MUTATING = {"click", "double", "drag", "type", "press", "hold", "scroll", "open", "copy"} | ELEMENT_VERBS
POINTER = {"move", "click", "double", "drag", "scroll", "inspect"}
# Mouse drawing in one turn, enforced where the lines run rather than only asked
# for in the prompt: a model that draws twenty strokes in one answer has to be
# stopped by code, not by good manners.
MAX_STROKES_PER_TURN = 6
MAX_STROKE_POINTS = 40
# Rectangles of the screenshot: X Y W H.
RECT_VERBS = {"inspect", "highlight", "copy"}
# Guide mode shows and never acts: pointing and drawing only.
SHOW_VERBS = {"point_at", "el_point"} | draw.ALL_DRAW_VERBS
# Lines whose element id the client resolves, acting or not.
ELEMENT_REF_VERBS = ELEMENT_VERBS | {"el_point"} | draw.ELEMENT_DRAW_VERBS
# Lines that carry screenshot coordinates, so the grid conversion applies.
COORD_VERBS = POINTER | {"point_at", "circle", "arrow", "highlight", "copy"}
# Everything Guide mode lets through. A verb added later is refused in Guide
# until someone lists it here, which is the safe way round.
GUIDE_VERBS = {"say", "done", "note", "task", "wait", "inspect"} | SHOW_VERBS
STRING_VERBS = {"type", "say", "done", "note", "point", "open"}

MAX_WAIT_MS = 10_000
MIN_COPY_PX = 8  # smaller than this is a slip, not a picture
MAX_TYPE_CHARS = 2_000
MAX_POINT_CHARS = 200
MAX_OPEN_CHARS = 200
MAX_LABEL_CHARS = 120
MAX_ELEMENT_ID = 100_000

_ELEMENT = re.compile(r"#(\d{1,6})\b(.*)$", re.S)
_NUMBER = r"-?\d+(?:\.\d+)?"
# A model names the control it is clicking: `click 607 578 "Cancel"`. The label is a
# hint for the person reading the trace, and the numbers decide where the click lands,
# so a quoted label is dropped rather than making the whole line invalid.
_CLICK_LABEL = re.compile(r'"[^"]*"|\'[^\']*\'')
_BULLET = re.compile(r"^\s*(?:[-*•>]+\s*|\d+[.)]\s+|`+)?")
_CALL = re.compile(r"^([A-Za-z_]+)\((.*)\)\s*;?$")
_SMART = str.maketrans({"“": '"', "”": '"', "„": '"', "‘": "'", "’": "'"})


# ------------------------------------------------------------------- the shape
@dataclass
class Command:
    """One line, read and checked."""

    verb: str
    args: dict[str, Any]
    raw: str
    index: int = 0
    # The line as the model wrote it, when `raw` was rewritten (grid coordinates
    # converted to pixels). This is what that model is shown back.
    source: str | None = None

    def summary(self) -> str:
        return self.raw

    @property
    def as_written(self) -> str:
        return self.source or self.raw


@dataclass
class Rejected:
    """A line that was meant as a command and cannot be run, with the reason."""

    raw: str
    reason: str
    index: int = 0


Parsed = Union[Command, Rejected]


# ------------------------------------------------------------------ the words
def quote(text: str) -> str:
    """Double-quoted, with the escapes the reader (and the Swift parser) read."""
    escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t")
    return f'"{escaped}"'


NAME_KEYS = ("title", "label", "placeholder", "help", "id")


def element_name(el: dict[str, Any]) -> str:
    """What the element is called: title, label, placeholder, help, then id."""
    for key in NAME_KEYS:
        value = el.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def element_role(el: dict[str, Any]) -> str:
    """AXButton -> button, AXTextField -> textfield."""
    role = str(el.get("role") or "")
    return (role[2:] if role.startswith("AX") else role).lower() or "element"


def element_describe(el: dict[str, Any]) -> str:
    """`button "Send"`, or an unnamed element by its nearest named ancestor.

    The name comes from the target app, so it is untrusted text; it is capped so
    that a hostile or broken app cannot push a paragraph into the log or the pill.
    """
    name = element_name(el)
    if name:
        return f"{element_role(el)} {quote(name[:80])}"
    ancestor = el.get("ancestor")
    if isinstance(ancestor, str) and ancestor.strip():
        return f"{element_role(el)} in {quote(ancestor.strip()[:80])}"
    return element_role(el)


def element_names(el: dict[str, Any]) -> list[str]:
    """Every name the element goes by, for the safety gate's name floor.

    An icon button titled with a symbol may have the word "delete" only in its id,
    and the gate has to see both.
    """
    names = [value.strip() for key in NAME_KEYS if isinstance(value := el.get(key), str) and value.strip()]
    if not names and isinstance(ancestor := el.get("ancestor"), str) and ancestor.strip():
        names.append(ancestor.strip())
    return names


def element_dialog(el: dict[str, Any]) -> str:
    """The title and text of the dialog or alert the element sits in, or ""."""
    dialog = el.get("dialog")
    return dialog.strip() if isinstance(dialog, str) else ""


def command_element(cmd: Command) -> dict[str, Any] | None:
    """The element this line names, for the verbs that name one."""
    element = cmd.args.get("element")
    return element if cmd.verb in ELEMENT_REF_VERBS and isinstance(element, dict) else None


def element_text(cmd: Command) -> str:
    """What the element id stands for - `button "Send"` - or ""."""
    element = command_element(cmd)
    return element_describe(element) if element else ""


def describe_command(cmd: Command) -> str:
    """The line plus what its element id stands for: `press #12 (button "Send")`.

    This is what a confirmation shows and what a log records: an id alone means
    nothing to a person, and the name alone loses which line was sent.
    """
    what = element_text(cmd)
    return f"{cmd.raw} ({what})" if what else cmd.raw


# ------------------------------------------------------------------ the reading
def _unquote(text: str) -> str:
    """The text inside a quoted string, with its escapes read."""
    s = text.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
        body = s[1:-1]
        out: list[str] = []
        index = 0
        while index < len(body):
            char = body[index]
            if char == "\\" and index + 1 < len(body):
                following = body[index + 1]
                out.append({"n": "\n", "t": "\t", '"': '"', "'": "'", "\\": "\\"}.get(following, "\\" + following))
                index += 2
                continue
            out.append(char)
            index += 1
        return "".join(out)
    return s


def _unterminated_quote(text: str) -> bool:
    """True when the text opens a quote that never closes, which is a cut-off line."""
    s = text.strip()
    if not s or s[0] not in "\"'":
        return False
    index = 1
    while index < len(s):
        if s[index] == "\\":
            index += 2
            continue
        if s[index] == s[0]:
            return False
        index += 1
    return True


def _clean(line: str) -> str:
    """The line with the wrappers a model puts round commands taken off.

    Bullets, numbering, backticks and `click(10, 20)` all arrive in practice, and
    all mean the same line.
    """
    s = line.translate(_SMART).strip()
    s = _BULLET.sub("", s, count=1)
    s = s.rstrip("`").strip()
    call = _CALL.match(s)
    return f"{call.group(1)} {call.group(2)}" if call else s


def _nums(tokens: list[str], count: int) -> list[int] | None:
    """The first `count` tokens as whole numbers, or None if any is not one."""
    if len(tokens) < count:
        return None
    out: list[int] = []
    for token in tokens[:count]:
        if not re.fullmatch(_NUMBER, token):
            return None
        value = float(token)
        if not -(2**31) <= value <= 2**31 - 1:
            return None
        out.append(round(value))
    return out


def _label(tail: str) -> str | None:
    """The optional quoted label after a point.

    "" when there is none, None when the tail is not one short quoted string - the
    difference matters, because an empty label is fine and a broken one is a refusal.
    """
    tail = tail.strip()
    if tail.startswith(":"):
        tail = tail[1:].strip()
    if not tail:
        return ""
    if not (len(tail) >= 2 and tail[0] in "\"'" and tail[-1] == tail[0]):
        return None
    text = " ".join(_unquote(tail).split())
    if len(text) > MAX_LABEL_CHARS or not text.isprintable():
        return None
    return text


def _element_line(
    verb: str, verb_raw: str, verb_word: str, rest: str, raw: str, index: int, elements: Any
) -> Parsed | None:
    """`press #N`, `click #N`, `type #N "text"`, `focus #N`, `point #N "label"`."""

    def bad(reason: str) -> Rejected:
        return Rejected(raw=raw, reason=reason, index=index)

    found = _ELEMENT.match(rest)
    if not found:
        return None if verb_word[0].isupper() else bad(f"{verb} needs #N (an element id from the table)")
    number, tail = int(found.group(1)), found.group(2).strip()
    if not 1 <= number <= MAX_ELEMENT_ID:
        return bad(f"no element #{number} in the table")

    text: str | None = None
    label: str | None = None
    if verb == "point":
        label = _label(tail)
        if label is None:
            return bad('point #N takes an optional quoted label: point #N "label"')
        kind = "el_point"
    elif verb in {"press", "click"}:
        if verb_raw in {"rightclick", "right_click"} or tail:
            return bad("press #N takes no options; use coordinates for right or multiple clicks")
        kind = "el_press"
    elif verb == "focus":
        if tail:
            return bad("focus #N takes no options")
        kind = "el_focus"
    else:
        if tail.startswith(":"):
            tail = tail[1:].strip()
        if not (len(tail) >= 2 and tail[0] in "\"'" and tail[-1] == tail[0]):
            return bad('type #N needs quoted text: type #N "text"')
        text = _unquote(tail)
        if not text:
            return bad("type needs text")
        if len(text) > MAX_TYPE_CHARS:
            return bad(f"type text longer than {MAX_TYPE_CHARS} chars")
        kind = "el_type"

    if elements is None:
        return bad("no element table this turn; use coordinates")
    element = elements.get(number)
    if not isinstance(element, dict):
        return bad(f"no element #{number} in the table")
    if kind not in {"el_focus", "el_point"} and element.get("enabled") is False:
        return bad(f"element #{number} is disabled")

    args: dict[str, Any] = {"el": number, "element": element, "table": getattr(elements, "table", None)}
    if kind == "el_point":
        args["label"] = label or element_name(element)[:MAX_LABEL_CHARS]
        line = f"point #{number}" + (f" {quote(label)}" if label else "")
    elif text is None:
        line = f"{'focus' if kind == 'el_focus' else 'press'} #{number}"
    else:
        args["text"] = text
        line = f"type #{number} {quote(text)}"
    return Command(kind, args, line, index, source=raw if raw != line else None)


def _command_shaped(line: str) -> bool:
    """Whether a line with an unknown first word is an attempt to act.

    Numbers, a quoted string, an element id or a single word all say "command";
    a sentence does not, and stays prose.
    """
    if " " not in line.strip():
        return True
    return any(char.isdigit() or char in "\"'" or char == "#" for char in line)


def parse_line(
    line: str, *, width: int | None = None, height: int | None = None, index: int = 0, elements: Any = None
) -> Parsed | None:
    """Read one line. None for blank lines and prose, Rejected for a bad command."""
    s = _clean(line)
    if not s or s.startswith("#") or s.startswith("//"):
        return None
    head = re.match(r"([A-Za-z_]+)\b(.*)$", s)
    if not head:
        return None
    verb = head.group(1).lower()
    rest = head.group(2).strip()
    verb_raw = verb
    verb = VERB_ALIASES.get(verb, verb)
    if verb not in VERBS:
        # A word that is not a verb is usually the model talking, and refusing
        # every sentence would fill the log with errors nobody can act on. A line
        # shaped like a command - numbers, a quoted string, an element id, or one
        # word on its own - is the model trying to act with a verb we do not have,
        # and that is refused by name so it can try again instead of vanishing.
        if _command_shaped(s):
            known = ", ".join(sorted(VERBS))
            return Rejected(raw=s, reason=f"unknown verb {verb_raw!r}; the verbs are: {known}", index=index)
        return None
    raw = s

    def bad(reason: str) -> Rejected:
        return Rejected(raw=raw, reason=reason, index=index)

    def in_bounds(x: int, y: int) -> bool:
        if width is None or height is None:
            return x >= 0 and y >= 0
        return 0 <= x < width and 0 <= y < height

    verb_word = head.group(1)
    if verb == "ink":
        shape = re.match(r"([A-Za-z_]+)\b(.*)$", rest)
        if shape is None:
            return None if verb_word[0].isupper() else bad("ink needs a shape: box, circle, arrow, line, pen, clear...")
        shape_verb = draw.DRAW_ALIASES.get(shape.group(1).lower(), shape.group(1).lower())
        if shape_verb not in INK_VERBS:
            return None if verb_word[0].isupper() else bad("ink needs a shape: box, circle, arrow, line, pen, clear...")
        verb, rest = shape_verb, shape.group(2).strip()

    if verb == "focus" or (verb in {"press", "click", "type", "point"} and rest.startswith("#")):
        return _element_line(verb, verb_raw, head.group(1), rest, raw, index, elements)

    if verb == "point" and re.match(_NUMBER, rest):
        # Guide mode: show a place, with an optional label.
        found = re.match(rf"({_NUMBER})[\s,]+({_NUMBER})(.*)$", rest, re.S)
        if found is None:
            return bad('point needs X Y: point X Y "label"')
        xy = _nums([found.group(1), found.group(2)], 2)
        if xy is None:
            return bad('point needs X Y: point X Y "label"')
        if not in_bounds(*xy):
            return bad(f"point {xy[0]},{xy[1]} outside screenshot")
        label = _label(found.group(3))
        if label is None:
            return bad('point X Y takes an optional quoted label: point X Y "label"')
        return Command("point_at", {"x": xy[0], "y": xy[1], "label": label}, raw, index)

    if verb in INK_VERBS:
        drawn: Parsed | None = draw.parse(verb, verb_word, rest, raw, index, in_bounds, (width, height), elements, Command)
        return drawn

    if verb in STRING_VERBS:
        quoted = len(rest) >= 2 and rest[0] in "\"'" and rest[-1] == rest[0]
        if not quoted and head.group(1)[0].isupper():
            return None  # "Type the query into..." is a sentence, not a command
        if rest.startswith(":"):
            rest = rest[1:].strip()
        if _unterminated_quote(rest):
            return bad("unterminated quoted string")
        text = _unquote(rest)
        if verb == "type" and not text:
            return bad("type needs text")
        if verb == "type" and len(text) > MAX_TYPE_CHARS:
            return bad(f"type text longer than {MAX_TYPE_CHARS} chars")
        if verb == "point" and not (text.strip() and len(text) <= MAX_POINT_CHARS and text.isprintable()):
            return bad(f"point needs one short instruction (1-{MAX_POINT_CHARS} printable chars)")
        if verb == "open":
            if not (text.strip() and len(text) <= MAX_OPEN_CHARS and text.isprintable()):
                return bad(f"open needs an app, folder or link (1-{MAX_OPEN_CHARS} printable chars)")
            problem = link_error(text)
            if problem:
                return bad(problem)
        return Command(verb, {"text": text}, raw, index)

    tokens = [token for token in re.split(r"[\s,]+", rest) if token]

    if verb in {"move", "double"}:
        xy = _nums(tokens, 2)
        if xy is None:
            return bad(f"{verb} needs X Y") if tokens and re.match(_NUMBER, tokens[0]) else None
        if not in_bounds(*xy):
            return bad(f"point {xy[0]},{xy[1]} outside screenshot")
        return Command(verb, {"x": xy[0], "y": xy[1]}, raw, index)

    if verb == "click":
        tokens = [token for token in re.split(r"[\s,]+", _CLICK_LABEL.sub(" ", rest)) if token]
        xy = _nums(tokens, 2)
        if xy is None:
            return bad("click needs X Y") if tokens and re.match(_NUMBER, tokens[0]) else None
        if not in_bounds(*xy):
            return bad(f"point {xy[0]},{xy[1]} outside screenshot")
        button = "right" if verb_raw in {"rightclick", "right_click"} else "left"
        count = 1
        for token in tokens[2:]:
            lower = token.lower()
            if lower in {"left", "right", "middle"}:
                button = lower
            elif re.fullmatch(r"x[1-3]", lower):
                count = int(lower[1:])
            else:
                return bad(f"unknown click option {token!r}")
        if not 1 <= count <= 3:
            return bad("click count must be 1-3")
        return Command("click", {"x": xy[0], "y": xy[1], "button": button, "count": count}, raw, index)

    if verb == "drag":
        values = _nums(tokens, 4)
        if values is None:
            return bad("drag needs X1 Y1 X2 Y2")
        if not (in_bounds(values[0], values[1]) and in_bounds(values[2], values[3])):
            return bad("drag point outside screenshot")
        return Command("drag", {"x1": values[0], "y1": values[1], "x2": values[2], "y2": values[3]}, raw, index)

    if verb == "scroll":
        values = _nums(tokens, 4)
        if values is None:
            return bad("scroll needs X Y DX DY")
        if not in_bounds(values[0], values[1]):
            return bad("scroll point outside screenshot")
        return Command("scroll", {"x": values[0], "y": values[1], "dx": values[2], "dy": values[3]}, raw, index)

    if verb == "inspect":
        values = _nums(tokens, 4)
        if values is None:
            return bad("inspect needs X Y W H")
        if values[2] <= 0 or values[3] <= 0:
            return bad("inspect needs positive W H")
        return Command("inspect", {"x": values[0], "y": values[1], "w": values[2], "h": values[3]}, raw, index)

    if verb == "copy":
        values = _nums(tokens, 4)
        if values is None:
            return bad("copy needs X Y W H")
        if values[2] < MIN_COPY_PX or values[3] < MIN_COPY_PX:
            return bad(f"copy needs W and H of at least {MIN_COPY_PX}")
        if not in_bounds(values[0], values[1]):
            return bad("copy region starts outside screenshot")
        return Command("copy", {"x": values[0], "y": values[1], "w": values[2], "h": values[3]}, raw, index)

    if verb == "press":
        if not tokens:
            return bad("press needs KEY[+KEY]")
        combo = parse_combo(rest.replace(" ", "")) if "+" in rest else parse_combo(tokens[0])
        if combo is None:
            return bad(f"unknown key in {rest!r}")
        return Command("press", {"keys": combo}, raw, index)

    if verb in {"hold", "release"}:
        if not tokens:
            return bad(f"{verb} needs KEY")
        if tokens[0].lower() == "mouse":
            # hold mouse [left|right|middle] / release mouse: the button at the
            # pointer, paired with move for a drag.
            button = tokens[1].lower() if len(tokens) > 1 else "left"
            if button not in {"left", "right", "middle"}:
                return bad(f"unknown mouse button {tokens[1]!r}")
            return Command(verb, {"key": "mouse", "button": button, "modifier": False}, raw, index)
        key = normalize_key(tokens[0])
        if key is None:
            if verb == "release" and tokens[0].lower() == "all":
                return Command("release", {"key": "all"}, raw, index)
            return bad(f"unknown key {tokens[0]!r}")
        return Command(verb, {"key": key, "modifier": key in MODIFIERS}, raw, index)

    if verb == "wait":
        values = _nums(tokens, 1)
        if values is None:
            return bad("wait needs MS")
        if not 0 <= values[0] <= MAX_WAIT_MS:
            return bad(f"wait must be 0-{MAX_WAIT_MS} ms")
        return Command("wait", {"ms": values[0]}, raw, index)

    if verb == "task":
        sub, _, tail = rest.partition(" ")
        sub = sub.lower()
        if sub == "add":
            if _unterminated_quote(tail):
                return bad("unterminated quoted string")
            text = _unquote(tail)
            if not text:
                return bad("task add needs text")
            return Command("task", {"op": "add", "text": text}, raw, index)
        if sub in {"activate", "done"}:
            task_id = tail.strip().strip('"')
            if not re.fullmatch(r"[0-9]{1,18}", task_id):
                return bad(f"task {sub} needs a numeric ID")
            return Command("task", {"op": sub, "id": int(task_id)}, raw, index)
        return bad("a task line needs add, activate or done")

    return None


# --------------------------------------------------------------- coordinates
# How a model writes X and Y. "pixels" is the grammar's own space. "norm1000" is
# a 0-1000 grid over the screenshot, which some models are trained on; those
# lines are validated on the grid, converted to the frame's pixels and rewritten,
# so the gate, the logs and the client only ever see pixels.
PIXELS, NORM1000 = "pixels", "norm1000"
COORDINATE_SPACES = (PIXELS, NORM1000)
GRID = 1000


def grid_to_px(value: int, size: int) -> int:
    """A grid coordinate as a pixel in a frame of this size."""
    return round(value * size / GRID)


def grid_len_to_px(value: int, size: int) -> int:
    """A grid length as a pixel length."""
    return max(1, round(value * size / GRID))


def format_command(cmd: Command) -> str:
    """The canonical line for a command whose coordinates changed."""
    if cmd.verb in draw.ALL_DRAW_VERBS:
        line: str = draw.format_line(cmd)
        return line
    a = cmd.args
    if cmd.verb in {"move", "double"}:
        return f"{cmd.verb} {a['x']} {a['y']}"
    if cmd.verb == "click":
        tail = f" {a['button']}" + (f" x{a['count']}" if a["count"] > 1 else "")
        return f"click {a['x']} {a['y']}{tail}"
    if cmd.verb == "drag":
        return f"drag {a['x1']} {a['y1']} {a['x2']} {a['y2']}"
    if cmd.verb == "scroll":
        return f"scroll {a['x']} {a['y']} {a['dx']} {a['dy']}"
    if cmd.verb in RECT_VERBS:
        return f"{cmd.verb} {a['x']} {a['y']} {a['w']} {a['h']}"
    if cmd.verb == "point_at":
        return f"point {a['x']} {a['y']}" + (f" {quote(a['label'])}" if a.get("label") else "")
    if cmd.verb == "circle":
        return f"circle {a['x']} {a['y']} {a['r']}"
    if cmd.verb == "arrow":
        return f"arrow {a['x1']} {a['y1']} {a['x2']} {a['y2']}"
    return cmd.raw


def grid_to_frame(cmd: Command, width: int, height: int) -> Parsed:
    """Convert a command written on the grid to frame pixels.

    Points and rectangle sizes scale with the frame; a circle's radius scales by
    the mean of the two sides, because the grid stretches the axes differently and
    a circle has one number. Scroll amounts stay as they are: the grammar defines
    them as an amount to scroll, not as a place on the screen.
    """
    if cmd.verb in draw.ALL_DRAW_VERBS:
        converted_draw: Parsed = draw.to_frame(cmd, width, height)
        return converted_draw
    if cmd.verb not in COORD_VERBS:
        return cmd
    args = dict(cmd.args)
    for key_x, key_y in (("x", "y"), ("x1", "y1"), ("x2", "y2")):
        if key_x in args:
            args[key_x], args[key_y] = grid_to_px(args[key_x], width), grid_to_px(args[key_y], height)
    if cmd.verb in RECT_VERBS:
        args["w"], args["h"] = grid_len_to_px(args["w"], width), grid_len_to_px(args["h"], height)
    if cmd.verb == "circle":
        args["r"] = grid_len_to_px(args["r"], round((width + height) / 2))
    converted = Command(cmd.verb, args, cmd.raw, cmd.index, source=cmd.raw)
    converted.raw = format_command(converted)
    return converted


# ---------------------------------------------------------------- streamed text
@dataclass
class LineParser:
    """Feed the model's answer as it streams; get commands back line by line.

    A complete line is a command the moment its newline arrives, which is what
    lets the brain act while the model is still talking. A trailing line with no
    newline is not read until `flush`, so half a line is never run.
    """

    width: int | None = None
    height: int | None = None
    buffer: str = ""
    count: int = 0
    in_fence: bool = False
    prose: list[str] = field(default_factory=list)
    space: str = PIXELS
    elements: Any = None  # the element table shown to the model this turn

    def __post_init__(self) -> None:
        if self.space not in COORDINATE_SPACES:
            raise ValueError(f"unknown coordinate space {self.space!r}; use one of {COORDINATE_SPACES}")
        if self.space == NORM1000 and not (self.width and self.height and self.width > 0 and self.height > 0):
            # Without the frame size a grid point cannot be converted, and would
            # reach the client as if it were a pixel.
            raise ValueError(f"{NORM1000} needs the frame width and height, got {self.width}x{self.height}")

    def feed(self, chunk: str) -> list[Parsed]:
        self.buffer += chunk
        out: list[Parsed] = []
        while "\n" in self.buffer:
            line, self.buffer = self.buffer.split("\n", 1)
            out.extend(self._line(line))
        return out

    def flush(self) -> list[Parsed]:
        line, self.buffer = self.buffer, ""
        return self._line(line) if line.strip() else []

    def _line(self, line: str) -> list[Parsed]:
        stripped = line.strip()
        if stripped.startswith("```"):
            # A fence is either a language tag (ignore) or a command with backticks
            # round it (read). The toggle keeps a fenced block from being run twice.
            self.in_fence = not self.in_fence
            rest = stripped.lstrip("`").strip()
            if not rest or (re.fullmatch(r"[A-Za-z0-9_-]+", rest) and rest.lower() not in VERBS):
                return []
            line = rest
        if self.space == NORM1000:
            parsed = parse_line(line, width=GRID + 1, height=GRID + 1, index=self.count, elements=self.elements)
            if isinstance(parsed, Command):
                parsed = grid_to_frame(parsed, self.width or 0, self.height or 0)
        else:
            parsed = parse_line(line, width=self.width, height=self.height, index=self.count, elements=self.elements)
        if parsed is None:
            if stripped:
                self.prose.append(stripped)
            return []
        self.count += 1
        return [parsed]


def parse_all(
    text: str, *, width: int | None = None, height: int | None = None, space: str = PIXELS, elements: Any = None
) -> list[Parsed]:
    """Read a whole answer at once, the same way the streaming reader would.

    Prose is dropped here. When it matters how much was dropped, use
    `parse_report`, which says which lines it could not read.
    """
    return parse_report(text, width=width, height=height, space=space, elements=elements)[0]


def parse_report(
    text: str, *, width: int | None = None, height: int | None = None, space: str = PIXELS, elements: Any = None
) -> tuple[list[Parsed], list[str]]:
    """Read an answer and say what it was, and what it could not read.

    A line the model wrote that is not a command is not nothing: it is either
    prose (fine, and dropped) or an attempt that failed (a refusal, which is in
    the first list). This returns the second list - the lines that produced
    neither - so a caller can count them rather than infer from a short list.
    """
    parser = LineParser(width=width, height=height, space=space, elements=elements)
    parsed = parser.feed(text) + parser.flush()
    return parsed, list(parser.prose)


def coordinate_space(provider: Any, override: str | None = None) -> str:
    """The space a planner writes in: the config's choice, then the provider's."""
    if override and override != "auto":
        if override not in COORDINATE_SPACES:
            raise ValueError(f"unknown coordinate space {override!r}; use auto or one of {COORDINATE_SPACES}")
        return override
    space = getattr(provider, "coordinate_space", PIXELS)
    return space if space in COORDINATE_SPACES else PIXELS


def model_space(model: str) -> str:
    """The grid a model writes in, by convention, for adapters serving many vendors.

    Qwen3-VL and Gemini write relative coordinates; Qwen2.5-VL and everything else
    here writes pixels.
    """
    name = model.lower().rsplit("/", 1)[-1]
    if re.match(r"qwen3-vl(?:$|[:-])", name):
        return NORM1000
    return NORM1000 if "gemini" in model.lower() else PIXELS
