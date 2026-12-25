"""The indicator window as a Windows overlay: click-through, and invisible to capture.

Two problems this solves, and the second is the one that bites:

1. Click-through: the strip must not swallow a click meant for the app under it,
   and must never take focus, or the agent's own typing lands in the indicator.
2. Capture exclusion: if the indicator is in the frame, the model sees its own
   status text, and a model that reads "thinking" on screen can decide to act on
   it. `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)` keeps it out of every
   capture path (BitBlt, DXGI and WGC all honour it).

The style bits and the affinity constant are Windows API values. The idea of
excluding the overlay from capture comes from cua's published delivery contract
(credited in CREDITS); the code here is ours. The composition logic is pure so
it can be tested anywhere.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import Any
from drishti import win_signatures

IS_WIN = sys.platform == "win32"

GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOOLWINDOW = 0x00000080

WDA_NONE = 0x00000000
WDA_MONITOR = 0x00000001
WDA_EXCLUDEFROMCAPTURE = 0x00000011


def _windll() -> Any:
    """ctypes.windll behind a typed shim, so this imports off Windows."""
    from ctypes import windll  # type: ignore[attr-defined]

    return windll


def overlay_style(current: int = 0) -> int:
    """The extended style an indicator window needs, on top of what it has."""
    return current | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW


def has_overlay_style(style: int) -> bool:
    required = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
    return (style & required) == required


@dataclass(frozen=True)
class Applied:
    hwnd: int
    style: int
    excluded: bool
    # How the window is kept out of capture: "excluded" (removed from the frame),
    # "blanked" (a black rectangle where it was), "cleared" (a caller asked for a
    # capturable window and the affinity was cleared), or "none" (exclusion was asked
    # for and Windows refused both mechanisms, so the window is still in the frame).
    exclusion: str = "excluded"

    @property
    def click_through(self) -> bool:
        return has_overlay_style(self.style)

    @property
    def ok(self) -> bool:
        return self.click_through and self.excluded


def apply(hwnd: int, *, exclude: bool = True) -> Applied:  # pragma: no cover - Windows API
    """Make `hwnd` click-through, no-activate, out of the taskbar, and uncapturable.

    `exclude=False` makes it capturable again, by clearing the affinity outright.
    """
    if not IS_WIN:
        raise OSError("window styles are a Windows API")
    if not hwnd:
        raise ValueError("apply() needs a window handle")
    user32 = _windll().user32
    win_signatures.declare(user32, "user32")
    current = int(user32.GetWindowLongW(hwnd, GWL_EXSTYLE) or 0)
    style = overlay_style(current)
    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
    # `exclude=False` clears the affinity; it does not skip the call. Skipping left a
    # window that was already excluded still excluded, so the one thing a caller asks
    # for with False - a capturable window - silently did not happen. The clear is
    # what the evidence path uses, and it is always followed by setting the exclusion
    # again: the model must never be able to photograph our own overlay.
    if exclude:
        # WDA_EXCLUDEFROMCAPTURE is the one that takes the window out of the frame, and
        # Windows refuses it on 10 before 2004, on 8.1, and in some virtual and remote
        # sessions. WDA_MONITOR is the older mechanism: it leaves a black rectangle
        # where the window was instead of its pixels, which still keeps our status text
        # out of the frame the model decides on. Falling back to it is the difference
        # between an overlay that is out of the frame and one that is silently in it,
        # because nothing checked this return value at either call site.
        exclusion = "none"
        if user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE):
            exclusion = "excluded"
        elif user32.SetWindowDisplayAffinity(hwnd, WDA_MONITOR):
            exclusion = "blanked"
    else:
        exclusion = "cleared" if user32.SetWindowDisplayAffinity(hwnd, WDA_NONE) else "none"
    return Applied(
        hwnd=hwnd,
        style=int(user32.GetWindowLongW(hwnd, GWL_EXSTYLE)),
        excluded=exclusion in ("excluded", "blanked"),
        exclusion=exclusion,
    )


def top_level(hwnd: int) -> int:  # pragma: no cover - Windows API
    """Tk gives a child handle; the styles belong on the top-level window."""
    if not IS_WIN:
        raise OSError("window handles are a Windows API")
    user32 = _windll().user32
    win_signatures.declare(user32, "user32")
    parent = int(user32.GetParent(hwnd) or 0)
    return parent or hwnd


def failure_note(applied: Applied | None, who: str) -> str:
    """One line for the log when the overlay is not what it has to be. Empty when it is.

    None means the overlay was never applicable here (not Windows), which is not a
    failure and says nothing. Anything else that is not `ok` means the window is in the
    frame the model decides on, or swallowing clicks meant for the app under it, and a
    person should be able to find that out from the log instead of from the model
    reading its own status text back to them.
    """
    if applied is None or applied.ok:
        return ""
    if applied.exclusion.startswith("failed"):
        return f"{who}: the overlay could not be applied ({applied.exclusion[7:].strip() or 'unknown'})"
    if not applied.excluded:
        return f"{who}: the window is not out of capture (exclusion={applied.exclusion}), so the model can see it"
    return f"{who}: the window is not click-through, so it can swallow a click meant for the app under it"


def prepare_tk_window(root: Any, *, exclude: bool = True) -> Applied | None:
    """Call after the Tk window exists.

    None when the overlay does not apply here (not Windows). A window that could not be
    prepared comes back as a result with `ok` false and the reason in `exclusion`, so a
    caller can say so instead of reporting the same silence as "nothing to do".
    """
    if not IS_WIN:
        return None
    try:
        root.update_idletasks()
        hwnd = top_level(int(root.winfo_id()))
        return apply(hwnd, exclude=exclude)
    except Exception as exc:
        return Applied(hwnd=0, style=0, excluded=False, exclusion=f"failed: {type(exc).__name__}: {exc}"[:200])
