"""The program a Windows shortcut starts, read from the file itself.

A `.lnk` is not a program image, and CreateProcess is right to refuse it: the typing
frame on the runner found that out the hard way (run 50691555938, job 156419785716,
WinError 193). Starting the program the shortcut names needs the shortcut's target, and
the target is written inside the file.

This reads it from the two places Windows writes a local path: the LinkInfo structure's
local base path, ANSI and Unicode. That is what an installer's shortcut carries, which
is every Start Menu entry a person says out loud - Word, VS Code, Spotify, Zoom. A
shortcut that carries no local path at all (an MSI-advertised target, a UWP app) answers
"" and the caller opens it through the shell, which is the only thing that knows those.

The format is MS-SHLLINK. Nothing here trusts the file: every offset is bounds-checked,
and anything that does not add up answers "", because a shortcut this cannot read is a
shortcut to hand to the shell, not a reason to fail a person's line.
"""

from __future__ import annotations

import struct
from pathlib import Path

# ShellLinkHeader: HeaderSize (4) + LinkCLSID (16) + LinkFlags (4) + ... = 0x4C bytes.
HEADER_SIZE = 0x4C
CLSID = bytes.fromhex("0114020000000000c000000000000046")
HAS_LINK_INFO = 0x00000002
HAS_LINK_TARGET_ID_LIST = 0x00000001
# LinkInfoFlags
LOCAL_BASE_PATH = 0x00000001
# LinkInfoHeaderSize that carries the Unicode offsets (>= 0x24).
UNICODE_HEADER = 0x24


def _u32(data: bytes, at: int) -> int:
    if at < 0 or at + 4 > len(data):
        raise ValueError("the shortcut ends before its own header does")
    return int(struct.unpack_from("<I", data, at)[0])


def _u16(data: bytes, at: int) -> int:
    if at < 0 or at + 2 > len(data):
        raise ValueError("the shortcut ends before its own header does")
    return int(struct.unpack_from("<H", data, at)[0])


def _text(data: bytes, at: int) -> str:
    """A NUL-terminated ANSI string at `at`, or "" when it does not add up."""
    if at <= 0 or at >= len(data):
        return ""
    end = data.find(b"\x00", at)
    if end < 0:
        return ""
    # The ANSI branch. A path with characters the ANSI page cannot hold comes back from
    # the Unicode branch above on any shortcut Windows wrote since 2000.
    return data[at:end].decode("cp1252", "replace")


def _wide(data: bytes, at: int) -> str:
    """A NUL-terminated UTF-16LE string at `at`, or "" when it does not add up."""
    if at <= 0 or at + 2 > len(data):
        return ""
    end = at
    while end + 1 < len(data):
        if data[end] == 0 and data[end + 1] == 0:
            return data[at:end].decode("utf-16-le", "replace")
        end += 2
    return ""


def target_of(data: bytes) -> str:
    """The local path this shortcut starts, or "" when it does not carry one.

    Read in the order Windows writes it: the Unicode local base path when the LinkInfo
    header is long enough to hold its offset, then the ANSI one. Both are offsets from
    the start of the LinkInfo structure, not from the start of the file.
    """
    try:
        if len(data) < HEADER_SIZE or _u32(data, 0) != HEADER_SIZE:
            return ""
        if data[4:20] != CLSID:
            return ""
        flags = _u32(data, 20)
        at = HEADER_SIZE
        if flags & HAS_LINK_TARGET_ID_LIST:
            at += 2 + _u16(data, at)
        if not flags & HAS_LINK_INFO:
            return ""
        info = at
        size = _u32(data, info)
        if size <= 0 or info + size > len(data):
            return ""
        header = _u32(data, info + 4)
        link_flags = _u32(data, info + 8)
        if not link_flags & LOCAL_BASE_PATH:
            return ""
        # An offset of zero means "this shortcut does not carry that field", and adding it
        # to the LinkInfo's own start would read the header as if it were a string.
        if header >= UNICODE_HEADER:
            offset = _u32(data, info + 28)
            if offset:
                wide = _wide(data, info + offset)
                if wide:
                    return wide
        offset = _u32(data, info + 16)
        return _text(data, info + offset) if offset else ""
    except (ValueError, struct.error):
        return ""



def target(path: str | Path) -> str:
    """The program a `.lnk` on this disk starts, or "" when it cannot be read."""
    try:
        return target_of(Path(path).read_bytes())
    except OSError:
        return ""
