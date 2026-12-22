"""One way to ask for the screen's elements, whichever desktop this is.

The Windows reader was imported by name in four places, so on Linux each of those places
either failed at the import or said "Windows only", and `atspi_linux.py` - which is
written, has its own tests, and knows how to walk the accessibility bus - was imported by
nothing. A vocabulary that nothing fills is a feature that does not exist, however good
the module is.

So the platform choice lives here, in one place, and the callers ask for elements. The
two readers do not return the same shape and are not meant to: `uia_win` builds
`Element`s directly, `atspi_linux` returns the dicts `tree_from_json` already knows how
to read, because the AT-SPI side was written against that shape from the start.

On Windows the reader is a process now. `structure/reader_process.py` holds the reasons -
the Windows lane died three times inside one Win32 call with three different native codes,
and a native fault is not an exception any `except` can catch, so the walk had to leave
the process that must survive it. Everything here that reads a Windows desktop - the walk,
the window list, the focused field, the focused control's value, the dump command - asks
that process, and nothing in this process touches another program's window.

`reader_for` still names the walk itself, which is what the helper runs; it is the answer
to "which reader would this platform use", not "which object does a session hold".
"""

from __future__ import annotations

import atexit
import sys
from typing import Any, Callable

from .elements import Element, tree_from_json

# The one reader this process uses for the reads that are not a session's: a watch, a
# handoff, undo's field read, a dump. Made on first use, so a process that never reads a
# screen never starts one.
_SHARED: Any = None


class ReaderUnavailable(RuntimeError):
    """No element reader exists for this desktop."""


def invoke_named(name: str, *, title_contains: str = "") -> tuple[bool, str]:
    """Ask a control to press itself, on whichever desktop this is.

    Windows answers through the helper that already walks windows. Linux has the AT-SPI
    action interface, which is not wired here yet: it says so rather than pretending, and
    the caller falls back to the pointer or refuses.
    """
    if sys.platform == "win32":
        reader = shared_reader()
        invoke = getattr(reader, "invoke", None)
        if invoke is None:  # a test's fake reader, or an in-process reader
            return False, "this reader cannot invoke a control"
        return invoke(name, title_contains)
    return False, "pressing a control by its own action is not wired on this desktop"


def invoke_at_point(x: int, y: int) -> tuple[bool, str]:
    """Ask the control under a screen point to press itself, on this desktop.

    Windows answers through the helper that already walks windows. Linux has no wiring
    for this yet: it says so rather than pretending, and the caller falls back to the
    pointer and says which route it took.
    """
    if sys.platform == "win32":
        reader = shared_reader()
        invoke_at = getattr(reader, "invoke_at", None)
        if invoke_at is None:
            return False, "this reader cannot invoke a control at a point"
        return invoke_at(int(x), int(y))
    return False, "pressing a control at a point is not wired on this desktop"


def read_elements(auto: Any = None, *, title_contains: str = "", max_depth: int | None = None) -> list[Element]:
    """The focused window's elements, from whichever reader this desktop has.

    `auto` is a UI Automation client a test hands in, and it is answered here rather than
    in the helper: a fake control cannot cross a process boundary, and a test that passes
    one is testing the walk's own rules.
    """
    if sys.platform == "win32" and auto is None:
        reader = shared_reader()
        return reader.read(reader.window(title_contains), max_depth=max_depth)
    if sys.platform == "win32":
        from .uia_win import MAX_DEPTH, read_elements as read_windows

        return read_windows(auto, title_contains=title_contains, max_depth=max_depth or MAX_DEPTH)
    if sys.platform.startswith("linux"):
        from .atspi_linux import elements as read_atspi

        return tree_from_json(read_atspi())
    raise ReaderUnavailable(
        f"reading the screen's elements is not implemented on {sys.platform}: "
        "the Windows reader needs UI Automation and the Linux one needs AT-SPI"
    )


