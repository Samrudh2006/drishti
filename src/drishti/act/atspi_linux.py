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

_STRUCT = re.compile(r"\(\s*'([^']*)',\s*objectpath '([^']*)'\s*\)")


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
