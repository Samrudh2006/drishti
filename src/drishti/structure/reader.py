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

What this does not do yet: `UiaReader` (the live, window-scoped reader the brain uses
while a session is running) has no AT-SPI counterpart, so the places that need a reader
object rather than a list still name the Windows one. That is a separate job with a real
shape of its own, and it is not pretended to be done here.
"""

from __future__ import annotations

import sys
from typing import Any, Callable

from .elements import Element, tree_from_json


class ReaderUnavailable(RuntimeError):
    """No element reader exists for this desktop."""


def read_elements(auto: Any = None, *, title_contains: str = "", max_depth: int | None = None) -> list[Element]:
    """The focused window's elements, from whichever reader this desktop has."""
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


def make_reader(platform: str | None = None, *, timeout_s: float | None = None) -> Any:
    """A reader object for this desktop: what a session holds and asks again.

    `read_elements` answers once. A session needs the same reader across a run, because
    its cache is held against the window the reader names.
    """
    which = platform or sys.platform
    if which == "win32":
        from .uia_win import UiaReader

        return UiaReader(timeout_s=timeout_s)
    if which.startswith("linux"):
        from .atspi_linux import AtspiReader

        return AtspiReader()
    raise ReaderUnavailable(
        f"there is no element reader for {which}: the Windows one needs UI Automation "
        "and the Linux one needs AT-SPI"
    )


def reader_for(platform: str) -> Callable[..., list[Element]] | None:
    """The function a platform would use, or None. Kept apart so it can be asked."""
    if platform == "win32":
        from .uia_win import read_elements as read_windows

        return read_windows
    if platform.startswith("linux"):
        def read_atspi(auto: Any = None, *, title_contains: str = "", max_depth: int | None = None) -> list[Element]:
            from .atspi_linux import elements

            return tree_from_json(elements())

        return read_atspi
    return None
