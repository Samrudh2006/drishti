"""The enumeration callback collects handles and asks nothing.

Run `50533154200` on `760a9146` aborted with an access violation inside
`win_windows._title`, in `SendMessageTimeoutW`, while that function was being called from
the `EnumWindows` callback. A fault inside a native enumeration loop unwinds through C and
the process dies with no Python traceback - so the rule is not "guard the read harder", it
is "do not read inside the callback".

This is a shape test because a crash test would be a race: it parses the function and
asserts the callback passed to `EnumWindows` cannot call anything that touches a window.
"""

from __future__ import annotations

import ast
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "src" / "drishti" / "structure" / "win_windows.py"


def _list_windows() -> ast.FunctionDef:
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "list_windows":
            return node
    raise AssertionError("list_windows is gone; this test guards its shape")


def _body_without_docstring(function: ast.FunctionDef) -> list[ast.stmt]:
    body = list(function.body)
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        return body[1:]
    return body


def test_the_enumeration_callback_collects_handles_and_asks_nothing() -> None:
    nested = [node for node in _list_windows().body if isinstance(node, ast.FunctionDef)]
    assert len(nested) == 1, "one callback is expected; a second one is a second place to keep empty"
    callback = nested[0]
    statements = _body_without_docstring(callback)
    dumped = " ".join(ast.dump(node) for node in statements)
    for forbidden in ("_title", "SendMessageTimeoutW", "GetWindowTextW", "_class_name", "IsWindow", "box"):
        assert forbidden not in dumped, (
            f"{forbidden} is called inside the EnumWindows callback; a fault there unwinds through "
            "native code and kills the process with no traceback. Ask after the enumeration."
        )
    assert len(statements) == 2, ast.dump(callback)


def test_the_titles_are_still_read_after_the_enumeration() -> None:
    """The guard above would pass on a file that stopped reading titles at all."""
    dumped = ast.dump(_list_windows())
    assert "_title" in dumped
    assert "EnumWindows" in dumped
