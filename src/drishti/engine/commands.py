"""The command language: what one of the model's lines means, and when it is refused.

A planner answers in short lines - `click 640 360`, `type "hello"`, `press #2`,
`box 1 2 30 40 "here"` - and this module is the only place that says what each line
means. Everything downstream trusts the answer: the safety gate judges a `Command`, the
client runs a line this module wrote back out, and a person reading a failure reads a
`Rejected` reason written here.

Three rules the grammar keeps:

* a line of prose is not a command. "Move the mouse to the button" is the model talking,
  and refusing it would fill the log with errors nobody can act on. A line that starts
  with a verb from the table is an attempt, though, and an attempt is answered - either it
  runs or it says why it cannot;
* a line that is meant as a command and cannot be run is refused in words the model can
  act on, because a line that disappears silently is a task that did nothing and nobody
  who learns anything;
* numbers are checked against the frame whenever the frame is known, so a click outside
  the screenshot never reaches the client.

The drawing verbs belong to the drawing module. This one knows they exist, hands them
over, and does not re-implement their grammar.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Union

from drishti import draw
from drishti.engine.keys import MODIFIERS, normalize_key, parse_combo
from drishti.engine.provenance import Source
from drishti.open_links import link_error

# ----------------------------------------------------------------- the surface
# What the drawing module owns: this one only needs the names, so that `ink box ...` and
# `box ...` both reach it.
INK_VERBS = draw.DRAW_VERBS

# Every verb a line may start with. The drawing verbs come from the drawing module; the
# rest are the ones this module reads itself.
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
    "run",
    "read",
    "write",
    "clipboard",
    "sheet",
    "doc",
} | INK_VERBS

# The other names a model uses for a verb it means, each mapped to the verb that runs.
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

# The element verbs are the internal ones: the model writes `press #N` and the line that
# leaves here names an id the client resolves in the table the model was shown.
ELEMENT_VERBS = {"el_press", "el_type", "el_focus"}

# Lines that change something outside this process. The safety gate and the timings read
# this set, so a verb that acts has to be listed here or it is treated as harmless.
# A shell command and a file write change the machine as surely as a click does, so
# they are in this set: the safety gate and the confirmation read it, and a verb that
# acts outside this process but is not listed here would be treated as harmless.
MUTATING = {
    "click",
    "double",
    "drag",
    "type",
    "press",
    "hold",
    "scroll",
    "open",
    "copy",
    "run",
    "write",
    "clipboard",
    "sheet",
    "doc",
} | ELEMENT_VERBS

# Lines that put the pointer somewhere, with or without pressing.
POINTER = {"move", "click", "double", "drag", "scroll", "inspect"}

# Mouse drawing in one turn is enforced where the lines run rather than asked for in the
# prompt: a model that draws twenty strokes in one answer has to be stopped by code.
MAX_STROKES_PER_TURN = 6
MAX_STROKE_POINTS = 40

# Rectangles of the screenshot, written X Y W H.
RECT_VERBS = {"inspect", "highlight", "copy"}

# Guide mode shows and never acts, so it lets through pointing and drawing only.
SHOW_VERBS = {"point_at", "el_point"} | draw.ALL_DRAW_VERBS

# Lines whose element id the client resolves, whether they act on it or not.
ELEMENT_REF_VERBS = ELEMENT_VERBS | {"el_point"} | draw.ELEMENT_DRAW_VERBS

# Lines that carry screenshot coordinates, which is what decides whether the grid
# conversion applies to them.
COORD_VERBS = POINTER | {"point_at", "circle", "arrow", "highlight", "copy"}

# Everything Guide mode lets through. A verb added later is refused in Guide mode until
# someone lists it here, which is the safe way round.
GUIDE_VERBS = {"say", "done", "note", "task", "wait", "inspect"} | SHOW_VERBS

# The verbs whose one argument is a piece of text.
STRING_VERBS = {"type", "say", "done", "note", "point", "open"}

MAX_WAIT_MS = 10_000
# A wait for the screen to reach a state has its own ceiling: it is spent looking at
# the screen rather than doing nothing, and it is the one verb that is supposed to be
# slow, so it gets more room than a sleep.
WAIT_FOR_MS = 10_000
# A drag is a path. Two ends are the ordinary case; more points are a slider walked,
# a selection round a corner or a stroke on a canvas.
MAX_DRAG_POINTS = 8
# A command line, a path and a file's contents. The command is one line of a plan and
# the contents are what a generated patch or a note looks like; both are bounded so a
# model cannot spend a turn's budget writing a novel into a quoted string.
MAX_RUN_CHARS = 1_000
MAX_PATH_CHARS = 1_000
MAX_WRITE_CHARS = 20_000
MIN_COPY_PX = 8  # smaller than this is a slip, not a picture
MAX_TYPE_CHARS = 2_000
MAX_POINT_CHARS = 200
MAX_OPEN_CHARS = 200
MAX_LABEL_CHARS = 120
# The three buttons a held pointer can name. Anything else is a typo, not a button.
MOUSE_BUTTONS = ("left", "right", "middle")
MAX_ELEMENT_ID = 100_000
MAX_ELEMENT_NAME_CHARS = 80  # an app's own text is untrusted, so its names are capped

_ELEMENT = re.compile(r"#(\d{1,6})\b(.*)$", re.S)
_NUMBER = r"-?\d+(?:\.\d+)?"

# A model often names the control it is clicking: `click 607 578 "Cancel"`. The label is a
# hint for whoever reads the trace and the numbers decide where the click lands, so the
# label is dropped rather than making the whole line invalid.
_CLICK_LABEL = re.compile(r'"[^"]*"|\'[^\']*\'')

# What a model wraps a line in: a bullet, a number, a fence, a call spelling, smart quotes.
_BULLET = re.compile(r"^\s*(?:[-*\u2022>]+\s*|\d+[.)]\s+|`+)?")
_CALL = re.compile(r"^([A-Za-z_]+)\((.*)\)\s*;?$")
_SMART = str.maketrans({"\u201c": '"', "\u201d": '"', "\u201e": '"', "\u2018": "'", "\u2019": "'"})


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
    origin: Source | None = None  # set by the caller, never accepted from model text
    cleanup_input: bool = False  # trusted move-back before releasing held input
    # The lowest tier this line may be judged at, when the line that runs is not the line
    # that was written. A pixel click that is carried out as a press on the named control
    # under the point is still the pixel click a person's app was set to refuse: the
    # substitution may raise the bar, never lower it.
    tier_floor: str | None = None
    # The pass the gate issued for this exact line (`engine/gatepass.py`). Set by
    # `SafetyGate.finalize`, spent once by the sink, and empty on every line the gate
    # has not decided about - which is how a line that skipped the gate is refused at
    # the place where it would have acted. `dataclasses.replace` carries it, so the
    # copy a fast-path approval posts still carries the pass its own decision minted.
    gate_pass: str = ""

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
# The escapes a quoted string carries, in the order they have to be applied. The backslash
# goes first: escaping it after the others would escape the escapes themselves.
_QUOTE_ESCAPES = (("\\", "\\\\"), ('"', '\\"'), ("\n", "\\n"), ("\t", "\\t"))


def quote(text: str) -> str:
    """Double-quoted, with the escapes the reader (and the Swift parser) read."""
    for raw, escaped in _QUOTE_ESCAPES:
        text = text.replace(raw, escaped)
    return f'"{text}"'


NAME_KEYS = ("title", "label", "placeholder", "help", "id")


def element_name(el: dict[str, Any]) -> str:
    """What the element is called: title, label, placeholder, help, then id."""
    for key in NAME_KEYS:
        value = el.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def element_role(el: dict[str, Any]) -> str:
    """The role name a person would use: the accessibility prefix off, and lower case."""
    role = str(el.get("role") or "")
    return (role[2:] if role.startswith("AX") else role).lower() or "element"


def element_describe(el: dict[str, Any]) -> str:
    """`button "Send"`, or an unnamed element by its nearest named ancestor.

    The name comes from the target app, so it is untrusted text; it is capped so
    that a hostile or broken app cannot push a paragraph into the log or the pill.
    """
    name = element_name(el)
    if name:
        return f"{element_role(el)} {quote(name[:MAX_ELEMENT_NAME_CHARS])}"
    ancestor = el.get("ancestor")
    if isinstance(ancestor, str) and ancestor.strip():
        return f"{element_role(el)} in {quote(ancestor.strip()[:MAX_ELEMENT_NAME_CHARS])}"
    return element_role(el)


def element_names(el: dict[str, Any]) -> list[str]:
    """Every name the element goes by, for the safety gate's name floor.

    An icon button titled with a symbol may have the word "delete" only in its id,
    and the gate has to see both.
    """
    names = []
    for key in NAME_KEYS:
        value = el.get(key)
        if isinstance(value, str) and value.strip():
            names.append(value.strip())
    # The id is evidence for the machine's risk assessment and never a word spoken to the
    # person. The reader stopped repeating a control's own id back as its name (a
    # captionless button arrives from UI Automation with "2001" for a Name and the same
    # "2001" for an AutomationId), and that decision must not soften the gate: a control
    # whose AutomationId says "Delete" is as dangerous as one captioned "Delete", and the
    # row still carries the id, so it is read here for the risk words and nowhere else.
    eid = el.get("eid")
    if isinstance(eid, str) and eid.strip() and eid.strip() not in names:
        names.append(eid.strip())
    if names:
        return names
    ancestor = el.get("ancestor")
    return [ancestor.strip()] if isinstance(ancestor, str) and ancestor.strip() else []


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
# The escapes a quoted argument can carry. Anything else keeps its backslash, because an
# unknown escape is more likely to be a path than a mistake, and dropping the backslash would
# change what the line means.
_ESCAPES = {"n": "\n", "t": "\t", '"': '"', "'": "'", "\\": "\\"}


def _is_quoted(s: str) -> bool:
    """Whether this text is one quoted string, in either kind of quote."""
    return len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'"


def _unquote(text: str) -> str:
    """The text inside a quoted string, with its escapes read."""
    s = text.strip()
    if not _is_quoted(s):
        return s
    body = s[1:-1]
    out: list[str] = []
    index = 0
    while index < len(body):
        char = body[index]
        if char == "\\" and index + 1 < len(body):
            following = body[index + 1]
            out.append(_ESCAPES.get(following, "\\" + following))
            index += 2
            continue
        out.append(char)
        index += 1
    return "".join(out)


def _unterminated_quote(text: str) -> bool:
    """True when the text opens a quote that never closes, which is a cut-off line."""
    s = text.strip()
    if not s or s[0] not in "\"'":
        return False
    # A backslash escapes the character after it, so an escaped quote does not close the
    # string: "a\"b" is one quoted string and "a\" is a cut-off line.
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
    if call is None:
        return s
    return f"{call.group(1)} {call.group(2)}"


# A coordinate has to fit a signed 32-bit integer, because that is what the client takes.
_INT32 = 2**31


def _whole_number(token: str) -> int | None:
    """One token as a whole number, or None when it is not one or does not fit a coordinate."""
    if not re.fullmatch(_NUMBER, token):
        return None
    value = float(token)
    if not -_INT32 <= value <= _INT32 - 1:
        return None
    return round(value)


def _nums(tokens: list[str], count: int) -> list[int] | None:
    """The first `count` tokens as whole numbers, or None if any is not one."""
    if len(tokens) < count:
        return None
    out: list[int] = []
    for token in tokens[:count]:
        value = _whole_number(token)
        if value is None:
            return None
        out.append(value)
    return out


def _label(tail: str) -> str | None:
    """The label a point may carry after its id.

    Three answers, and the difference between two of them is the point: an empty string means
    the point has no label, and None means the tail was not a single quoted string, which is
    a refusal rather than a label nobody wrote.
    """
    rest = tail.strip()
    if rest[:1] == ":":
        rest = rest[1:].strip()
    if rest == "":
        return ""
    quoted = len(rest) >= 2 and rest[0] in "\"'" and rest[-1] == rest[0]
    if not quoted:
        return None
    label = " ".join(_unquote(rest).split())
    if len(label) > MAX_LABEL_CHARS or not label.isprintable():
        return None
    return label


def _element_operand(
    verb: str, verb_raw: str, tail: str, bad: Callable[[str], Rejected]
) -> tuple[str, str | None, str | None] | Rejected:
    """Everything an element verb carries past the id: a label, a text, or nothing.

    Each verb has exactly one shape it accepts, and the shapes differ on purpose. Point takes
    a label if it is given one. Press and click take nothing, because a right click or a
    repeated click has no element spelling and the line has to be told so rather than have
    the extra quietly dropped. Focus takes nothing. Type takes quoted text, and is the only
    one with a length limit, because it is the only one that reaches a field.
    """
    if verb == "point":
        label = _label(tail)
        if label is None:
            return bad('point #N takes an optional quoted label: point #N "label"')
        return "el_point", None, label

    if verb == "type":
        rest = tail[1:].strip() if tail[:1] == ":" else tail
        if not (len(rest) >= 2 and rest[0] in "\"'" and rest[-1] == rest[0]):
            return bad('type #N needs quoted text: type #N "text"')
        text = _unquote(rest)
        if not text:
            return bad("type needs text")
        if len(text) > MAX_TYPE_CHARS:
            return bad(f"type text longer than {MAX_TYPE_CHARS} chars")
        return "el_type", text, None

    # press, click and focus are the three that carry nothing. A right click is the case
    # that makes the refusal worth having: it has no element spelling at all, so it is
    # refused whether or not the line also carries something extra.
    if verb in {"press", "click"}:
        if tail or verb_raw in {"rightclick", "right_click"}:
            return bad("press #N takes no options; use coordinates for right or multiple clicks")
        return "el_press", None, None
    if tail:
        return bad(f"{verb} #N takes no options")
    return "el_focus", None, None


def _element_row(
    elements: Any, number: int, kind: str, bad: Callable[[str], Rejected]
) -> dict[str, Any] | Rejected:
    """The row an element line names, or the reason it cannot be used.

    Focus and point are allowed on a disabled row, because neither presses anything; every
    other element verb acts on the element and needs it enabled.
    """
    if elements is None:
        return bad("no element table this turn; use coordinates")
    element = elements.get(number)
    if not isinstance(element, dict):
        return bad(f"no element #{number} in the table")
    if kind not in {"el_focus", "el_point"} and element.get("enabled") is False:
        return bad(f"element #{number} is disabled")
    return element


def _element_line(
    verb: str, verb_raw: str, verb_word: str, rest: str, raw: str, index: int, elements: Any
) -> Parsed | None:
    """A line that names an element by id instead of a place: `press #N`, `type #N "text"`.

    The id is what the model was shown in the table, and everything the line needs after it -
    a text, a label, or nothing at all - is what _element_operand decides. The row itself has
    to exist and, unless the verb only looks, has to be enabled, which is _element_row.
    """
    bad = _refuser(raw, index)
    found = _ELEMENT.match(rest)
    if not found:
        # An id-less line is a refusal, unless it was written as a sentence: a capitalised
        # verb is how a person writes, and "Press #2" from a model that meant a key is rare
        # enough that the sentence reading is the safer one.
        return None if verb_word[0].isupper() else bad(f"{verb} needs #N (an element id from the table)")
    number = int(found.group(1))
    tail = found.group(2).strip()
    if not 1 <= number <= MAX_ELEMENT_ID:
        return bad(f"no element #{number} in the table")

    operand = _element_operand(verb, verb_raw, tail, bad)
    if isinstance(operand, Rejected):
        return operand
    kind, text, label = operand

    row = _element_row(elements, number, kind, bad)
    if isinstance(row, Rejected):
        return row

    args: dict[str, Any] = {
        "el": number,
        "element": row,
        "table": getattr(elements, "table", None),
    }
    if kind == "el_point":
        # A point with no label of its own is labelled by the element's own name, which is
        # the best the person watching can be given without inventing one.
        args["label"] = label or element_name(row)[:MAX_LABEL_CHARS]
        line = f"point #{number}" + (f" {quote(label)}" if label else "")
    elif text is None:
        line = f"{'focus' if kind == 'el_focus' else 'press'} #{number}"
    else:
        args["text"] = text
        line = f"type #{number} {quote(text)}"
    # The line is what the client runs; when it is not the line the model wrote, both are
    # kept so the trace can show what was sent and what it was made from.
    return Command(kind, args, line, index, source=raw if raw != line else None)


def _point_argument_refusal(
    verb: str, verb_word: str, tokens: list[str], bad: Callable[[str], Rejected]
) -> Parsed | None:
    """Why a point-taking verb cannot use what it was given, or None for a sentence.

    A line that starts with a verb from the table is an attempt: it is refused so the model
    can correct it and the log keeps a trace, and the refusal says what it was given rather
    than only that something was wrong. A capitalised line that starts with a verb is how a
    sentence looks - "Move the mouse to the button" - and stays prose, which is the same rule
    the string verbs use.
    """
    if verb_word[0].isupper():
        return None
    if not tokens:
        return bad(f"{verb} needs X Y")
    return bad(f"{verb} needs X Y as numbers, and got {' '.join(tokens)}")


def _hold_line(
    verb: str, tokens: list[str], raw: str, index: int, bad: Callable[[str], Rejected]
) -> Parsed:
    """A key or a mouse button held down, or let go.

    The pointer has its own two spellings - `hold mouse [button]` and `release mouse`, which
    pair with a move to make a drag. Everything else names a key, and `release all` is the
    way to let go of whatever happens to be down.
    """
    if not tokens:
        return bad(f"{verb} needs KEY")

    head = tokens[0].lower()
    if head == "mouse":
        button = "left"
        if len(tokens) > 1:
            button = tokens[1].lower()
        if button not in MOUSE_BUTTONS:
            return bad(f"unknown mouse button {tokens[1]!r}")
        return Command(verb, {"key": "mouse", "button": button, "modifier": False}, raw, index)

    if verb == "release" and head == "all":
        return Command("release", {"key": "all"}, raw, index)

    key = normalize_key(tokens[0])
    if key is None:
        return bad(f"unknown key {tokens[0]!r}")
    return Command(verb, {"key": key, "modifier": key in MODIFIERS}, raw, index)


def _task_line(
    rest: str, raw: str, index: int, bad: Callable[[str], Rejected]
) -> Parsed:
    """A task line: add one, or activate or complete one by its id.

    The id is an id and not a name, so it is checked as digits rather than looked up. The
    table it points into belongs to the caller; all this has to decide is whether the line
    could mean anything at all.
    """
    operation, _, argument = rest.partition(" ")
    operation = operation.lower()

    if operation == "add":
        if _unterminated_quote(argument):
            return bad("unterminated quoted string")
        text = _unquote(argument)
        if text == "":
            return bad("task add needs text")
        return Command("task", {"op": "add", "text": text}, raw, index)

    if operation not in {"activate", "done"}:
        return bad("a task line needs add, activate or done")

    task_id = argument.strip().strip('"')
    if re.fullmatch(r"[0-9]{1,18}", task_id) is None:
        return bad(f"task {operation} needs a numeric ID")
    return Command("task", {"op": operation, "id": int(task_id)}, raw, index)


def _ink_shape(
    verb_word: str, rest: str, bad: Callable[[str], Rejected]
) -> tuple[str, str] | Rejected | None:
    """The shape an `ink` line names, and the rest of the line after it.

    Ink is the one verb whose argument starts with another verb - a shape - and a shape has
    aliases of its own, so `ink rect` and `ink box` are the same drawing. A line that names no
    shape, or one that is not a drawing shape, is refused by naming what the shapes are,
    unless the word was capitalised, which makes it a sentence rather than an attempt.
    """
    shape = re.match(r"([A-Za-z_]+)\b(.*)$", rest)
    if shape is not None:
        shape_verb = draw.DRAW_ALIASES.get(shape.group(1).lower(), shape.group(1).lower())
        if shape_verb in INK_VERBS:
            return shape_verb, shape.group(2).strip()
    if verb_word[0].isupper():
        return None
    return bad("ink needs a shape: box, circle, arrow, line, pen, clear...")


def _string_verb_line(
    verb: str,
    verb_word: str,
    rest: str,
    raw: str,
    index: int,
    bad: Callable[[str], Rejected],
) -> Parsed | None:
    """A verb whose whole argument is one piece of text: say, done, note, type, point, open.

    An unquoted argument only counts as a command when the verb was written in lower case.
    "Type the query into the box" is a sentence, and it is the same rule that keeps a
    sentence about clicking out of the log. A colon in front of the text is the model's own
    punctuation and is dropped. An open is also checked against the link rules, because a
    link is something the line will act on rather than something it will say.
    """
    if verb_word[0].isupper():
        quoted = len(rest) >= 2 and rest[0] in "\"'" and rest[-1] == rest[0]
        if not quoted:
            return None
    if rest.startswith(":"):
        rest = rest[1:].strip()
    if _unterminated_quote(rest):
        return bad("unterminated quoted string")

    text = _unquote(rest)
    problem = _text_problem(verb, text)
    if problem is not None:
        return bad(problem)
    if verb == "open":
        link_problem = link_error(text)
        if link_problem:
            return bad(link_problem)
    return Command(verb, {"text": text}, raw, index)


def _text_problem(verb: str, text: str) -> str | None:
    """Why a text argument cannot be used, or None when it can.

    The limits differ per verb because the text means something different: a type is a
    keystroke stream, a point is one short instruction, and an open is a name or a link.
    All three have to be printable, because the line is read back by a parser and a control
    character has no meaning there.
    """
    if verb == "type":
        if not text:
            return "type needs text"
        if len(text) > MAX_TYPE_CHARS:
            return f"type text longer than {MAX_TYPE_CHARS} chars"
        return None
    if verb == "point" and not (
        text.strip() and len(text) <= MAX_POINT_CHARS and text.isprintable()
    ):
        return f"point needs one short instruction (1-{MAX_POINT_CHARS} printable chars)"
    if verb == "open" and not (
        text.strip() and len(text) <= MAX_OPEN_CHARS and text.isprintable()
    ):
        return f"open needs an app, folder or link (1-{MAX_OPEN_CHARS} printable chars)"
    return None


# The verbs whose arguments are four numbers, and what a line of each has to say when it does
# not have them.
_FOUR_NUMBER_VERBS = {
    "drag": "drag needs X1 Y1 X2 Y2",
    "scroll": "scroll needs X Y DX DY",
    "inspect": "inspect needs X Y W H",
    "copy": "copy needs X Y W H",
}


# The argument names each four-number verb gives its numbers. A drag is two ends, a scroll
# is a place and an amount, and a rectangle is a corner and a size - which is why the same
# four numbers are not the same four things.
_FOUR_NUMBER_KEYS: dict[str, tuple[str, str, str, str]] = {
    "drag": ("x1", "y1", "x2", "y2"),
    "scroll": ("x", "y", "dx", "dy"),
    "inspect": ("x", "y", "w", "h"),
    "copy": ("x", "y", "w", "h"),
}


def _four_number_problem(
    verb: str, values: list[int], in_bounds: Callable[[int, int], bool]
) -> str | None:
    """What is wrong with the four numbers, or None when nothing is.

    The checks differ because the verbs do. A drag has two ends and both must be on screen; a
    scroll has one place and an amount, and only the place is bounded; a rectangle has to be
    big enough to mean something, at a different size for inspecting it than for copying it;
    and a copy starts on screen as well, because the picture is taken from there.
    """
    if verb == "drag":
        both_ends = in_bounds(values[0], values[1]) and in_bounds(values[2], values[3])
        return None if both_ends else "drag point outside screenshot"
    if verb == "scroll":
        return None if in_bounds(values[0], values[1]) else "scroll point outside screenshot"
    if verb == "inspect":
        return None if values[2] > 0 and values[3] > 0 else "inspect needs positive W H"
    if values[2] < MIN_COPY_PX or values[3] < MIN_COPY_PX:
        return f"copy needs W and H of at least {MIN_COPY_PX}"
    return None if in_bounds(values[0], values[1]) else "copy region starts outside screenshot"


def _four_number_line(
    verb: str,
    tokens: list[str],
    raw: str,
    index: int,
    bad: Callable[[str], Rejected],
    in_bounds: Callable[[int, int], bool],
) -> Parsed:
    """A verb whose arguments are four numbers: drag, scroll, inspect and copy.

    Read the four, say what is wrong with them if anything is, and then hand them to the
    command under the names that verb uses for them.
    """
    values = _nums(tokens, 4)
    if values is None:
        return bad(_FOUR_NUMBER_VERBS[verb])
    problem = _four_number_problem(verb, values, in_bounds)
    if problem is not None:
        return bad(problem)
    return Command(verb, dict(zip(_FOUR_NUMBER_KEYS[verb], values)), raw, index)


_RUN_DIR = re.compile(r"\s+in\s+('[^']*'|\"[^\"]*\")$", re.IGNORECASE)


def _split_quoted(text: str) -> tuple[str, str] | None:
    """The first quoted string and what follows it, or None when it does not start with one."""
    s = text.strip()
    if not s or s[0] not in "\"'":
        return None
    quote_char = s[0]
    index = 1
    while index < len(s):
        if s[index] == "\\":
            index += 2
            continue
        if s[index] == quote_char:
            return s[: index + 1], s[index + 1 :].strip()
        index += 1
    return None


def _two_quoted_strings(text: str) -> bool:
    """Whether this text is one quoted string and then another, which is a file write."""
    split = _split_quoted(text)
    return split is not None and _is_quoted(split[1])


def _run_line(rest: str, raw: str, index: int, bad: Callable[[str], Rejected]) -> Parsed:
    """`run "command" [in "directory"]`: a command line, and where to run it.

    The command is one string, because that is what a shell takes and because a plan
    that has to split its own arguments is a plan that gets them wrong. The directory
    is optional and separate, so "run the tests" does not depend on the terminal
    happening to be somewhere.
    """
    text = rest.strip()
    if not text:
        return bad('run needs a command in quotes, like run "git status"')
    directory = ""
    tail = _RUN_DIR.search(text)
    if tail is not None:
        directory = _unquote(tail.group(1))
        text = text[: tail.start()].strip()
    if not _is_quoted(text):
        return bad('run needs the command in quotes, like run "git status"')
    command = _unquote(text)
    if not command.strip():
        return bad("run needs a command")
    if len(command) > MAX_RUN_CHARS:
        return bad(f"run takes at most {MAX_RUN_CHARS} characters")
    args: dict[str, Any] = {"command": command}
    if directory:
        if len(directory) > MAX_PATH_CHARS:
            return bad(f"a directory path takes at most {MAX_PATH_CHARS} characters")
        args["dir"] = directory
    return Command("run", args, raw, index)


# The verbs a provider carries out instead of the client. A line here never reaches
# the screen: it is a request to a program, and the program answers with what it did.
API_VERBS = frozenset({"sheet", "doc"})


def _sheet_line(rest: str, raw: str, index: int, bad: Callable[[str], Rejected]) -> Parsed:
    """`sheet append "URL" "A2" "one\\ttwo"`: a row into a spreadsheet, by request.

    Three strings, because each is a different thing: which sheet, where the row starts,
    and the row itself with tabs between the cells. The cell is required and never
    guessed - a row written at a guessed cell lands on top of somebody's data.
    """
    text = rest.strip()
    operation, _, tail = text.partition(" ")
    if operation.lower() != "append":
        return bad("sheet needs append")
    first = _split_quoted(tail)
    if first is None:
        return bad('sheet append needs the sheet address in quotes')
    url, rest2 = first
    second = _split_quoted(rest2)
    if second is None:
        return bad('sheet append needs the cell to start at, in quotes, like "A2"')
    cell, rest3 = second
    if not _is_quoted(rest3):
        return bad('sheet append needs the row in quotes, with tabs between cells')
    body = _unquote(rest3)
    address = _unquote(url)
    if not address.lower().startswith(("http://", "https://")):
        return bad("sheet append needs an http or https address")
    if len(body) > MAX_WRITE_CHARS:
        return bad(f"a row takes at most {MAX_WRITE_CHARS} characters")
    args = {"op": "append", "url": address, "cell": _unquote(cell), "text": body}
    return Command("sheet", args, raw, index)


def _doc_line(rest: str, raw: str, index: int, bad: Callable[[str], Rejected]) -> Parsed:
    """`doc append "URL" "text"`: text added to a document, by request.

    Two strings, because they are two different things: which document, and what to add
    to the end of it. Appending rather than replacing, because a provider that wrote
    over a document would destroy work it never read.
    """
    text = rest.strip()
    operation, _, tail = text.partition(" ")
    if operation.lower() != "append":
        return bad("doc needs append")
    first = _split_quoted(tail)
    if first is None:
        return bad('doc append needs the document address in quotes')
    url, rest2 = first
    if not _is_quoted(rest2):
        return bad('doc append needs the text to add, in quotes')
    body = _unquote(rest2)
    address = _unquote(url)
    if not address.lower().startswith(("http://", "https://")):
        return bad("doc append needs an http or https address")
    if not body.strip():
        return bad("doc append needs some text to add")
    if len(body) > MAX_WRITE_CHARS:
        return bad(f"doc append takes at most {MAX_WRITE_CHARS} characters")
    return Command("doc", {"op": "append", "url": address, "text": body}, raw, index)


def _clipboard_line(rest: str, raw: str, index: int, bad: Callable[[str], Rejected]) -> Parsed:
    """`clipboard read`, or `clipboard write "text"`.

    The clipboard is how one app's answer reaches another app's box: a generated prompt
    copied out of a page and pasted into an editor is a paste, not a typing job, and a
    long answer typed character by character is slow and lossy. Reading it is how a
    check can see what a copy actually put there.
    """
    text = rest.strip()
    operation, _, argument = text.partition(" ")
    operation = operation.lower()
    if operation == "read":
        if argument.strip():
            return bad("clipboard read takes nothing after it")
        return Command("clipboard", {"op": "read"}, raw, index)
    if operation == "write":
        if not _is_quoted(argument.strip()):
            return bad('clipboard write needs the text in quotes, like clipboard write "hello"')
        body = _unquote(argument.strip())
        if len(body) > MAX_WRITE_CHARS:
            return bad(f"clipboard write takes at most {MAX_WRITE_CHARS} characters")
        return Command("clipboard", {"op": "write", "text": body}, raw, index)
    return bad("clipboard needs read or write")


def _file_line(verb: str, rest: str, raw: str, index: int, bad: Callable[[str], Rejected]) -> Parsed:
    """`read "path"` and `write "path" "text"`.

    The filesystem, not the screen: reading a file to know what is in it is cheaper and
    more exact than scrolling an editor, and writing one is how a generated patch
    lands. Both name a path, which is a thing the grammar can check, and neither goes
    through the pointer at all.
    """
    split = _split_quoted(rest)
    if split is None:
        return bad(f'{verb} needs a path in quotes, like {verb} "C:\\work\\notes.txt"')
    head, tail = split
    path = _unquote(head)
    if not path.strip():
        return bad(f"{verb} needs a path")
    if len(path) > MAX_PATH_CHARS:
        return bad(f"a path takes at most {MAX_PATH_CHARS} characters")
    if verb == "read":
        if tail:
            return bad("read takes one path and nothing after it")
        return Command("read", {"path": path}, raw, index)
    if not tail or not _is_quoted(tail):
        return bad('write needs the text in quotes after the path, like write "notes.txt" "hello"')
    text = _unquote(tail)
    if len(text) > MAX_WRITE_CHARS:
        return bad(f"write takes at most {MAX_WRITE_CHARS} characters")
    return Command("write", {"path": path, "text": text}, raw, index)


def _drag_line(
    tokens: list[str],
    raw: str,
    index: int,
    bad: Callable[[str], Rejected],
    in_bounds: Callable[[int, int], bool],
) -> Parsed:
    """A drag is a path: two ends, or more points for a stroke or a slider.

    The two-point form is the one every planner writes and it keeps its meaning. More
    points are a stroke - a freehand line on a canvas, a selection round a corner, a
    slider walked rather than jumped - and every point has to be on the screenshot,
    because a point off the picture is not somewhere the pointer can go.
    """
    if len(tokens) < 4 or len(tokens) % 2:
        return bad("drag needs X1 Y1 X2 Y2")
    if len(tokens) > 2 * MAX_DRAG_POINTS:
        return bad(f"drag takes at most {MAX_DRAG_POINTS} points")
    values = _nums(tokens, len(tokens))
    if values is None:
        return bad("drag needs X1 Y1 X2 Y2 as whole numbers")
    # Lists, not tuples: this is the shape the corpus records and the shape the
    # client receives, so one parse is comparable with the other.
    points = [[values[at], values[at + 1]] for at in range(0, len(values), 2)]
    for x, y in points:
        if not in_bounds(x, y):
            return bad("drag point outside screenshot")
    args: dict[str, Any] = {
        "x1": points[0][0],
        "y1": points[0][1],
        "x2": points[1][0],
        "y2": points[1][1],
    }
    # The path travels with the ends only when there is one, so a two-point drag is
    # exactly the command it has always been and everything that reads x1..y2 keeps
    # working; a stroke is one line and not four that each land somewhere else.
    if len(points) > 2:
        args["points"] = points
    return Command("drag", args, raw, index)


def _point_verb_line(
    verb: str,
    verb_raw: str,
    verb_word: str,
    rest: str,
    tokens: list[str],
    raw: str,
    index: int,
    bad: Callable[[str], Rejected],
    in_bounds: Callable[[int, int], bool],
) -> Parsed | None:
    """A verb that takes one point: move, double and click.

    Click is the only one with anything after the two numbers - a button and a repeat count -
    and it is also the only one whose label is stripped first, because `click "Send"` names
    an element rather than a place. The rest read the point and stop.
    """
    if verb == "click":
        tokens = [token for token in re.split(r"[\s,]+", _CLICK_LABEL.sub(" ", rest)) if token]
    xy = _nums(tokens, 2)
    if xy is None:
        return _point_argument_refusal(verb, verb_word, tokens, bad)
    if not in_bounds(*xy):
        return bad(f"point {xy[0]},{xy[1]} outside screenshot")
    if verb != "click":
        return Command(verb, {"x": xy[0], "y": xy[1]}, raw, index)
    # A right click is spelled as a verb, so the button starts from the verb and only a word
    # after the point can change it. A repeat is written x2 or x3; the bound is kept even
    # though the pattern cannot produce a number outside it.
    button = "right" if verb_raw in {"rightclick", "right_click"} else "left"
    count = 1
    for extra in tokens[2:]:
        word = extra.lower()
        if word in MOUSE_BUTTONS:
            button = word
        elif re.fullmatch(r"x[1-3]", word):
            count = int(word[1:])
        else:
            return bad(f"unknown click option {extra!r}")
    if not 1 <= count <= 3:
        return bad("click count must be 1-3")
    return Command("click", {"x": xy[0], "y": xy[1], "button": button, "count": count}, raw, index)


def _point_at_line(
    rest: str, raw: str, index: int, bad: Callable[[str], Rejected], in_bounds: Callable[[int, int], bool]
) -> Parsed:
    """Guide mode's `point X Y ["label"]`: show a place rather than press it.

    The label is optional and quoted, and the two numbers are read as a point rather than as
    text, which is why this is not one of the string verbs even though `point "..."` is.
    """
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


def _command_shaped(line: str) -> bool:
    """Whether a line with an unknown first word is an attempt to act.

    Numbers, a quoted string, an element id or a single word all say "command";
    a sentence does not, and stays prose.
    """
    if " " not in line.strip():
        return True
    # A number, a quote or an element id anywhere in the line is the shape of an attempt;
    # a sentence of plain words is not.
    return any(char.isdigit() or char in "\"'" or char == "#" for char in line)


def _refuser(raw: str, index: int) -> Callable[[str], Rejected]:
    """The way every refusal inside one line is built: same line, same position."""

    def refuse(reason: str) -> Rejected:
        return Rejected(raw=raw, reason=reason, index=index)

    return refuse


def _inside(width: int | None, height: int | None) -> Callable[[int, int], bool]:
    """Whether a point is on the screen, as far as this call knows the screen.

    With no frame size, all that can be said is that a point is not negative: a model that
    writes a coordinate before the first frame arrives is not wrong yet.
    """
    if width is None or height is None:
        return lambda x, y: x >= 0 and y >= 0
    return lambda x, y: 0 <= x < width and 0 <= y < height


def _unknown_verb(text: str, as_written: str, index: int) -> Parsed | None:
    """A first word that is not a verb: the model talking, or an attempt with a word we lack.

    A sentence is dropped, because refusing every sentence would fill the log with errors
    nobody can act on. A line shaped like a command - a number, a quote, an element id, or a
    single word - is an attempt, and it is refused by name with the verbs we do have, so the
    model can try again instead of the line vanishing.
    """
    if not _command_shaped(text):
        return None
    known = ", ".join(sorted(VERBS))
    return Rejected(raw=text, reason=f"unknown verb {as_written!r}; the verbs are: {known}", index=index)


def _press_line(rest: str, tokens: list[str], raw: str, index: int, bad: Callable[[str], Rejected]) -> Parsed:
    """`press KEY`, or `press KEY+KEY` with the plus written either with or without spaces."""
    if not tokens:
        return bad("press needs KEY[+KEY]")
    combo = parse_combo(rest.replace(" ", "")) if "+" in rest else parse_combo(tokens[0])
    if combo is None:
        return bad(f"unknown key in {rest!r}")
    return Command("press", {"keys": combo}, raw, index)


def _wait_line(
    rest: str, tokens: list[str], raw: str, index: int, bad: Callable[[str], Rejected]
) -> Parsed:
    """`wait MS`, or a wait for the screen to reach a state.

    A sleep is a guess at how long something takes, and a guess is how a line lands on
    a screen that has not finished loading. The three conditions are the answer to the
    guess: a window that has not appeared, text that has not arrived, and a control
    that is still greyed out. All three are checked by the client, which is the only
    thing that can see the screen.
    """
    if not tokens:
        return bad("wait needs MS, window TEXT, text TEXT or enabled #N")
    head = tokens[0].lower()
    after = rest.strip()[len(tokens[0]) :].strip()
    if head in {"window", "text"}:
        needle = _unquote(after)
        if not needle.strip():
            return bad(f"wait {head} needs what to wait for, in quotes")
        if len(needle) > MAX_OPEN_CHARS:
            return bad(f"wait {head} takes at most {MAX_OPEN_CHARS} characters")
        return Command("wait", {"kind": head, "text": needle, "ms": WAIT_FOR_MS}, raw, index)
    if head == "enabled":
        match = re.fullmatch(r"#(\d+)", after.strip())
        if match is None:
            return bad("wait enabled needs #N, the number of a control in the list")
        return Command("wait", {"kind": "enabled", "n": int(match.group(1)), "ms": WAIT_FOR_MS}, raw, index)
    values = _nums(tokens, 1)
    if values is None:
        return bad("wait needs MS, window TEXT, text TEXT or enabled #N")
    if not 0 <= values[0] <= MAX_WAIT_MS:
        return bad(f"wait must be 0-{MAX_WAIT_MS} ms")
    return Command("wait", {"ms": values[0]}, raw, index)


def parse_line(
    line: str, *, width: int | None = None, height: int | None = None, index: int = 0, elements: Any = None
) -> Parsed | None:
    """Read one line. None for blank lines and prose, Rejected for a bad command."""
    text = _clean(line)
    if not text or text.startswith("#") or text.startswith("//"):
        return None
    opening = re.match(r"([A-Za-z_]+)\b(.*)$", text)
    if opening is None:
        return None
    written = opening.group(1)
    as_written = written.lower()
    rest = opening.group(2).strip()
    # `write` is two verbs in one word: a model that writes "write hello" means type it,
    # and a plan that writes `write "notes.txt" "hello"` means put that in a file. The
    # second is told apart by its shape - a quoted path followed by a quoted body - and
    # only that shape reaches the file verb.
    if as_written == "write" and _two_quoted_strings(rest):
        verb = "write"
    else:
        verb = VERB_ALIASES.get(as_written, as_written)
    if verb not in VERBS:
        return _unknown_verb(text, as_written, index)

    raw = text
    bad = _refuser(raw, index)
    in_bounds = _inside(width, height)

    if verb == "ink":
        ink = _ink_shape(written, rest, bad)
        if isinstance(ink, Rejected):
            return ink
        if ink is None:
            return None
        verb, rest = ink

    # `press #N` and its family name an element instead of a place, and so does any verb
    # followed by an id, which is why this comes before the coordinate verbs.
    if verb == "focus" or (verb in {"press", "click", "type", "point"} and rest.startswith("#")):
        return _element_line(verb, as_written, written, rest, raw, index, elements)

    if verb == "point" and re.match(_NUMBER, rest):
        return _point_at_line(rest, raw, index, bad, in_bounds)

    if verb in INK_VERBS:
        drawn: Parsed | None = draw.parse(verb, written, rest, raw, index, in_bounds, (width, height), elements, Command)
        return drawn

    if verb in STRING_VERBS:
        return _string_verb_line(verb, written, rest, raw, index, bad)

    tokens = [token for token in re.split(r"[\s,]+", rest) if token]

    if verb in {"move", "double", "click"}:
        return _point_verb_line(verb, as_written, written, rest, tokens, raw, index, bad, in_bounds)

    if verb == "drag":
        return _drag_line(tokens, raw, index, bad, in_bounds)

    if verb in _FOUR_NUMBER_VERBS:
        return _four_number_line(verb, tokens, raw, index, bad, in_bounds)

    if verb == "press":
        return _press_line(rest, tokens, raw, index, bad)

    if verb in {"hold", "release"}:
        return _hold_line(verb, tokens, raw, index, bad)

    if verb == "wait":
        return _wait_line(rest, tokens, raw, index, bad)

    if verb == "task":
        return _task_line(rest, raw, index, bad)

    if verb == "run":
        return _run_line(rest, raw, index, bad)

    if verb in {"read", "write"}:
        return _file_line(verb, rest, raw, index, bad)

    if verb == "clipboard":
        return _clipboard_line(rest, raw, index, bad)

    if verb == "sheet":
        return _sheet_line(rest, raw, index, bad)

    if verb == "doc":
        return _doc_line(rest, raw, index, bad)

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


# How each verb's line is written back out, as the arguments it reads. The table is keyed by
# the verb that appears in the line, which is why move and double share a shape but not an
# entry: the word in front is the verb's own. A verb that is not here keeps the line the
# model wrote, which is the safest thing to show back when this does not know the shape.
_FORMATTERS: dict[str, Callable[[str, dict[str, Any]], str]] = {
    "move": lambda verb, a: f"{verb} {a['x']} {a['y']}",
    "double": lambda verb, a: f"{verb} {a['x']} {a['y']}",
    "click": lambda verb, a: f"click {a['x']} {a['y']} {a['button']}"
    + (f" x{a['count']}" if a["count"] > 1 else ""),
    "run": lambda verb, a: f"run {quote(a['command'])}" + (f" in {quote(a['dir'])}" if a.get("dir") else ""),
    "read": lambda verb, a: f"read {quote(a['path'])}",
    "write": lambda verb, a: f"write {quote(a['path'])} {quote(a['text'])}",
    "clipboard": lambda verb, a: "clipboard read" if a.get("op") == "read" else f"clipboard write {quote(a['text'])}",
    "sheet": lambda verb, a: f"sheet append {quote(a['url'])} {quote(a['cell'])} {quote(a['text'])}",
    "doc": lambda verb, a: f"doc append {quote(a['url'])} {quote(a['text'])}",
    "drag": lambda verb, a: "drag "
    + " ".join(f"{x} {y}" for x, y in (a.get("points") or [(a["x1"], a["y1"]), (a["x2"], a["y2"])])),
    "scroll": lambda verb, a: f"scroll {a['x']} {a['y']} {a['dx']} {a['dy']}",
    "inspect": lambda verb, a: f"inspect {a['x']} {a['y']} {a['w']} {a['h']}",
    "highlight": lambda verb, a: f"highlight {a['x']} {a['y']} {a['w']} {a['h']}",
    "copy": lambda verb, a: f"copy {a['x']} {a['y']} {a['w']} {a['h']}",
    "point_at": lambda verb, a: f"point {a['x']} {a['y']}"
    + (f" {quote(a['label'])}" if a.get("label") else ""),
    "circle": lambda verb, a: f"circle {a['x']} {a['y']} {a['r']}",
    "arrow": lambda verb, a: f"arrow {a['x1']} {a['y1']} {a['x2']} {a['y2']}",
}


def format_command(cmd: Command) -> str:
    """The canonical line for a command whose coordinates changed."""
    if cmd.verb in draw.ALL_DRAW_VERBS:
        return draw.format_line(cmd)
    formatter = _FORMATTERS.get(cmd.verb)
    return formatter(cmd.verb, cmd.args) if formatter is not None else cmd.raw


def _grid_points(args: dict[str, Any], width: int, height: int) -> dict[str, Any]:
    """Every point in a command's arguments, converted from the grid to frame pixels.

    A command carries at most two points and they are spelled the same way each time, so the
    three spellings are the whole list: where a point is, and the two ends of a drag or an
    arrow.
    """
    for key_x, key_y in (("x", "y"), ("x1", "y1"), ("x2", "y2")):
        if key_x in args:
            args[key_x] = grid_to_px(args[key_x], width)
            args[key_y] = grid_to_px(args[key_y], height)
    if isinstance(args.get("points"), list):
        # A path is every point in it, or the ends would be in pixels and the middle
        # of the stroke still on the grid.
        args["points"] = [
            [grid_to_px(point[0], width), grid_to_px(point[1], height)] for point in args["points"]
        ]
    return args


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
    args = _grid_points(dict(cmd.args), width, height)
    if cmd.verb in RECT_VERBS:
        args["w"], args["h"] = grid_len_to_px(args["w"], width), grid_len_to_px(args["h"], height)
    if cmd.verb == "circle":
        # A circle has one number and the grid stretches the axes differently, so its radius
        # scales by the mean of the two sides rather than by either one of them.
        args["r"] = grid_len_to_px(args["r"], round((width + height) / 2))
    converted = Command(cmd.verb, args, cmd.raw, cmd.index, source=cmd.raw)
    converted.raw = format_command(converted)
    return converted


# ---------------------------------------------------------------- streamed text
@dataclass
class LineParser:
    """The reader that takes the answer as it arrives, one line at a time.

    A line is a command the moment its newline lands, which is what lets the brain act while
    the model is still writing. Whatever follows the last newline is held back until `flush`,
    so half a line is never run. Prose is kept aside rather than thrown away, because a
    caller may want to know how much of the answer was not a command.
    """

    width: int | None = None
    height: int | None = None
    buffer: str = ""
    count: int = 0
    in_fence: bool = False
    prose: list[str] = field(default_factory=list)
    space: str = PIXELS
    elements: Any = None  # the element table the model was shown this turn

    def __post_init__(self) -> None:
        if self.space not in COORDINATE_SPACES:
            raise ValueError(f"unknown coordinate space {self.space!r}; use one of {COORDINATE_SPACES}")
        if self.space == NORM1000 and not (
            self.width and self.height and self.width > 0 and self.height > 0
        ):
            # A grid point cannot be converted without the frame it is a grid over, and an
            # unconverted one would reach the client looking like a pixel.
            raise ValueError(
                f"{NORM1000} needs the frame width and height, got {self.width}x{self.height}"
            )

    def feed(self, chunk: str) -> list[Parsed]:
        """Take the next piece of the answer, and answer with every line it completed."""
        self.buffer += chunk
        done: list[Parsed] = []
        while "\n" in self.buffer:
            line, self.buffer = self.buffer.split("\n", 1)
            done.extend(self._line(line))
        return done

    def flush(self) -> list[Parsed]:
        """End the answer: read whatever is left, if it is not blank."""
        line, self.buffer = self.buffer, ""
        if not line.strip():
            return []
        return self._line(line)

    def _unfence(self, stripped: str) -> str | None:
        """What a fence marker leaves to read, or None when the marker is only a marker.

        A fence is a language tag, which is skipped, or a command written with backticks
        round it, which is read. The toggle is what stops a fenced block being run twice.
        """
        self.in_fence = not self.in_fence
        inside = stripped.lstrip("`").strip()
        if not inside:
            return None
        if re.fullmatch(r"[A-Za-z0-9_-]+", inside) and inside.lower() not in VERBS:
            return None
        return inside

    def _read(self, line: str) -> Parsed | None:
        """One line, read on the scale this parser was told to expect.

        A grid line is read against the grid - 1000 is inside a 1000 grid - and converted
        only afterwards, so a line is accepted or refused on the scale the model wrote it on
        rather than on the frame's.
        """
        if self.space != NORM1000:
            return parse_line(
                line, width=self.width, height=self.height, index=self.count, elements=self.elements
            )
        parsed = parse_line(
            line, width=GRID + 1, height=GRID + 1, index=self.count, elements=self.elements
        )
        if isinstance(parsed, Command):
            return grid_to_frame(parsed, self.width or 0, self.height or 0)
        return parsed

    def _line(self, line: str) -> list[Parsed]:
        """One line of the answer: a fence marker, a command, a refusal, or prose."""
        stripped = line.strip()
        if stripped.startswith("```"):
            unfenced = self._unfence(stripped)
            if unfenced is None:
                return []
            line = unfenced
        parsed = self._read(line)
        if parsed is None:
            if stripped:
                self.prose.append(stripped)
            return []
        self.count += 1
        return [parsed]


class EmptyModelContent(RuntimeError):
    """The model returned empty content (e.g. burned tokens in thinking)."""


def require_non_empty_content(text: str, *, provider: str = "") -> str:
    """Fail loudly on empty or whitespace-only model output instead of emitting a no-op plan."""
    if not (text or "").strip():
        who = f" ({provider})" if provider else ""
        raise EmptyModelContent(
            f"model returned empty content{who}; refusing to execute an empty plan"
        )
    return text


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
