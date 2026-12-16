"""Coordinate and key arithmetic, with no Windows calls in it.

The input layer needs these and the tests pin them, which is the only way the
mapping from screen pixels to SendInput's 0-65535 space can be checked without
a Windows machine.
"""

from __future__ import annotations

from typing import List, Tuple


class KeyParseError(ValueError):
    pass


VK = {
    "backspace": 0x08, "tab": 0x09, "enter": 0x0D, "return": 0x0D, "shift": 0x10,
    "ctrl": 0x11, "control": 0x11, "alt": 0x12, "pause": 0x13, "capslock": 0x14,
    "esc": 0x1B, "escape": 0x1B, "space": 0x20, "pageup": 0x21, "pagedown": 0x22,
    "end": 0x23, "home": 0x24, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "insert": 0x2D, "delete": 0x2E, "del": 0x2E, "win": 0x5B, "meta": 0x5B,
    "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73, "f5": 0x74, "f6": 0x75,
    "f7": 0x76, "f8": 0x77, "f9": 0x78, "f10": 0x79, "f11": 0x7A, "f12": 0x7B,
}
for _c in "abcdefghijklmnopqrstuvwxyz":
    VK[_c] = ord(_c.upper())
for _d in "0123456789":
    VK[_d] = ord(_d)
for _name, _code in {
    "`": 0xC0, "-": 0xBD, "=": 0xBB, "[": 0xDB, "]": 0xDD, "\\": 0xDC,
    ";": 0xBA, "'": 0xDE, ",": 0xBC, ".": 0xBE, "/": 0xBF, "+": 0xBB,
}.items():
    VK[_name] = _code

ALIASES = {"ctl": "ctrl", "cmd": "win", "super": "win", "option": "alt", "pgup": "pageup", "pgdn": "pagedown"}


def parse_keys(combo: str) -> List[int]:
    """'ctrl+shift+s' -> [0x11, 0x10, 0x53]."""
    if not combo or not combo.strip():
        raise KeyParseError("empty key combo")
    codes: List[int] = []
    for part in combo.replace("++", "+plus+").split("+"):
        token = part.strip().lower()
        if not token:
            continue
        token = ALIASES.get(token, token)
        if token == "plus":
            token = "+"
        if token in VK:
            code = VK[token]
        elif len(token) == 1:
            code = ord(token.upper())
        else:
            raise KeyParseError(f"unknown key {part!r} in {combo!r}")
        if code not in codes:
            codes.append(code)
    if not codes:
        raise KeyParseError(f"no keys in {combo!r}")
    return codes


def utf16_units(text: str) -> List[int]:
    """UTF-16 code units, one KEYEVENTF_UNICODE event each."""
    data = text.encode("utf-16-le")
    return [int.from_bytes(data[i : i + 2], "little") for i in range(0, len(data), 2)]


def to_absolute(x: float, y: float, vx: int, vy: int, vw: int, vh: int) -> Tuple[int, int]:
    """Screen pixels -> SendInput absolute units over the virtual desktop."""
    if vw <= 1 or vh <= 1:
        raise ValueError(f"virtual desktop must be larger than 1x1, got {vw}x{vh}")
    dx = int(round((float(x) - vx) * 65535.0 / float(vw - 1)))
    dy = int(round((float(y) - vy) * 65535.0 / float(vh - 1)))
    return (max(0, min(65535, dx)), max(0, min(65535, dy)))


def from_absolute(dx: int, dy: int, vx: int, vy: int, vw: int, vh: int) -> Tuple[int, int]:
    return (vx + int(round(dx * (vw - 1) / 65535.0)), vy + int(round(dy * (vh - 1) / 65535.0)))


def clamp_point(x: float, y: float, w: int, h: int) -> Tuple[int, int]:
    return (int(max(0, min(w - 1, round(float(x))))), int(max(0, min(h - 1, round(float(y))))))
