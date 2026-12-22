"""The element walk, run in its own process, so a fault in it cannot kill Drishti.

Why this is a process and not a `try/except`. The Windows lane died three times at the
same call - `win_windows.py`'s title read inside the window list - with three different
native codes: 0xc0000005 (access violation), 0xc000001d (illegal instruction) and
0xc0000096 (privileged instruction). A native fault is not an exception: no `except` in
this program can see it, and the process is gone before any sentence can be said. The
ctypes signatures are pinned now (see `win_windows._SIGNATURES`) and that was a real bug,
but a fault of that kind must not be able to end the product even when the next bug of
that kind arrives. So the walk leaves the process: if this program dies, the brain reads
an exit code and says what it could not do, and the task goes on.

What runs here is everything that touches another program's window:

* `read` - the UI Automation walk of one window, through `UiaReader`;
* `windows` - the window list, through `win_windows.list_windows`, titles included;
* `dump` - the same walk written to a file, for `drishti elements --dump`;
* `field` - the focused field's text and caret, for undo;
* `focused` - the focused control's handle, for a second line of typing;
* `focused_value` - what the focused control holds, for the read-back after typing;
* `ping` - that this process is up, and what it set before reading anything.

The protocol is one JSON object per line in, one per line out, one request in flight. It
is deliberately dull: the parent is `reader_process.py`, and the only thing the two share
is that shape and `elements.dump`/`tree_from_json`, so a table read here is the same
table the in-process reader returned.

Stdout is the protocol and nothing else. `sys.stdout` is pointed at stderr before the
first request is answered, so a library that prints cannot corrupt a response, and
faulthandler is armed on stderr so a native fault leaves its dump in the log file the
parent pointed stderr at.

DPI is set before the first read. A process that is not per-monitor aware gets virtualised
rectangles from Windows, which would put every click off by the scale factor at anything
but 100 percent - and nothing else in the table would look wrong. `ping` reports the
awareness that is actually in force so the parent's test can check it.

`DRISHTI_ELEMENT_HELPER_FAULT` is the test's seam, off unless it is set: the first `read`
after it is set dies the way a broken native call dies - a real access violation on
Windows, SIGSEGV elsewhere - so a test can prove the parent survives the fault this whole
file exists for. It is a name in the environment rather than a flag in the code so it can
never be reached by a request from the parent.
"""

from __future__ import annotations

import faulthandler
import json
import os
import sys
import traceback
from typing import Any, BinaryIO

from . import uia_win
from .uia_win import UiaTimeout, UiaUnavailable

# The flag is NOT set here. This module is imported by the parent too - `client/__main__.py`
# imports `FLAG` and `main` from it - so setting it at import marked every session's process
# as the helper and the refusal in `uia_win.window` never fired. It is set in `main`, which
# only the child runs.

__all__ = ["FAULT_ENV", "FLAG", "VERSION", "main", "serve"]

# The private flag that turns an executable into this process, for a frozen build where
# there is no `python -m` to run: the same trick `packaging/bundle_entry.py` uses for the
# brain it carries.
FLAG = "--drishti-elements"
VERSION = 1

# The test's seam. Values: "access-violation", "exit-3".
FAULT_ENV = "DRISHTI_ELEMENT_HELPER_FAULT"
FAULTS = ("access-violation", "exit-3")

_DPI_ERROR = ""


def _write(answers: BinaryIO, payload: dict[str, Any]) -> None:
    answers.write(json.dumps(payload, separators=(",", ":")).encode("utf-8") + b"\n")
    answers.flush()


def _crash(kind: str) -> None:
    """Die the way a broken native call dies. Only a test asks for this.

    Use CPython's deliberate native-fault test primitive. On Windows ctypes
    catches a fault at a foreign-function boundary and can translate it into
    an OSError; the helper must instead die in native code, outside that boundary.
    """
    if kind == "access-violation":
        faulthandler._read_null()  # type: ignore[attr-defined]  # CPython's own crash test
        return  # pragma: no cover - the line above does not return
    os._exit(3)


