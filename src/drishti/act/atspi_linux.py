"""Read back what a Linux application now shows, over AT-SPI.

Windows reads the edit control back through UI Automation and refuses a run whose
text did not land. This is the Linux equivalent: walk the accessibility tree from
the registry, find the focused text control, and read its text.

It goes through `gdbus` rather than a Python D-Bus library, because this project
pins its dependencies exactly and a bus library is a large new one. `gdbus` comes
with GLib, which every Linux desktop with an accessibility bus already has; when
it is missing, or nothing answers, this returns None and the caller says it could
not read rather than pretending the text arrived.

Three limits are deliberate:

* A password field is never read. Its role is "password text", and the value is
  not asked for - the same rule the Linux client states in clients/README.md.
* The walk is bounded in depth and node count, so a pathological tree costs a
  bounded number of calls instead of a hang.
* Every call is a process. A read costs about a dozen of them, which is fine for
  one read after one typing action and is not something to put in a loop.
"""

from __future__ import annotations

import ast
import re
import shutil
import subprocess
import time

REGISTRY = "org.a11y.atspi.Registry"
REGISTRY_ROOT = "/org/a11y/atspi/accessible/root"
ACCESSIBLE = "org.a11y.atspi.Accessible"
TEXT = "org.a11y.atspi.Text"

# AT-SPI's state bit for "this object has keyboard focus".
STATE_FOCUSED = 12

# Roles that carry readable text, and the one that must never be read.
TEXT_ROLES = frozenset({"text", "entry", "document text", "paragraph", "terminal"})
NEVER_READ = frozenset({"password text"})

MAX_NODES = 80
MAX_DEPTH = 6
CALL_TIMEOUT_S = 4.0

# Type names gdbus puts in front of a value inside a variant.
DBUS_TYPES = frozenset(
    {
        "byte", "boolean", "int16", "uint16", "int32", "uint32", "int64", "uint64",
        "double", "string", "objectpath", "signature", "variant",
    }
)

_STRUCT = re.compile(r"\(\s*'([^']*)',\s*objectpath '([^']*)'\s*\)")


def parse(text: str) -> object:
    """Read what `gdbus call` printed, including the forms `ast.literal_eval` rejects.

    gdbus renders D-Bus values in its own notation: a variant as `<<'Save'>>`, an
    object path as `objectpath '/org/a11y/...'`, an array of strings as `['a', 'b']`
    or `[]` when empty, a struct as `('name', objectpath '/x')`. Only the middle two
    happen to be Python, which is why a plain `literal_eval` reads a role and an
    extent and then fails on every name.

    The normalised result: variants unwrapped, object paths as strings, arrays as
    lists, structs as tuples. A value this cannot read raises ValueError, so a caller
    can tell "the field was empty" from "the answer was not understood" - the same
    distinction the read-back itself makes.
    """
    body = text.strip()
    value, rest = _parse_value(body, 0)
    if body[rest:].strip():
        raise ValueError(f"trailing characters after a value: {body[rest:]!r}")
    return value


def _parse_value(text: str, i: int) -> tuple[object, int]:
    i = _skip_space(text, i)
    if text.startswith("<<", i):
        inner, i = _parse_value(text, i + 2)
        if not text.startswith(">>", i):
            raise ValueError(f"unclosed variant at {i}")
        return inner, i + 2
    if text.startswith("<", i):
        # gdbus prints a variant as `<'Save'>`; the doubled form is what a variant
        # inside a variant looks like. Both are the same value to a caller, and a
        # parser that reads only the doubled form answers None for every property -
        # which reads as "this element has no name" rather than "the answer was not
        # understood".
        inner, i = _parse_value(text, i + 1)
        if not text.startswith(">", i):
            raise ValueError(f"unclosed variant at {i}")
        return inner, i + 1
    if text.startswith("objectpath", i):
        j = i + len("objectpath")
        j = _skip_space(text, j)
        if j >= len(text) or text[j] != "'":
            raise ValueError(f"objectpath without a path at {j}")
        end = text.index("'", j + 1)
        return text[j + 1 : end], end + 1
    if text.startswith("[", i):
        return _parse_sequence(text, i + 1, "]", list)
    if text.startswith("(", i):
        return _parse_sequence(text, i + 1, ")", tuple)
    if text.startswith("'", i):
        end = i + 1
        while end < len(text):
            if text[end] == "\\":
                end += 2
                continue
            if text[end] == "'":
                return text[i + 1 : end].replace("\\'", "'"), end + 1
            end += 1
        raise ValueError(f"unterminated string at {i}")
    # A number, or a bare word gdbus prints for an enum.
    match = re.match(r"[-+]?[0-9][0-9.eE+-]*", text[i:])
    if match:
        raw = match.group(0)
        try:
            return (int(raw) if re.fullmatch(r"[-+]?[0-9]+", raw) else float(raw)), i + len(raw)
        except ValueError:
            raise ValueError(f"unreadable number {raw!r}") from None
    word = re.match(r"[A-Za-z_][A-Za-z0-9_]*", text[i:])
    if word:
        name = word.group(0)
        after = i + len(name)
        # A variant can carry its type before the value: `<<uint32 10>>`, `<<boolean true>>`.
        if name in DBUS_TYPES and _skip_space(text, after) < len(text) and text[_skip_space(text, after)] != ">":
            return _parse_value(text, after)
        return name, after
    raise ValueError(f"cannot read a value at {i}: {text[i:i + 20]!r}")


