"""One command per line, parsed into a typed decision, and gated before it runs.

This is the first piece of our own engine. It replaces one job the vendored parser
does - turn a line of model output into something typed and executable - and it is
written from the grammar's behaviour, not from its code:

    move X Y                       click X Y [left|right|middle] [xN]
    double X Y                     drag X1 Y1 X2 Y2
    scroll X Y DX DY               type "text"
    press KEY[+KEY]                hold KEY / release KEY
    wait MS                        say "short reply"
    done "summary"                 open "App"
    note "..."                     task add "..." / task done ID
    click #N / focus #N / type #N "text"     (act on element N, never on pixels)

Two rules shape it:

* **A line that is not a command is prose, not an error.** Models write sentences;
  the parser keeps them out of the action stream instead of failing the turn.
* **Element-addressed actions are preferred and coordinates are the fallback.** An
  element action carries no pixels, so it survives a window moving, and it is the
  only form that can be verified afterwards.

The safety gate is deliberately small and explicit: destructive shell text typed at
a terminal, a shortcut that deletes permanently or closes without saving, and any
action on a password field. Everything else is allowed and recorded.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping

VERBS = frozenset(
    """
    move click double drag scroll type press hold release wait inspect say done
    task note point focus open copy
    """.split()
)

# Drawing verbs: an overlay mark on the screen, never a click. The overlay is
# capture-excluded, so ink can never appear in our own screenshots.
INK_VERBS = frozenset({"box", "circle", "ellipse", "arrow", "step", "label", "erase", "clear", "answer"})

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
    "goto": "open",
}

# Verbs that act on an element number rather than on pixels.
ELEMENT_VERBS = frozenset({"click", "focus", "type", "double", "point"})

_NUM = r"-?\d+(?:\.\d+)?"
_PREFIX = re.compile(r"^\s*(?:[-*•>]+\s*|\d+[.)]\s+|`+)")
_SMART = str.maketrans({"“": '"', "”": '"', "„": '"', "‘": "'", "’": "'"})

# Text typed at a terminal that destroys something. Not a ban on shells: a ban on
# the handful of lines that cannot be undone.
_DESTRUCTIVE = re.compile(
    r"^\s*(?:sudo\s+)?(?:rm\s+-(?:rf|fr|r)\s+"
    # Everything below `/` was already here. These are the same delete written against the
    # other names a whole tree has: the home directory, this directory, a drive root. Each
    # one is anchored to the target alone, so `rm -rf ./build` and `rm -rf ~/notes` - real
    # deletes with a path after them - are still the person's own ordinary business.
    r"(?:/|~(?:/)?\s*$|\$\{?HOME\}?(?:/)?\s*$|\.(?:/)?\s*$|[a-z]:[\\/]\s*$)"
    r"|mkfs|diskpart|format\s+[a-z]:|del\s+/[fsq]|"
    r"shutdown\s+/s|reg\s+delete|Remove-Item\s+-Recurse\s+-Force\s+[A-Za-z]:\\)",
    re.IGNORECASE,
)
_DESTRUCTIVE_KEYS = frozenset({"shift+delete", "shift+del", "alt+f4", "ctrl+alt+delete"})
_TERMINALS = ("cmd", "powershell", "terminal", "windows terminal", "bash", "wt", "conhost")


@dataclass(frozen=True)
class Decision:
    """A typed command: what to do, to what, with what argument."""

    verb: str
    x: int = 0
    y: int = 0
    x2: int = 0
    y2: int = 0
    dx: int = 0
    dy: int = 0
    button: str = "left"
    count: int = 1
    key: str = ""
    keys: tuple[str, ...] = ()
    text: str = ""
    ms: int = 0
    element: int = 0
    target: str = ""
    raw: str = ""
    # The arguments of a verb this table does not model itself, exactly as the canonical
    # grammar read them. Empty for every verb above, whose fields are named.
    fields: dict[str, Any] = field(default_factory=dict)

    @property
    def on_element(self) -> bool:
        return self.element > 0

    def summary(self) -> str:
        """The line as it will be recorded and shown back."""
        if self.fields:
            # A verb this table does not model: the line is the summary, because the
            # grammar already wrote it in the form the client reads.
            return self.raw
        if self.on_element:
            return f"{self.verb} #{self.element}" + (f' "{self.text}"' if self.text else "")
        if self.verb in ("type", "say", "done", "note", "open"):
            return f'{self.verb} "{self.text or self.target}"'
        if self.verb == "press":
            return f"press {self.key or '+'.join(self.keys)}"
        if self.verb in ("click", "double", "move"):
            out = f"{self.verb} {self.x} {self.y}"
            if self.button != "left":
                out += f" {self.button}"
            if self.count > 1:
                out += f" x{self.count}"
            return out
        if self.verb == "drag":
            return f"drag {self.x} {self.y} {self.x2} {self.y2}"
        if self.verb == "scroll":
            return f"scroll {self.x} {self.y} {self.dx} {self.dy}"
        if self.verb == "wait":
            return f"wait {self.ms}"
        if self.verb == "ink":
            return f"ink {self.target}" + (f' "{self.text}"' if self.text else "")
        return self.raw


@dataclass(frozen=True)
class Refusal:
    """A line that is a command but must not run, with the reason."""

    raw: str
    reason: str

    def summary(self) -> str:
        return f"refused: {self.reason}"


Parsed = Decision | Refusal


@dataclass
class Safety:
    """What the gate refuses, and why. Small on purpose, so it can be read."""

    front_app: str = ""
    password_elements: frozenset[int] = frozenset()
    allow_destructive_keys: bool = False

    def check(self, decision: Decision) -> Refusal | None:
        if decision.on_element and decision.element in self.password_elements:
            return Refusal(decision.raw, "that is a password field, and its contents are never read or typed")
        if decision.verb == "type" and _looks_like_terminal(self.front_app):
            if _DESTRUCTIVE.search(decision.text):
                return Refusal(decision.raw, "that line deletes something that cannot be recovered")
        if decision.verb == "press" and not self.allow_destructive_keys:
            combo = (decision.key or "+".join(decision.keys)).lower().replace(" ", "")
            if combo in _DESTRUCTIVE_KEYS:
                return Refusal(decision.raw, f"{combo} is destructive or discards unsaved work")
        return None


def _looks_like_terminal(app: str) -> bool:
    lowered = (app or "").lower()
    return any(name in lowered for name in _TERMINALS)


def _clean(line: str) -> str:
    text = (line or "").translate(_SMART).strip()
    text = _PREFIX.sub("", text)
    if text.endswith("`"):
        text = text.rstrip("`")
    return text.strip()


def _unquote(text: str) -> str:
    body = text.strip()
    if len(body) >= 2 and body[0] == body[-1] and body[0] in "\"'":
        return body[1:-1]
    return body


def _numbers(text: str) -> list[int] | None:
    """The numbers in a coordinate list, tolerant of commas and brackets."""
    body = text.replace(",", " ")
    body = re.sub(r"[()\[\]]", " ", body)
    found = re.findall(_NUM, body)
    if not found:
        return None
    try:
        return [int(float(value)) for value in found]
    except ValueError:
        return None


# A quoted label names the control a click is aimed at: `click 607 578 "Cancel"`. It
# is a hint for the person reading the trace and changes nothing about where the click
# lands, so it is not "another command on the line" and must not refuse the line.
_LABELS = re.compile(r'"[^"]*"|\'[^\']*\'')


def _leftover_words(rest: str) -> list[str]:
    """Words left after the numbers, a button name and an `xN` count are removed."""
    body = re.sub(r"[()\[\],]", " ", rest)
    # The count is stripped before the numbers, or `x2` would leave a bare `x`.
    body = re.sub(r"\bx\s*\d+\b", " ", body)
    body = re.sub(_NUM, " ", body)
    body = re.sub(r"\b(?:left|right|middle)\b", " ", body, flags=re.IGNORECASE)
    return [word for word in body.split() if any(char.isalpha() for char in word)]


def _element_id(rest: str) -> tuple[int, str]:
    """`#12` and `#12 "text"` -> (12, text)."""
    match = re.match(r"#\s*(\d+)\s*(.*)$", rest.strip())
    if not match:
        return 0, ""
    return int(match.group(1)), match.group(2).strip()


def parse(line: str, *, elements: Mapping[int, Any] | Iterable[int] | None = None) -> Parsed | None:
    """Parse one line. None means prose or blank, which is not a failure."""
    text = _clean(line)
    if not text or text.startswith(("#", "//")):
        return None
    match = re.match(r"([A-Za-z_]+)\b(.*)$", text)
    if not match:
        return None
    written = match.group(1).lower()
    from .commands import _two_quoted_strings

    if written == "write" and not _two_quoted_strings(match.group(2).strip()):
        # `write hello` is the engine's own synonym for `type`, and applying it here -
        # to a line the MODEL wrote - turned "write notes.txt" into the filename typed
        # into whatever field had focus. The mapping belongs to lines the engine
        # composes, not to the model's vocabulary: a file write is a path and the text
        # both in quotes, and anything else that says `write` is not a line this
        # product can carry out as the model means it.
        return Refusal(
            text,
            'write needs the path and the text, both in quotes, like write "notes.txt" "hello"; '
            'to put text into a field, write type "text"',
        )
    verb = written if written == "write" else ALIASES.get(written, written)
    rest = match.group(2).strip()
    if verb == "ink":
        # `ink box ...` takes any drawing verb; the prefix only says "on the overlay".
        inner = re.match(r"([A-Za-z_]+)\b(.*)$", rest)
        if not inner:
            return None
        verb, rest = inner.group(1).lower(), inner.group(2).strip()
    if verb not in VERBS and verb not in INK_VERBS:
        # This table knows fewer verbs than the grammar the client executes, and a line
        # it does not know is not prose: it is a command. Dropping it here is how a verb
        # came to exist in one grammar and vanish in the other - `run`, `read`, `write`,
        # `clipboard` and `sheet` all disappeared silently. So the grammar that owns the
        # verbs reads it, and the decision carries its arguments unchanged.
        return _from_canonical(text, elements)

    if verb in INK_VERBS:
        return _ink(verb, rest, text)
    known = _known_elements(elements)

    if verb in ELEMENT_VERBS and rest.startswith("#"):
        element, tail = _element_id(rest)
        if element <= 0:
            return Refusal(text, "that element number is not valid")
        if known is not None and element not in known:
            return Refusal(text, f"element {element} is not in the table this turn was shown")
        return Decision(verb=verb, element=element, text=_unquote(tail) if tail else "", raw=text)

    if verb in ("click", "double", "move"):
        numbers = _numbers(rest)
        if not numbers or len(numbers) < 2:
            return None
        button = "left"
        count = 1
        lowered = rest.lower()
        for name in ("right", "middle", "left"):
            if re.search(r"\b%s\b" % name, lowered):
                button = name
                break
        times = re.search(r"x\s*(\d+)", lowered)
        if times:
            count = max(1, int(times.group(1)))
        if numbers[0] < 0 or numbers[1] < 0:
            return Refusal(text, "coordinates are outside the screen")
        leftover = _leftover_words(_LABELS.sub(" ", rest))
        if leftover:
            # Two commands on one line, or a sentence that starts like a command.
            # Acting on the first and dropping the rest is the silent failure this
            # refuses: the line has to be split and said again.
            # No repr: a person reads this, so the stray word is quoted as a word.
            return Refusal(text, f"more than one command on one line; {leftover[0]} follows the coordinates")
        return Decision(verb=verb, x=numbers[0], y=numbers[1], button=button, count=count, raw=text)

    if verb == "drag":
        numbers = _numbers(rest)
        if not numbers or len(numbers) < 4:
            return None
        if _leftover_words(rest):
            return Refusal(text, "more than one command on one line")
        return Decision(verb=verb, x=numbers[0], y=numbers[1], x2=numbers[2], y2=numbers[3], raw=text)

    if verb == "scroll":
        numbers = _numbers(rest)
        if not numbers or len(numbers) < 4:
            return None
        if _leftover_words(rest):
            return Refusal(text, "more than one command on one line")
        return Decision(verb=verb, x=numbers[0], y=numbers[1], dx=numbers[2], dy=numbers[3], raw=text)

    if verb == "type":
        return Decision(verb=verb, text=_unquote(rest), raw=text)

    if verb == "press":
        combo = rest.strip()
        if not combo:
            return None
        if combo.startswith("#"):
            # `press #N` presses the element, which is how the grammar documents it
            # (engine/commands.py reads the same line as el_press, and the prompt
            # teaches it). Read here as a keystroke it became a literal "#5" key:
            # the client acknowledged it, the loop counted a verified step, and the
            # button it named was never pressed.
            element, tail = _element_id(combo)
            if element <= 0 or tail:
                return Refusal(text, "press #N takes no options; use coordinates for right or multiple clicks")
            if known is not None and element not in known:
                return Refusal(text, f"element {element} is not in the table this turn was shown")
            return Decision(verb=verb, element=element, raw=text)
        keys = tuple(part.strip() for part in combo.split("+") if part.strip())
        return Decision(verb=verb, key=combo.lower(), keys=keys, raw=text)

    if verb in ("hold", "release"):
        target = rest.strip().lower()
        if not target:
            return None
        return Decision(verb=verb, key=target, raw=text)

    if verb == "wait":
        numbers = _numbers(rest)
        if not numbers:
            # `wait window "Save As"`, `wait text "Saved"` and `wait enabled #4` are waits
            # this table does not model; the grammar does, and dropping them here was a
            # line the model wrote that nothing ever ran.
            return _from_canonical(text, elements)
        if numbers[0] > 10_000:
            # Clamping would silently do something shorter than what was asked.
            return Refusal(text, "a wait longer than 10 seconds is not allowed; ask again for less")
        return Decision(verb=verb, ms=max(0, numbers[0]), raw=text)

    if verb == "done":
        # `done` on its own is a legitimate end of turn; the summary is optional.
        return Decision(verb="done", text=_unquote(rest), raw=text)

    if verb in ("copy", "inspect"):
        # A rectangle, not a sentence: `copy x y w h` and `inspect x y w h` name a
        # region, and the client crops or draws exactly that. Read as text the
        # numbers survived as a string and the region was lost, so the crop had no
        # box and the rectangle had no size.
        numbers = _numbers(rest)
        if not numbers or len(numbers) < 4:
            return Refusal(text, f"{verb} needs a rectangle: {verb} x y w h")
        x, y, w, h = numbers[:4]
        if w <= 0 or h <= 0:
            return Refusal(text, f"{verb} needs a rectangle with a width and a height")
        return Decision(verb=verb, x=x, y=y, x2=w, y2=h, raw=text)

    if verb in ("say", "note", "open", "point"):
        body = _unquote(rest)
        if not body and verb in ("say", "open"):
            return None
        return Decision(verb=verb, text=body, target=body, raw=text)

    if verb == "focus":
        element, _tail = _element_id(rest)
        if element <= 0:
            return None
        if known is not None and element not in known:
            return Refusal(text, f"element {element} is not in the table this turn was shown")
        return Decision(verb=verb, element=element, raw=text)

    if verb == "task":
        body = rest.strip()
        if not body:
            return None
        lowered = body.lower()
        if lowered.startswith("done"):
            return Decision(verb="task", target="done", text=body[4:].strip(), raw=text)
        if lowered.startswith("activate"):
            return Decision(verb="task", target="activate", text=body[8:].strip(), raw=text)
        if lowered.startswith("add"):
            return Decision(verb="task", target="add", text=_unquote(body[3:].strip()), raw=text)
        return Refusal(text, "on a task line I can do task add, task activate or task done")

    return None


def _ink(verb: str, rest: str, raw: str) -> Parsed | None:
    """A drawing line: the shape, its geometry, and an optional label.

    These never act on the screen - they mark it - so they are typed as `ink` with
    the shape kept in `target`, which is what the overlay painter needs.
    """
    if verb in ("clear",):
        return Decision(verb="ink", target="clear", raw=raw)
    if verb == "erase":
        # The id as the model wrote it, without the quotes: `erase "x1"` and
        # `erase x1` name the same mark, and a quoted id reached the overlay with
        # the quotes in it, so nothing was erased.
        target = _unquote(rest).strip()
        if not target:
            return Refusal(raw, "erase needs the mark to remove, or use clear")
        return Decision(verb="ink", target=f"erase {target}", raw=raw)
    if verb == "answer":
        body = _unquote(rest)
        if not body:
            return Refusal(raw, "answer needs the text to show")
        return Decision(verb="ink", target="answer", text=body, raw=raw)
    numbers = _numbers(rest) or []
    label = ""
    quoted = re.search(r'"([^"]*)"', rest)
    if quoted:
        label = quoted.group(1)
    if verb == "label":
        if len(numbers) < 2:
            return Refusal(raw, "label needs x y and an optional quoted label")
        return Decision(verb="ink", target="label", x=numbers[0], y=numbers[1], text=label, raw=raw)
    if verb == "step":
        if len(numbers) < 3:
            return Refusal(raw, "step needs n x y and an optional quoted label")
        return Decision(
            verb="ink", target="step", count=numbers[0], x=numbers[1], y=numbers[2], text=label, raw=raw
        )
    if verb == "box" and rest.startswith("#"):
        element, tail = _element_id(rest)
        if element <= 0:
            return Refusal(raw, "that element number is not valid")
        return Decision(verb="ink", target="box", element=element, text=_unquote(tail) if tail else "", raw=raw)
    if verb == "box":
        if len(numbers) < 4:
            return Refusal(raw, "box needs x y w h and an optional quoted label")
        return Decision(
            verb="ink", target="box", x=numbers[0], y=numbers[1], x2=numbers[2], y2=numbers[3],
            text=label, raw=raw,
        )
    if verb == "ellipse":
        if len(numbers) < 4:
            return Refusal(raw, "ellipse needs x y w h")
        return Decision(
            verb="ink", target="ellipse", x=numbers[0], y=numbers[1], x2=numbers[2], y2=numbers[3],
            text=label, raw=raw,
        )
    if verb == "circle":
        if len(numbers) < 3:
            return Refusal(raw, "circle needs x y r")
        return Decision(verb="ink", target="circle", x=numbers[0], y=numbers[1], count=numbers[2], raw=raw)
    if verb == "arrow":
        if len(numbers) < 4:
            return Refusal(raw, "arrow needs X1 Y1 X2 Y2")
        return Decision(
            verb="ink", target="arrow", x=numbers[0], y=numbers[1], x2=numbers[2], y2=numbers[3],
            text=label, raw=raw,
        )
    return None


def _from_canonical(text: str, elements: Any) -> Parsed | None:
    """A line read by the canonical grammar, as a decision this engine can carry out.

    None means the canonical grammar also found no command in it (prose). A refusal from
    that grammar is kept as a refusal, with its own sentence, so the model is told what
    was wrong instead of watching the line disappear.
    """
    from .commands import Command, Rejected, parse_line

    parsed = parse_line(text, elements=elements)
    if isinstance(parsed, Rejected):
        return Refusal(text, parsed.reason)
    if not isinstance(parsed, Command):
        return None
    return Decision(verb=parsed.verb, raw=parsed.raw, fields=dict(parsed.args))


def _known_elements(elements: Any) -> set[int] | None:
    """The element numbers this turn was shown, or None when no table was given."""
    if elements is None:
        return None
    # A live session hands over the store that keeps the newest table; a test
    # hands over a dict or a list. Reading the store as an iterable raised
    # "ElementStore object is not iterable" on the first background run. A
    # store with no table yet is no table, not an empty one.
    for _ in range(3):
        if elements is None or isinstance(elements, (Mapping, list, tuple, set, frozenset)):
            break
        inner = getattr(elements, "latest", None)
        if inner is None:
            inner = getattr(elements, "elements", None)
        elements = inner
    if elements is None:
        return None
    if isinstance(elements, Mapping):
        return {int(key) for key in elements}
    return {int(item) for item in elements}


def safety(decision: Decision, *, front_app: str = "", password_elements: Iterable[int] = ()) -> Refusal | None:
    """The gate, as one call: a Refusal when it must not run, else None."""
    return Safety(front_app=front_app, password_elements=frozenset(password_elements)).check(decision)


def parse_all(lines: Iterable[str], *, elements: Mapping[int, Any] | Iterable[int] | None = None) -> list[Parsed]:
    """Every command line in a turn, in order. Prose is dropped, refusals are kept."""
    out: list[Parsed] = []
    for line in lines:
        parsed = parse(line, elements=elements)
        if parsed is not None:
            out.append(parsed)
    return out


def prose(lines: Iterable[str], *, elements: Mapping[int, Any] | Iterable[int] | None = None) -> list[str]:
    """The lines that were not commands, kept so nothing is silently lost."""
    kept: list[str] = []
    for line in lines:
        if parse(line, elements=elements) is None and line.strip():
            kept.append(line.strip())
    return kept
