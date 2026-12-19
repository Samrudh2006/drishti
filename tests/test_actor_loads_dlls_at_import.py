"""No DLL is loaded inside a function in `actor.py`.

`0x80000003` on the Windows runner came from `DesktopActor.__init__` calling
`_make_dpi_aware`, which called `_user32`, which was a lazy `ctypes.WinDLL` load. It ran on
the client's carry-out thread, inside a garbage collection, and the load raised the
breakpoint exception inside `ctypes/__init__.py` - a call that can fault, in a constructor,
on a thread nobody chose.

Import is the place for it: once, on a known thread, before anything is running. This file
holds that rule and the thing that would make it pass vacuously - the handles themselves.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ACTOR = ROOT / "src" / "drishti" / "actor.py"


def _win_dll_calls_inside_functions() -> list[str]:
    tree = ast.parse(ACTOR.read_text(encoding="utf-8"))
    offenders: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for inner in ast.walk(node):
            if (
                isinstance(inner, ast.Call)
                and isinstance(inner.func, ast.Attribute)
                and inner.func.attr == "WinDLL"
            ):
                offenders.append(f"{node.name} loads a DLL at line {inner.lineno}")
    return offenders


def test_no_dll_is_loaded_inside_a_function() -> None:
    offenders = _win_dll_calls_inside_functions()
    assert not offenders, (
        "a ctypes.WinDLL inside a function is a lazy load on whatever thread calls it, "
        "which is how 0x80000003 reached a constructor: " + "; ".join(offenders)
    )


def test_the_handles_exist_at_module_level_and_the_helpers_still_use_them() -> None:
    """The other half: a guard that passes on a file with no helpers is not a guard."""
    from drishti import actor

    for name in ("_USER32", "_KERNEL32", "_SHCORE", "_DWMAPI"):
        assert hasattr(actor, name), f"{name} must be a module-level handle, loaded at import"
    for helper in ("_user32", "_kernel32"):
        assert hasattr(actor.DesktopActor, helper), f"DesktopActor.{helper} is what the call sites use"
    source = ACTOR.read_text(encoding="utf-8")
    assert "return _USER32" in source and "return _KERNEL32" in source, (
        "the helpers must hand back the module-level handles rather than loading their own"
    )