def make_reader(
    platform: str | None = None,
    *,
    timeout_s: float | None = None,
    on_death: Callable[[dict[str, Any]], None] | None = None,
    log_path: Any = None,
) -> Any:
    """A reader object for this desktop: what a session holds and asks again.

    `read_elements` answers once. A session needs the same reader across a run, because
    its cache is held against the window the reader names.

    On Windows this is a `ProcessReader`: the object is cheap to hold and starts its
    helper the first time it is asked something. `on_death` is told about every death of
    that helper, which is how a session writes the exit code down.
    """
    which = platform or sys.platform
    if which == "win32":
        from .reader_process import READ_TIMEOUT_S, ProcessReader

        return ProcessReader(
            timeout_s=float(timeout_s) if timeout_s else READ_TIMEOUT_S,
            on_death=on_death,
            log_path=log_path,
        )
    if which.startswith("linux"):
        from .atspi_linux import AtspiReader

        return AtspiReader()
    raise ReaderUnavailable(
        f"there is no element reader for {which}: the Windows one needs UI Automation and the Linux one needs AT-SPI"
    )


def reader_for(platform: str) -> Callable[..., list[Element]] | None:
    """The function a platform's walk is, or None. Kept apart so it can be asked."""
    if platform == "win32":
        from .uia_win import read_elements as read_windows

        return read_windows
    if platform.startswith("linux"):

        def read_atspi(auto: Any = None, *, title_contains: str = "", max_depth: int | None = None) -> list[Element]:
            from .atspi_linux import elements

            return tree_from_json(elements())

        return read_atspi
    return None


# -- the reads that are not a session's ------------------------------------
#
# Each of these used to be a call into another program's window made by this process:
# `list_windows` in the watch and the handoff, `focusfield` in undo and the handoff,
# `focused_value` after a typed line, and `UiaReader.dump` in `drishti elements --dump`.
# They ask the same helper now. A reader that is dead raises here exactly as it does for
# a session; the callers that may not fail - undo, which must answer None rather than
# lose the journal - catch it themselves, as they always did.


def shared_reader() -> Any:
    """The process-backed reader for this process's one-shot reads.

    Stopped at exit as well as on request. A helper left running when the interpreter is
    finalising is a daemon thread still blocked in `readline` on a pipe, and a thread that
    is still inside a lock while the rest of the interpreter is being torn down is the
    shape the Windows runner has faulted on before (conftest.py records run 50363672725:
    0x80000003 during a garbage collection, in a thread that was on its way out). Closing
    here means the pipe ends, the pump thread returns, and nothing of ours is running while
    the interpreter goes.
    """
    global _SHARED
    if _SHARED is None:
        from .reader_process import ProcessReader

        _SHARED = ProcessReader(on_death=_log_death)
        atexit.register(close_shared)
    return _SHARED


def close_shared() -> None:
    """Stop the shared helper, for a test or a process on its way out."""
    global _SHARED
    reader, _SHARED = _SHARED, None
    if reader is not None:
        reader.close()


def windows_now() -> list[Any]:
    """The windows a person could be looking at, read out of process on Windows."""
    if sys.platform != "win32":
        return []
    return shared_reader().windows()


def field_now() -> dict[str, Any] | None:
    """The focused field's text and caret, read out of process on Windows."""
    if sys.platform != "win32":
        return None
    return shared_reader().field()


def focused_now() -> int | None:
    """The focused control's handle, read out of process on Windows."""
    if sys.platform != "win32":
        return None
    return shared_reader().focused()


def focused_value_now() -> str | None:
    """What the focused control holds, read out of process on Windows."""
    if sys.platform != "win32":
        return None
    return shared_reader().focused_value()


def dump_now(path: str, title: str = "") -> dict[str, Any]:
    """Read a window and write it as JSON, out of process on Windows."""
    if sys.platform != "win32":
        from .uia_win import UiaReader

        reader = UiaReader()
        return dict(reader.dump(path, reader.window(title) if title else None))
    return shared_reader().dump(path, title)


def _log_death(death: dict[str, Any]) -> None:
    """Say it on stderr, where the app keeps the brain's log.

    The session's own reader also writes the death into the action journal, because a
    session is the thing a person asks what happened to. This reader belongs to no
    session, so a line on stderr is what it can honestly do - and the helper's own fault
    dump is on disk beside it (`reader_process.helper_log_path`).
    """
    print(f"elements: {death.get('sentence')}", file=sys.stderr, flush=True)
