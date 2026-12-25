"""The Win32 declarations live in one table, and a null handle reads as absent.

Three things this file holds the line on:

* every function in the table is declared whole - argtypes and restype both;
* a function that returns a handle returns it at pointer width, and a null handle
  is None, so `if handle:` means "we got one";
* nobody declares a function the table already describes. A second description is
  how a variant gets written, and the variant is the bug.
"""

from __future__ import annotations

import ctypes
import re
from pathlib import Path

from drishti import win_signatures as ws

SOURCE = Path(__file__).resolve().parents[1] / "src" / "drishti"


def test_every_function_in_the_table_is_declared_whole() -> None:
    assert ws.SIGNATURES, "the table is empty"
    for name, (argtypes, restype) in ws.SIGNATURES.items():
        assert isinstance(argtypes, list), f"{name}: argtypes is not a list"
        assert restype is not None, f"{name}: no restype, so ctypes will assume int"


def test_every_declared_function_belongs_to_a_known_dll() -> None:
    for name in ws.SIGNATURES:
        assert name in ws.IN, f"{name}: no DLL named, so declare() cannot apply it"
        assert ws.IN[name] in {"user32", "kernel32", "gdi32", "advapi32", "shcore"}, ws.IN[name]


def test_a_handle_comes_back_at_pointer_width() -> None:
    assert ws.HANDLE_RETURNING, "no handle-returning function in the table"
    for name in ws.HANDLE_RETURNING:
        assert ws.SIGNATURES[name][1] is ctypes.c_void_p, (
            f"{name} returns a handle but its restype is {ws.SIGNATURES[name][1]!r}; "
            "a handle is pointer-sized"
        )


def test_a_long_ptr_comes_back_at_pointer_width_too() -> None:
    # GetWindowLongW returns a LONG_PTR. It is not a handle, and it is the same defect.
    assert ws.LONG_PTR_RETURNING, "no LONG_PTR-returning function in the table"
    for name in ws.LONG_PTR_RETURNING:
        assert ws.SIGNATURES[name][1] is ctypes.c_ssize_t, (
            f"{name} returns a LONG_PTR but its restype is {ws.SIGNATURES[name][1]!r}"
        )


def test_a_null_handle_is_absent_not_valid() -> None:
    # c_void_p gives None for NULL. Both spellings must read as "no handle".
    assert ws.is_null(None) is True
    assert ws.is_null(0) is True
    # A real handle is not null. If this ever reads True the check is inverted.
    assert ws.is_null(0x1234) is False
    # And the idiom every caller uses agrees with is_null.
    assert not None
    assert not 0
    assert 0x1234


class _Fake:
    """Stands in for a WinDLL: attributes are callables that accept assignments."""

    class _Call:
        argtypes: object = None
        restype: object = None

        def __call__(self, *a: object) -> int:  # pragma: no cover - never called
            return 0

    def __init__(self, names: list[str]) -> None:
        for name in names:
            setattr(self, name, _Fake._Call())


def test_declare_applies_the_table_and_only_its_own_dll() -> None:
    dll = _Fake([n for n in ws.SIGNATURES if ws.IN[n] == "user32"])
    ws.declare(dll, "user32")
    for name in ws.SIGNATURES:
        if ws.IN[name] != "user32":
            continue
        argtypes, restype = ws.SIGNATURES[name]
        assert getattr(dll, name).argtypes == list(argtypes), name
        assert getattr(dll, name).restype is restype, name

    # A kernel32 function is not touched by declaring user32.
    other = _Fake(["OpenProcess"])
    ws.declare(other, "user32")
    assert other.OpenProcess.argtypes is None
    assert other.OpenProcess.restype is None


def test_declare_is_idempotent() -> None:
    dll = _Fake([n for n in ws.SIGNATURES if ws.IN[n] == "kernel32"])
    ws.declare(dll, "kernel32")
    ws.declare(dll, "kernel32")
    assert dll.OpenProcess.argtypes == list(ws.SIGNATURES["OpenProcess"][0])


def test_declare_skips_a_function_this_dll_does_not_have() -> None:
    dll = _Fake([])  # nothing on it at all
    ws.declare(dll, "advapi32")  # must not raise


_DECL = re.compile(r"^\s*(?:[\w\[\]'\"]+\.)?([A-Za-z_]\w*)\.(argtypes|restype)\s*=", re.MULTILINE)


def test_no_module_declares_a_function_the_table_already_describes() -> None:
    duplicates: list[str] = []
    for path in sorted(SOURCE.rglob("*.py")):
        if path.name == "win_signatures.py":
            continue
        text = path.read_text(encoding="utf-8")
        for match in _DECL.finditer(text):
            name = match.group(1)
            if name in ws.SIGNATURES:
                line = text[: match.start()].count("\n") + 1
                duplicates.append(f"{path.relative_to(SOURCE)}:{line} declares {name}")
    assert not duplicates, "declare it in win_signatures.py instead:\n" + "\n".join(duplicates)
