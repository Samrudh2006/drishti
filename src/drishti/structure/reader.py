"""One way to ask for the screen's elements, whichever desktop this is.

The Windows reader was imported by name in four places, so on Linux each of those places
either failed at the import or said "Windows only", and `atspi_linux.py` - which is
written, has its own tests, and knows how to walk the accessibility bus - was imported by
nothing. A vocabulary that nothing fills is a feature that does not exist, however good
the module is.

So the platform choice lives here, in one place, and the callers ask for elements. The
readers do not return the same shape and are not meant to: `uia_win` builds `Element`s
directly, while `atspi_linux` and `ax_mac` return the dicts `tree_from_json` already
knows how to read, because those two were written against that shape from the start.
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
    if sys.platform == "darwin":
        from .ax_mac import elements as read_ax

        return tree_from_json(read_ax())
    raise ReaderUnavailable(
        f"reading the screen's elements is not implemented on {sys.platform}: "
        "the Windows reader needs UI Automation, the Linux one AT-SPI and the macOS one the AX API"
    )


def make_reader(platform: str | None = None) -> Any:
    """A reader object for this desktop: what a session holds and asks again.

    `read_elements` answers once. A session needs the same reader across a run, because
    its cache is held against the window the reader names.
    """
    which = platform or sys.platform
    if which == "win32":
        from .uia_win import UiaReader

        return UiaReader()
    if which.startswith("linux"):
        from .atspi_linux import AtspiReader

        return AtspiReader()
    if which == "darwin":
        from .ax_mac import AxReader

        return AxReader()
    raise ReaderUnavailable(
        f"there is no element reader for {which}: the Windows one needs UI Automation, "
        "the Linux one AT-SPI and the macOS one the AX API"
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
    if platform == "darwin":
        def read_ax(auto: Any = None, *, title_contains: str = "", max_depth: int | None = None) -> list[Element]:
            from .ax_mac import elements

            return tree_from_json(elements())

        return read_ax
    return None
