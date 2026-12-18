"""The lines the brain sends, read as commands.

The brain writes most lines the way the model did - `click 10, 20`,
`hotkey ctrl+t`, `type hello` - so this reads all of those, plus the element
forms (`press #N`, `type #N "text"`, `focus #N`) and the drawing lines. The
grammar is the one in the vendored protocol document; this is our own
reader of it, written from the behaviour, and it refuses anything it cannot
carry out instead of guessing.

A `Line` says what the line asks for (`verb`, `args`) and what kind of thing it
is (`lane`), which is all the dispatcher needs to pick who carries it out.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# A line the brain sent that we will not carry out, with the words to send back.
class BadLine(ValueError):
    """The line cannot be read as a command."""

    def __init__(self, words: str, code: str = "bad_command") -> None:
        super().__init__(words)
        self.words = words
        self.code = code


# What kind of work the line asks for. The dispatcher routes on this and nothing
# else, so a verb only has to be classified once.
LANES = {
    # pointer and keyboard: these post input
    "move": "input",
    "click": "input",
    "double": "input",
    "drag": "input",
    "scroll": "input",
    "type": "input",
    "press": "input",
    "hold": "input",
    "release": "input",
    # an app or a folder, brought forward by name: acts, posts nothing
    "open": "app",
    # a control in the element table, not a point on the screen
    "press #": "element",
    "type #": "element",
    "focus #": "element",
    "focus": "element",
    # time passing, nothing posted
    "wait": "wait",
    # the filesystem and the shell: no pointer, no window, and nothing the screen
    # can be read back from, so they are their own lane
    "run": "file",
    "read": "file",
    "write": "file",
    "clipboard": "file",
    # nothing to do at all: the brain says these to itself
    "say": "silent",
    "inspect": "silent",
    "done": "silent",
    "note": "silent",
    "task": "silent",
    "point": "silent",
    "finish": "silent",
}

# Verbs the brain may write differently from the way we name them.
ALIASES = {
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
    "write": "type",
    "finish": "done",
}

# Drawing on the screen. Ours has no drawing layer yet and does not offer the
# `draw` capability, so the brain sends none of these; they are named here so
# that one arriving is refused as drawing rather than as an unknown word.
DRAW = frozenset(
    {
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
        "clear",
        "answer",
    }
)

MAX_TYPE_CHARS = 2_000
MAX_OPEN_CHARS = 200
MAX_WAIT_MS = 10_000
# A wait for something to appear is not the same thing as a sleep. It has its own
# ceiling because it is spent looking at the screen rather than doing nothing, and
# the longest any of them will hold a turn is twenty seconds.
WAIT_FOR_MS = 10_000
MAX_WAIT_FOR_MS = 20_000
# A drag is a path, not just two ends: a slider, a selection and a freehand stroke
# are all the same verb with more points in it. Sixteen is well past the longest
# stroke a model writes and far short of a flood of events.
MAX_DRAG_POINTS = 8
# What a command line, a path and a file's contents may be. Bounded here as well as in
# the brain, because a client is handed lines by a program it does not control.
MAX_RUN_CHARS = 1_000
MAX_PATH_CHARS = 1_000
MAX_WRITE_CHARS = 20_000
MAX_ELEMENT = 100_000
INT_MIN, INT_MAX = -(2**31), 2**31 - 1


@dataclass(frozen=True)
class Line:
    """One command, read."""

    verb: str
    lane: str
    args: dict[str, Any] = field(default_factory=dict)
    text: str = ""

    @property
    def element(self) -> int | None:
        """The `#N` this line acts on, when it acts on one."""
        return self.args.get("n") if self.lane == "element" else None

    def describe(self) -> str:
        """The line as the person would read it, for a dry run or a report."""
        return self.text


def _words(rest: str) -> list[str]:
    """Arguments: separated by spaces or commas, either is fine."""
    out: list[str] = []
    piece = ""
    for char in rest:
        if char.isspace() or char == ",":
            if piece:
                out.append(piece)
                piece = ""
            continue
        piece += char
    if piece:
        out.append(piece)
    return out


def _number(tokens: list[str], at: int, *, coordinate: bool = True) -> int:
    if at >= len(tokens):
        raise BadLine("a number is missing from the line")
    token = tokens[at]
    body = token[1:] if token.startswith("-") else token
    whole, _, part = body.partition(".")
    if not body or not whole.isdigit() or (part and not part.isdigit()):
        raise BadLine(f"{token!r} is not a number")
    if coordinate and part and abs(float(token)) < 1:
        # 0.42 0.37 is how a model writes a normalized position, and rounding it is a
        # click in the corner with nothing said. A whole 0 is a real corner click and is
        # still allowed; a decimal below 1 is refused, because the two cases cannot be
        # told apart once the number is rounded.
        raise BadLine(f"{token!r} looks like a normalized coordinate; give a pixel position")
    value = round(float(token))
    if not INT_MIN <= value <= INT_MAX:
        raise BadLine(f"{token} is out of range")
    return int(value)


def _quoted(text: str) -> str:
    """The text of a line: quoted with `"` or `'`, or as written.

    An escape we do not know stays as it was typed, so what the client sends on
    is what the brain checked.
    """
    text = text.strip()
    if not text or text[0] not in "\"'":
        return text
    quote = text[0]
    out: list[str] = []
    index = 1
    escaped = False
    closed = False
    while index < len(text):
        char = text[index]
        if escaped:
            if char == "n":
                out.append("\n")
            elif char == "t":
                out.append("\t")
            elif char in ('"', "'", "\\"):
                out.append(char)
            else:
                out.extend(["\\", char])
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == quote:
            closed = True
            break
        else:
            out.append(char)
        index += 1
    if not closed:
        raise BadLine("the quoted text is not closed")
    return "".join(out)


def _combo(rest: str) -> list[str]:
    """`ctrl+t`, `cmd + shift + t`, `cmd++`: the keys of one press."""
    compact = "".join(rest.split()).lower()
    if not compact:
        raise BadLine("press needs a key")
    if "+" not in compact:
        return [compact]
    keys = compact.split("+")
    if compact.endswith("++"):
        keys = keys[:-2] + ["+"]
    if any(not key for key in keys):
        raise BadLine("a key in the combination is empty")
    return keys


def _element(rest: str) -> tuple[int, str]:
    """`#N` and whatever follows it."""
    if not rest.startswith("#"):
        raise BadLine("an element line needs #N")
    digits = rest[1:]
    end = 0
    while end < len(digits) and digits[end].isdigit():
        end += 1
    number, tail = digits[:end], digits[end:]
    if not number:
        raise BadLine("the element number is missing")
    value = int(number)
    if not 1 <= value <= MAX_ELEMENT:
        raise BadLine(f"element {value} is out of range")
    if tail and (tail[0].isalnum() or tail[0] == "_"):
        raise BadLine("the element number runs into a word")
    return value, tail.strip()


def _typed(text: str) -> str:
    if not text:
        raise BadLine("type needs text")
    if len(text) > MAX_TYPE_CHARS:
        raise BadLine(f"type takes at most {MAX_TYPE_CHARS} characters")
    return text


def _open_target(rest: str) -> str:
    target = _quoted(rest)
    if not target.strip():
        raise BadLine("open needs an app or folder name")
    if len(target) > MAX_OPEN_CHARS:
        raise BadLine(f"open takes at most {MAX_OPEN_CHARS} characters")
    if any(ord(char) < 32 for char in target):
        raise BadLine("open got control characters")
    return target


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
    return split is not None and split[1][:1] in ("\"", "'")


def _run(rest: str, text: str) -> Line:
    """`run "command" [in "directory"]`."""
    body = rest.strip()
    if not body:
        raise BadLine('run needs a command in quotes, like run "git status"')
    directory = ""
    tail = _RUN_DIR.search(body)
    if tail is not None:
        directory = _quoted(tail.group(1))
        body = body[: tail.start()].strip()
    if not body or body[0] not in "\"'":
        raise BadLine('run needs the command in quotes, like run "git status"')
    command = _quoted(body)
    if not command.strip():
        raise BadLine("run needs a command")
    if len(command) > MAX_RUN_CHARS:
        raise BadLine(f"run takes at most {MAX_RUN_CHARS} characters")
    args: dict[str, Any] = {"command": command}
    if directory:
        if len(directory) > MAX_PATH_CHARS:
            raise BadLine(f"a directory path takes at most {MAX_PATH_CHARS} characters")
        args["dir"] = directory
    return Line("run", "file", args, text)


def _file(verb: str, rest: str, text: str) -> Line:
    """`read "path"` and `write "path" "text"`."""
    split = _split_quoted(rest)
    if split is None:
        raise BadLine(f'{verb} needs a path in quotes, like {verb} "C:\\work\\notes.txt"')
    head, tail = split
    path = _quoted(head)
    if not path.strip():
        raise BadLine(f"{verb} needs a path")
    if len(path) > MAX_PATH_CHARS:
        raise BadLine(f"a path takes at most {MAX_PATH_CHARS} characters")
    if verb == "read":
        if tail:
            raise BadLine("read takes one path and nothing after it")
        return Line("read", "file", {"path": path}, text)
    if not tail or tail[0] not in "\"'":
        raise BadLine('write needs the text in quotes after the path, like write "notes.txt" "hello"')
    body = _quoted(tail)
    if len(body) > MAX_WRITE_CHARS:
        raise BadLine(f"write takes at most {MAX_WRITE_CHARS} characters")
    return Line("write", "file", {"path": path, "text": body}, text)


def _clipboard(rest: str, text: str) -> Line:
    """`clipboard read`, or `clipboard write "text"`."""
    operation, _, argument = rest.strip().partition(" ")
    operation = operation.lower()
    if operation == "read":
        if argument.strip():
            raise BadLine("clipboard read takes nothing after it")
        return Line("clipboard", "file", {"op": "read"}, text)
    if operation == "write":
        body = argument.strip()
        if not body or body[0] not in "\"'":
            raise BadLine('clipboard write needs the text in quotes, like clipboard write "hello"')
        written = _quoted(body)
        if len(written) > MAX_WRITE_CHARS:
            raise BadLine(f"clipboard write takes at most {MAX_WRITE_CHARS} characters")
        return Line("clipboard", "file", {"op": "write", "text": written}, text)
    raise BadLine("clipboard needs read or write")


def parse(line: str) -> Line:
    """Read one line. Raises `BadLine` with words worth sending back."""
    text = str(line).strip()
    if not text:
        raise BadLine("the line is empty")
    head = ""
    index = 0
    while index < len(text) and (text[index].isalpha() or text[index] == "_"):
        head += text[index]
        index += 1
    rest = text[index:]
    if rest[:1].isalnum() or rest[:1] == "_":
        raise BadLine(f"{text.split()[0]!r} is not a word I know")
    raw_verb = head.lower()
    # `write` is two verbs in one word: "write hello" means type it, and
    # `write "notes.txt" "hello"` means put that in a file. The second is told apart by
    # its shape - a quoted path followed by a quoted body - and only that reaches the
    # file verb, so the alias a model relies on keeps working.
    if raw_verb == "write" and _two_quoted_strings(rest):
        return _file("write", rest, text)
    verb = ALIASES.get(raw_verb, raw_verb)
    rest = rest.strip()

    if verb in DRAW:
        return Line(verb=verb, lane="draw", args={"raw": rest}, text=text)
    if not verb:
        raise BadLine("the line does not start with a verb")

    # An element line: `press #N`, `type #N "text"`, `focus #N`.
    if rest.startswith("#") and verb in ("press", "type", "click", "focus"):
        number, tail = _element(rest)
        if verb == "type":
            # The brain always quotes the text of an element line. Unquoted, we
            # would be typing something the brain did not check.
            if not tail or tail[0] not in "\"'":
                raise BadLine("type #N needs quoted text")
            return Line(verb="type #", lane="element", args={"n": number, "text": _typed(_quoted(tail))}, text=text)
        if verb == "focus":
            if tail:
                raise BadLine("focus #N takes nothing after the number")
            return Line(verb="focus #", lane="element", args={"n": number}, text=text)
        if verb == "press":
            if tail:
                raise BadLine("press #N takes nothing after the number")
            return Line(verb="press #", lane="element", args={"n": number}, text=text)
        raise BadLine("click #N is not a line the brain sends")

    if verb == "move":
        tokens = _words(rest)
        return Line(verb, "input", {"x": _number(tokens, 0), "y": _number(tokens, 1)}, text)
    if verb in ("click", "double"):
        # A quoted label names the control and changes nothing: the numbers decide.
        tokens = _words(re.sub(r'"[^"]*"|\'[^\']*\'', " ", rest))
        args: dict[str, Any] = {"x": _number(tokens, 0), "y": _number(tokens, 1)}
        # A right click is written as a verb as often as it is written as an option:
        # `rightclick 40 50` means the same as `click 40 50 right`, and reading only
        # the option made the first spelling a left click with nothing said.
        default_button = "right" if raw_verb in ("rightclick", "right_click") else "left"
        if verb == "double":
            args["button"] = default_button
            for token in tokens[2:]:
                lower = token.lower()
                if lower in ("left", "right", "middle"):
                    args["button"] = lower
                else:
                    raise BadLine(f"unknown double-click option {token!r}")
            return Line(verb, "input", args, text)
        args["button"] = default_button
        args["count"] = 1
        for token in tokens[2:]:
            lower = token.lower()
            if lower in ("left", "right", "middle"):
                args["button"] = lower
            elif lower in ("x1", "x2", "x3"):
                args["count"] = int(lower[1])
            else:
                raise BadLine(f"unknown click option {token!r}")
        return Line(verb, "input", args, text)
    if verb == "drag":
        tokens = _words(rest)
        if len(tokens) < 4 or len(tokens) % 2:
            raise BadLine("drag needs at least X1 Y1 X2 Y2, and a whole number of points")
        if len(tokens) > 2 * MAX_DRAG_POINTS:
            raise BadLine(f"drag takes at most {MAX_DRAG_POINTS} points")
        numbers = [_number(tokens, at) for at in range(len(tokens))]
        # Lists, not tuples: the path travels to the client as JSON, and a reader
        # that compares a parse with a recorded one has to see the same shape.
        points = [[numbers[at], numbers[at + 1]] for at in range(0, len(numbers), 2)]
        args = {
            "x1": points[0][0],
            "y1": points[0][1],
            "x2": points[1][0],
            "y2": points[1][1],
        }
        # A two-point drag keeps the shape it has always had, because everything that
        # reads a drag reads those four numbers. A path adds itself beside them, so a
        # stroke is one line and the readers that only want the ends are unaffected.
        if len(points) > 2:
            args["points"] = points
        return Line(verb, "input", args, text)
    if verb == "scroll":
        tokens = _words(rest)
        return Line(
            verb,
            "input",
            {
                "x": _number(tokens, 0),
                "y": _number(tokens, 1),
                "dx": _number(tokens, 2),
                "dy": _number(tokens, 3),
            },
            text,
        )
    if verb == "type":
        return Line(verb, "input", {"text": _typed(_quoted(rest))}, text)
    if verb == "press":
        return Line(verb, "input", {"keys": _combo(rest)}, text)
    if verb in ("hold", "release"):
        tokens = _words(rest)
        if not tokens:
            raise BadLine(f"{verb} needs a key")
        key = tokens[0].lower()
        if key == "mouse":
            button = tokens[1].lower() if len(tokens) > 1 else "left"
            if button not in ("left", "right", "middle"):
                raise BadLine(f"unknown mouse button {button!r}")
            key = f"mouse_{button}"
        return Line(verb, "input", {"key": key}, text)
    if verb == "wait":
        tokens = _words(rest)
        if not tokens:
            raise BadLine("wait needs milliseconds, a window, some text or an element")
        head_word = tokens[0].lower()
        after = rest.strip()[len(tokens[0]) :].strip()
        # Three things worth waiting for, because guessing at timing is how a line
        # lands on a screen that has not finished loading: a window to appear, some
        # text to appear, and a control to stop being greyed out.
        if head_word == "window":
            needle = _quoted(after)
            if not needle.strip():
                raise BadLine("wait window needs the title to wait for, in quotes")
            return Line(verb, "wait", {"kind": "window", "text": needle, "ms": WAIT_FOR_MS}, text)
        if head_word == "text":
            needle = _quoted(after)
            if not needle.strip():
                raise BadLine("wait text needs the text to wait for, in quotes")
            return Line(verb, "wait", {"kind": "text", "text": needle, "ms": WAIT_FOR_MS}, text)
        if head_word == "enabled":
            number, tail = _element(after)
            if tail:
                raise BadLine("wait enabled #N takes nothing after the number")
            return Line(verb, "wait", {"kind": "enabled", "n": number, "ms": WAIT_FOR_MS}, text)
        if "." in tokens[0]:
            # Milliseconds are whole. `wait 0.5` was rounded to 0, so a person who asked
            # for half a second got no wait at all and nothing said so.
            raise BadLine(f"{tokens[0]!r} is not a whole number of milliseconds")
        ms = _number(tokens, 0, coordinate=False)
        if not 0 <= ms <= MAX_WAIT_MS:
            raise BadLine(f"wait takes 0 to {MAX_WAIT_MS} milliseconds")
        return Line(verb, "wait", {"ms": ms}, text)
    if verb == "open":
        return Line(verb, "app", {"target": _open_target(rest)}, text)
    if verb == "run":
        return _run(rest, text)
    if verb in ("read", "write"):
        return _file(verb, rest, text)
    if verb == "clipboard":
        return _clipboard(rest, text)
    if verb in ("say", "inspect", "done", "note", "task", "point"):
        return Line(verb, "silent", {"raw": rest}, text)
    raise BadLine(f"{verb!r} is not a verb I know")