def _dpi_awareness() -> int | None:
    """The per-monitor awareness Windows has this process in, or None off Windows."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes

        shcore = ctypes.WinDLL("shcore")
        level = ctypes.c_int()
        if shcore.GetProcessDpiAwareness(None, ctypes.byref(level)) != 0:
            return None
        return int(level.value)
    except Exception:
        return None


def _prepare() -> None:
    """What has to be true before the first read: a dump, a quiet stdout, aware DPI."""
    global _DPI_ERROR
    faulthandler.enable(file=sys.stderr)
    sys.stdout = sys.stderr
    if sys.platform != "win32":
        return
    from .._win32 import ensure_dpi_aware

    try:
        ensure_dpi_aware()
    except Exception as exc:
        # Reading coordinates without it would be reading them in another space, so the
        # reads are refused with the reason rather than answered wrong.
        _DPI_ERROR = f"this process could not be made per-monitor DPI aware: {exc}"


def _windows() -> dict[str, Any]:
    from .win_windows import list_windows

    found = [
        {
            "hwnd": int(window.hwnd),
            "title": str(window.title),
            "rect": list(window.rect),
            "foreground": bool(window.foreground),
        }
        for window in list_windows()
    ]
    return {"ok": True, "v": VERSION, "windows": found}


def _read(request: dict[str, Any]) -> dict[str, Any]:
    if _DPI_ERROR:
        raise RuntimeError(_DPI_ERROR)
    from .elements import dump
    from .uia_win import MAX_DEPTH, MAX_ELEMENTS, UiaReader

    hwnd = int(request.get("hwnd") or 0)
    title = str(request.get("title") or "")
    depth = int(request.get("max_depth") or MAX_DEPTH)
    limit = int(request.get("max_elements") or MAX_ELEMENTS)
    reader = UiaReader(max_depth=depth, max_elements=limit)
    root: Any = None
    if hwnd:
        try:
            root = reader.auto().ControlFromHandle(hwnd)
        except Exception as exc:
            raise UiaUnavailable(f"the window {hwnd:#x} is not there to read: {exc}") from exc
    else:
        # No handle: the window in front, or the first whose title matches - the same
        # rule the in-process reader applied, answered here because the window list is
        # the call that faulted.
        root = reader.window(title)
    elements = reader.read(root)
    # The same serialiser the in-process reader's dump uses, so the table the parent
    # rebuilds with `tree_from_json` is the table it always was.
    payload = json.loads(dump(elements))
    return {
        "ok": True,
        "v": VERSION,
        "elements": payload["elements"],
        "skipped": int(reader.skipped),
        "errors": int(reader.errors),
        # How many of those elements carry no words at all. A window whose toolkit
        # publishes no names (Tk 8.6 is the plain case) is a table of boxes, and the
        # parent needs the number to say that rather than call the control absent.
        "unnamed": int(reader.unnamed),
        "cached": bool(reader.cached_read),
    }


def _dump(request: dict[str, Any]) -> dict[str, Any]:
    from .uia_win import UiaReader

    path = str(request.get("path") or "")
    title = str(request.get("title") or "")
    if not path:
        raise ValueError("a dump needs a path to write to")
    reader = UiaReader()
    summary = reader.dump(path, reader.window(title) if title else None)
    return {"ok": True, "v": VERSION, **summary}


def _field() -> dict[str, Any]:
    from ..engine.focusfield import _windows

    field = _windows()
    if field is None:
        return {"ok": True, "v": VERSION, "field": None}
    return {"ok": True, "v": VERSION, "field": {"text": field.text, "caret": field.caret}}


def _focused() -> dict[str, Any]:
    from ..engine.focusfield import _focused_control

    return {"ok": True, "v": VERSION, "hwnd": _focused_control()}


def _focused_value() -> dict[str, Any]:
    from .uia_win import _focused_value_here

    return {"ok": True, "v": VERSION, "value": _focused_value_here()}


def _invoke(request: dict[str, Any]) -> dict[str, Any]:
    """Ask a control to press itself, in the process that already walks windows."""
    from .uia_win import invoke_named

    title = str(request.get("title") or "")
    name = str(request.get("name") or "")
    invoked, why = invoke_named(None, name, title_contains=title)
    return {"ok": True, "v": VERSION, "invoked": bool(invoked), "why": why}


def _invoke_at(request: dict[str, Any]) -> dict[str, Any]:
    """Ask the control under a screen point to press itself, in the process that walks."""
    from .uia_win import invoke_at_point

    x = int(request.get("x") or 0)
    y = int(request.get("y") or 0)
    invoked, why = invoke_at_point(x, y)
    return {"ok": True, "v": VERSION, "invoked": bool(invoked), "why": why}


def _ping() -> dict[str, Any]:
    return {
        "ok": True,
        "v": VERSION,
        "pid": os.getpid(),
        "dpi": _dpi_awareness(),
        "dpi_error": _DPI_ERROR,
    }


def _answer(op: str, request: dict[str, Any]) -> dict[str, Any]:
    if op == "ping":
        return _ping()
    if op == "invoke":
        return _invoke(request)
    if op == "invoke_at":
        return _invoke_at(request)
    if op == "windows":
        return _windows()
    if op == "read":
        return _read(request)
    if op == "dump":
        return _dump(request)
    if op == "field":
        return _field()
    if op == "focused":
        return _focused()
    if op == "focused_value":
        return _focused_value()
    raise ValueError(f"there is no {op!r} in this protocol")


def serve(requests: BinaryIO, answers: BinaryIO) -> int:
    """Answer one request per line until the parent stops asking or closes the pipe.

    An end of input is a stop: the parent exiting must not leave this process behind, so
    the loop ends when the pipe does, whatever the reason.
    """
    fault = os.environ.get(FAULT_ENV, "").strip()
    fired = False
    while True:
        raw = requests.readline()
        if not raw:
            return 0
        text = raw.decode("utf-8", "replace").strip()
        if not text:
            continue
        try:
            request = json.loads(text)
        except ValueError:
            _write(
                answers,
                {"ok": False, "v": VERSION, "kind": "protocol", "message": "a request is one JSON object on one line"},
            )
            continue
        if not isinstance(request, dict):
            _write(answers, {"ok": False, "v": VERSION, "kind": "protocol", "message": "a request is a JSON object"})
            continue
        op = str(request.get("op") or "")
        if op == "stop":
            return 0
        if op == "read" and fault and not fired:
            fired = True
            _crash(fault)
        try:
            answer = _answer(op, request)
        except UiaTimeout as exc:
            answer = {"ok": False, "v": VERSION, "kind": "timeout", "message": str(exc)}
        except UiaUnavailable as exc:
            answer = {"ok": False, "v": VERSION, "kind": "unavailable", "message": str(exc)}
        except Exception as exc:
            answer = {
                "ok": False,
                "v": VERSION,
                "kind": "error",
                "message": f"{type(exc).__name__}: {exc}",
                "where": traceback.format_exc(limit=6)[-1200:],
            }
        _write(answers, answer)


def main(argv: list[str] | None = None) -> int:
    """Run the helper on this process's own stdin and stdout.

    This is the one place that knows it is the helper process, so it is the one place that
    says so. Every UIA call this process makes may fault, and that is the point: a fault
    here kills a child, not the session.
    """
    uia_win.IN_THE_HELPER = True
    protocol = sys.stdout.buffer
    _prepare()
    return serve(sys.stdin.buffer, protocol)


if __name__ == "__main__":  # pragma: no cover - the entry point a parent uses
    raise SystemExit(main())
