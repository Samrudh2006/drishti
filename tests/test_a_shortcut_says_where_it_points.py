"""The target written inside a `.lnk`, read without Windows.

A shortcut is not a program image, so starting "open Word" needs the path the shortcut
carries. These build that file byte by byte from MS-SHLLINK, because the parser has to
answer on a box with no Windows on it - and because a file written by Windows is the one
thing this cannot make here. The runner's typing frame is where a real one is read.
"""

from __future__ import annotations

import struct
from pathlib import Path

from drishti.shortcuts import CLSID, HEADER_SIZE, target, target_of

WORD = r"C:\Program Files\Microsoft Office\root\Office16\WINWORD.EXE"


def a_shortcut(
    *,
    local: str = "",
    wide: str = "",
    link_info: bool = True,
    target_id_list: bytes = b"",
    header_size: int = 0x24,
) -> bytes:
    """A file laid out as MS-SHLLINK describes, with the parts this parser reads."""
    flags = (0x1 if target_id_list else 0x0) | (0x2 if link_info else 0x0)
    head = struct.pack("<I", HEADER_SIZE) + CLSID + struct.pack("<I", flags)
    head += bytes(HEADER_SIZE - len(head))
    body = b""
    if target_id_list:
        body += struct.pack("<H", len(target_id_list)) + target_id_list
    if link_info:
        # LinkInfo: size, header size, flags, volume offset, local base path offset,
        # common network offset, common suffix offset, then the Unicode offsets.
        payload_at = header_size
        local_at = payload_at if local else 0
        local_bytes = local.encode("cp1252") + b"\x00" if local else b""
        wide_bytes = wide.encode("utf-16-le") + b"\x00\x00" if wide else b""
        wide_at = payload_at + len(local_bytes) if wide else 0
        body_at = header_size
        blob = local_bytes + wide_bytes
        size = body_at + len(blob)
        info = struct.pack("<IIIIII", size, header_size, 0x1, 0, local_at, 0)
        info += struct.pack("<I", 0)  # CommonPathSuffixOffset
        if header_size >= 0x24:
            info += struct.pack("<II", wide_at, 0)
        info += bytes(body_at - len(info)) if body_at > len(info) else b""
        body += info + blob
    return head + body


def test_the_path_an_installer_writes_is_read(tmp_path: Path) -> None:
    """Word's shortcut is the case the table could not have covered."""
    blob = a_shortcut(local=WORD, wide=WORD)
    assert target_of(blob) == WORD
    path = tmp_path / "Word.lnk"
    path.write_bytes(blob)
    assert target(path) == WORD


def test_a_shortcut_with_only_the_wide_path_is_read(tmp_path: Path) -> None:
    """A path the ANSI page cannot hold is only in the Unicode field."""
    accented = r"C:\Program Files\Zoë\zoë.exe"
    assert target_of(a_shortcut(wide=accented)) == accented


def test_a_shortcut_that_carries_no_local_path_answers_nothing() -> None:
    """An MSI-advertised or UWP target has no local path: the shell is the only way."""
    assert target_of(a_shortcut(link_info=False)) == ""
    assert target_of(a_shortcut(local="", wide="")) == ""


def test_a_file_that_is_not_a_shortcut_answers_nothing() -> None:
    """A person's line must not fail because a file was not what its suffix said."""
    assert target_of(b"") == ""
    assert target_of(b"not a shortcut at all" * 10) == ""
    assert target_of(a_shortcut(local=WORD)[: HEADER_SIZE + 8]) == ""


def test_the_target_id_list_is_stepped_over_before_the_link_info() -> None:
    """The LinkInfo sits after the target list, and an offset that ignores it reads junk."""
    blob = a_shortcut(local=WORD, target_id_list=b"\x1f\x50\x00\x00\x00\x00\x00\x00")
    assert target_of(blob) == WORD