def _parse_sequence(text: str, i: int, closer: str, kind: type) -> tuple[object, int]:
    items: list[object] = []
    i = _skip_space(text, i)
    if text.startswith(closer, i):
        return kind(items), i + 1
    while True:
        item, i = _parse_value(text, i)
        items.append(item)
        i = _skip_space(text, i)
        if text.startswith(",", i):
            i = _skip_space(text, i + 1)
            if text.startswith(closer, i):
                return kind(items), i + 1  # a one-element tuple prints as `('x',)`
            continue
        if text.startswith(closer, i):
            return kind(items), i + 1
        raise ValueError(f"expected ',' or {closer!r} at {i}: {text[i:i + 20]!r}")


def _skip_space(text: str, i: int) -> int:
    while i < len(text) and text[i].isspace():
        i += 1
    return i


def available() -> bool:
    """Whether a read has any chance here: gdbus, and an accessibility bus that answers."""
    if shutil.which("gdbus") is None:
        return False
    return _address() is not None


def _gdbus(args: list[str]) -> str | None:
    try:
        out = subprocess.run(  # noqa: S603 - a fixed argv, no shell
            ["gdbus", *args], capture_output=True, text=True, timeout=CALL_TIMEOUT_S
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if out.returncode != 0:
        return None
    return out.stdout.strip()


def _address() -> str | None:
    raw = _gdbus(
        [
            "call", "--session", "--dest", "org.a11y.Bus", "--object-path", "/org/a11y/bus",
            "--method", "org.a11y.Bus.GetAddress",
        ]
    )
    if not raw:
        return None
    try:
        return str(ast.literal_eval(raw)[0])
    except (ValueError, SyntaxError, IndexError, TypeError):
        return None


def _call(address: str, dest: str, path: str, method: str, *args: str) -> object | None:
    argv = ["call", "--address", address, "--dest", dest, "--object-path", path, "--method", method]
    if args:
        argv.append("--")  # so a negative argument is an argument, not an option
        argv.extend(args)
    raw = _gdbus(argv)
    if raw is None:
        return None
    match = _STRUCT.search(raw)
    if match:
        return (match.group(1), match.group(2))
    try:
        parsed: object = ast.literal_eval(raw)
    except (ValueError, SyntaxError):
        # Roles and extents are plain Python; a name or a child count comes back as a
        # variant and an action list as an array, which is what `parse` is for. Falling
        # back rather than replacing keeps the answers that already read correctly on
        # the cheaper path.
        try:
            return parse(raw)
        except ValueError:
            return None
    return parsed


def _role(address: str, dest: str, path: str) -> str:
    got = _call(address, dest, path, f"{ACCESSIBLE}.GetRoleName")
    if isinstance(got, tuple) and got:
        return str(got[0])
    return ""


def _focused(address: str, dest: str, path: str) -> bool:
    got = _call(address, dest, path, f"{ACCESSIBLE}.GetState")
    if isinstance(got, tuple) and len(got) >= 2:
        try:
            return bool(int(got[0]) & (1 << STATE_FOCUSED))
        except (TypeError, ValueError):
            return False
    return False


def _text(address: str, dest: str, path: str) -> str | None:
    got = _call(address, dest, path, f"{TEXT}.GetText", "0", "-1")
    if isinstance(got, tuple) and got and isinstance(got[0], str):
        return got[0]
    return None


def read_focused_text(timeout_s: float = 3.0) -> str | None:
    """The text of the focused text control, or None when it cannot be read.

    None means "not read": no accessibility bus, no gdbus, a password field, or
    nothing focused that carries text. The caller must treat it that way.
    """
    address = _address()
    if address is None:
        return None
    deadline = time.monotonic() + timeout_s
    root = None
    while root is None and time.monotonic() < deadline:
        got = _call(address, REGISTRY, REGISTRY_ROOT, f"{ACCESSIBLE}.GetChildAtIndex", "0")
        if isinstance(got, tuple) and len(got) == 2:
            root = got
        else:
            time.sleep(0.15)
    if root is None:
        return None

    queue: list[tuple[str, str, int]] = [(str(root[0]), str(root[1]), 0)]
    seen = 0
    fallback: str | None = None
    while queue and seen < MAX_NODES and time.monotonic() < deadline:
        dest, path, depth = queue.pop(0)
        seen += 1
        role = _role(address, dest, path)
        if role in NEVER_READ:
            continue  # a password field is never read, whatever it says
        if role in TEXT_ROLES:
            value = _text(address, dest, path)
            if value is not None:
                # An empty field is a reading, not a failure: "" means the control is
                # there and holds nothing, which is how a caller tells "the window
                # took nothing" from "I could not read it".
                if _focused(address, dest, path):
                    return value
                if fallback is None:
                    fallback = value
        if depth >= MAX_DEPTH:
            continue
        for index in range(4):
            child = _call(address, dest, path, f"{ACCESSIBLE}.GetChildAtIndex", str(index))
            if isinstance(child, tuple) and len(child) == 2 and child[0]:
                queue.append((str(child[0]), str(child[1]), depth + 1))
    return fallback
