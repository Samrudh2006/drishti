"""Key names: what a model writes, and what the platform presses.

`press ctrl+t` is four characters to a model and two events to Windows. This module
is the one place that decides what a written key means: the canonical name, the
modifier bits, and the combination split. The command grammar asks it, and so does
every backend that posts a key.

The code table is one platform's virtual key codes, not a design choice, so it is
data rather than logic and is kept in one place with the anchors pinned by tests. It
is macOS's table, which is why it stops at F12; the names above it are canonical and
each backend maps them to its own codes.

The platform branch is deliberate: on Windows the key labelled Delete is forward
delete and Backspace is the one that rubs out, while macOS names them the other way
round, and a plan written on one must mean the same thing on the other.
"""

from __future__ import annotations

# Canonical key name -> the platform's virtual key code.
KEY_CODES: dict[str, int] = {
    'a': 0,
    's': 1,
    'd': 2,
    'f': 3,
    'h': 4,
    'g': 5,
    'z': 6,
    'x': 7,
    'c': 8,
    'v': 9,
    'b': 11,
    'q': 12,
    'w': 13,
    'e': 14,
    'r': 15,
    'y': 16,
    't': 17,
    'o': 31,
    'u': 32,
    'i': 34,
    'p': 35,
    'l': 37,
    'j': 38,
    'k': 40,
    'n': 45,
    'm': 46,
    '1': 18,
    '2': 19,
    '3': 20,
    '4': 21,
    '6': 22,
    '5': 23,
    '9': 25,
    '7': 26,
    '8': 28,
    '0': 29,
    '=': 24,
    '+': 24,
    '-': 27,
    ']': 30,
    '[': 33,
    "'": 39,
    ';': 41,
    '\\': 42,
    ',': 43,
    '/': 44,
    '.': 47,
    '`': 50,
    'return': 36,
    'tab': 48,
    'space': 49,
    'delete': 51,
    'escape': 53,
    'forwarddelete': 117,
    'home': 115,
    'end': 119,
    'pageup': 116,
    'pagedown': 121,
    'left': 123,
    'right': 124,
    'down': 125,
    'up': 126,
    'help': 114,
    'capslock': 57,
    'f1': 122,
    'f2': 120,
    'f3': 99,
    'f4': 118,
    'f5': 96,
    'f6': 97,
    'f7': 98,
    'f8': 100,
    'f9': 101,
    'f10': 109,
    'f11': 103,
    'f12': 111,
    'volumeup': 72,
    'volumedown': 73,
    'mute': 74,
    'cmd': 55,
    'shift': 56,
    'option': 58,
    'control': 59,
    'fn': 63,
    'rightcmd': 54,
    'rightshift': 60,
    'rightoption': 61,
    'rightcontrol': 62,
}

# The function keys are canonical names, not codes: the table above stops at F12
# because macOS does, and Windows has codes all the way to F24. A name that runs f1 to
# f24 is the only thing the platforms share, so that is what the grammar accepts and
# each backend maps a name to its own code, refusing the ones it does not have.
FUNCTION_KEYS: frozenset[str] = frozenset(f"f{n}" for n in range(1, 25))

# Every key name a plan may use, on any platform. The code table is not this set: a
# name can be canonical and have no code on the platform reading it.
KEY_NAMES: frozenset[str] = frozenset(KEY_CODES) | FUNCTION_KEYS

# Every other way a model or a person writes a key, mapped to the canonical name.
ALIASES: dict[str, str] = {
    'command': 'cmd',
    'meta': 'cmd',
    'super': 'cmd',
    'win': 'cmd',
    '⌘': 'cmd',
    'rightwin': 'rightcmd',
    'rightalt': 'rightoption',
    'rightctrl': 'rightcontrol',
    'alt': 'option',
    'opt': 'option',
    '⌥': 'option',
    'ctrl': 'control',
    'ctl': 'control',
    '⌃': 'control',
    '⇧': 'shift',
    'enter': 'return',
    'ret': 'return',
    '↩': 'return',
    'esc': 'escape',
    'backspace': 'delete',
    'bksp': 'delete',
    'del': 'forwarddelete',
    'pgup': 'pageup',
    'pgdn': 'pagedown',
    'page_up': 'pageup',
    'page_down': 'pagedown',
    'arrowleft': 'left',
    'arrowright': 'right',
    'arrowup': 'up',
    'arrowdown': 'down',
    'spacebar': 'space',
    'minus': '-',
    'equal': '=',
    'equals': '=',
    'comma': ',',
    'period': '.',
    'slash': '/',
    'backslash': '\\',
    'semicolon': ';',
    'quote': "'",
    'backtick': '`',
    'grave': '`',
    'plus': '+',
}

# The modifier bits, so a combination can be posted as flags plus a key.
MODIFIER_FLAGS: dict[str, int] = {
    'shift': 0x00020000,
    'control': 0x00040000,
    'option': 0x00080000,
    'cmd': 0x00100000,
    'fn': 0x00800000,
    'rightshift': 0x00020000,
    'rightcontrol': 0x00040000,
    'rightoption': 0x00080000,
    'rightcmd': 0x00100000,
}

MODIFIERS = frozenset(MODIFIER_FLAGS)

# The platform the client is on, declared once per session. None means nobody said,
# and then the brain's own OS answers - which is the terminal case, no client
# attached. It is never read from sys.platform here: a Linux brain driving a Windows
# client has to read "delete" the Windows way, and sys.platform would say Linux.
_DECLARED: str | None = None


def declare_platform(name: str | None) -> None:
    """Say which platform the client is on, before any plan is read as keys."""
    global _DECLARED
    _DECLARED = (name or "").strip().lower() or None


def platform_now() -> str:
    """The platform the plan's keys must mean: the client's, not the brain's."""
    if _DECLARED is not None:
        return _DECLARED
    from drishti.engine.context import client_platform

    return client_platform(None)


def normalize_key(name: str) -> str | None:
    """The canonical name of a key, or None when it is not a key we can press."""
    key = name.strip().lower()
    if not key:
        return None
    if len(key) == 1 and key in KEY_CODES:
        return key
    # Windows has one key that deletes forwards and one that rubs out backwards;
    # the platform's "delete" is the forward one, and the grammar keeps both names
    # stable across platforms so a plan means the same thing wherever it runs.
    if platform_now() == "windows" and key == "delete":
        return "forwarddelete"
    key = ALIASES.get(key, key)
    return key if key in KEY_NAMES else None


def parse_combo(combo: str) -> list[str] | None:
    """`cmd+shift+t` -> ["cmd", "shift", "t"], or None if any key is unknown.

    A lone `+` is refused rather than guessed at, and `cmd++` means cmd and the plus
    key, because that is how a person writes it and how the model writes it back.
    """
    text = combo.strip()
    if text == "+":
        return None
    parts = text.replace(" ", "").split("+")
    if parts and parts[-1] == "" and text.endswith("++"):
        parts = parts[:-2] + ["+"]
    pressed: list[str] = []
    for part in parts:
        if not part:
            return None
        key = normalize_key(part)
        if key is None:
            return None
        pressed.append(key)
    return pressed or None


def flags_for(keys: list[str] | set[str]) -> int:
    """The modifier bits for these keys; a non-modifier contributes nothing."""
    flags = 0
    for key in keys:
        flags |= MODIFIER_FLAGS.get(key, 0)
    return flags
