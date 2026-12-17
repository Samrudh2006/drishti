"""The dead-brain sentence guard: what counts as a stack trace in a message box.

Run 50036665589 let "ConnectionRefusedError: ..." through because the guard only knew
RuntimeError and Traceback. Run 50037279200 then failed the other way: the tightened
guard called "WinError 1225" a class name, and that code is exactly what a person
quotes to whoever helps them.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

_PATH = Path(__file__).resolve().parents[1] / "scripts" / "ci" / "client_dead_brain_check.py"
_SPEC = importlib.util.spec_from_file_location("client_dead_brain_check", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
check = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(check)


def test_an_exception_class_name_is_a_stack_trace() -> None:
    assert check.carries_class_name("(ConnectionRefusedError: [WinError 1225] refused)")
    assert check.carries_class_name("RuntimeError: no display")
    assert check.carries_class_name("Traceback (most recent call last)")


def test_the_operating_system_code_is_not_a_class_name() -> None:
    said = (
        "the brain did not answer at ws://127.0.0.1:9/v1/session after 3 attempts "
        "(The remote computer refused the network connection, WinError 1225); "
        "start it with `drishti serve` and check the address"
    )
    assert not check.carries_class_name(said), "the guard called WinError a class name"
