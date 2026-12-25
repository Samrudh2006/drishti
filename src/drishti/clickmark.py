"""Showing the click mark where the click is about to land, and taking it away.

The mark itself is `pill.point` - a picture and the pixel in it that must sit on the
aim point. Where that pixel goes on screen is `bridge.screen_point`, which is the
same arithmetic the click uses. This module is only the join: ask for the point,
place the picture, fade it out.

It owns no coordinates. If either half cannot answer, nothing is drawn, because a
mark in the wrong place is worse than no mark: it would say the click went
somewhere it did not.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

from .engine import bridge
from .pill import point as mark_module
from .pill import win as pill_win
from drishti import win_signatures

__all__ = ["ClickMarker", "MarkWindow", "mark_window"]


@dataclass
class ClickMarker:
    """Puts the mark on screen for one click and fades it.

    `show` and `hide` are the window: a layered, click-through window in the
    product and a recorder in a test. `displays` and `scale_for` answer where the
    monitors are and how big the mark should be on each, so this class never asks
    Windows anything itself.
    """

    show: Callable[[Any, int, int], None]
    hide: Callable[[], None]
    displays: Callable[[], Sequence[Any]]
    scale_for: Callable[[int], float] = lambda display: 1.0
    clock: Callable[[], float] = time.monotonic
    shown_at: float | None = field(default=None, init=False)
    visible: bool = field(default=False, init=False)
    drew: int = field(default=0, init=False)

    def place(self, aim: dict[str, int] | None) -> tuple[int, int, float] | None:
        """Where the picture's top-left goes, and at what scale, or None to draw nothing."""
        point = bridge.screen_point(aim, self.displays())
        if point is None or aim is None:
            return None
        mark = mark_module.click_mark(self.scale_for(int(aim.get("display", 0))))
        return point[0] - mark.tip[0], point[1] - mark.tip[1], mark.scale

    def flash(self, aim: dict[str, int] | None) -> bool:
        """Show the mark for one click. False means nothing was drawn, and why is not a guess."""
        placed = self.place(aim)
        if placed is None:
            return False
        x, y, scale = placed
        mark = mark_module.click_mark(scale)
        self.show(mark.image, x, y)
        self._aim = aim
        self.shown_at = self.clock()
        self.visible = True
        self.drew += 1
        return True

    def alpha(self) -> float:
        if self.shown_at is None:
            return 0.0
        return mark_module.fade_alpha((self.clock() - self.shown_at) * 1000.0)

    def tick(self) -> None:
        """Repaint at the current opacity, and take the mark down when it is gone."""
        if not self.visible or self.shown_at is None:
            return
        alpha = self.alpha()
        if alpha <= 0.0:
            self.hide()
            self.visible = False
            self.shown_at = None
            return
        if alpha >= 1.0:
            return
        placed = self.place(self._aim)
        if placed is None:  # pragma: no cover - the monitors changed under us
            self.hide()
            self.visible = False
            return
        x, y, scale = placed
        self.show(mark_module.faded(mark_module.click_mark(scale), alpha).image, x, y)

    _aim: dict[str, int] | None = field(default=None, init=False)


class MarkWindow:
    """The mark's own window: layered, click-through, and never in the frame.

    It is a sibling of the pill's window rather than the same object, because the
    two are opposites: the pill sits at the bottom of the screen and is sized by its
    theme, while this one goes wherever the point is and is as big as the mark. It
    reuses the pill's painting call and its style bits, so there is one way to put a
    layered picture on screen and one place that decides the window is excluded from
    capture.

    Unexecuted off Windows: every call in here is a Win32 call.
    """

    def __init__(self, dlls: Any = None) -> None:
        self._dlls = dlls or pill_win._dll
        self._hwnd: int | None = None
        self._class = ""
        self._class_registered = False
        self._hinstance: int | None = None
        self._wndproc: Any = None
        self._def_proc: Any = None

    def open(self, width: int = 64, height: int = 64) -> bool:  # pragma: no cover - Win32
        import ctypes

        if self._dlls is pill_win._dll and not pill_win._on_windows():
            return False
        try:
            user32 = self._dlls("user32")
            kernel32 = self._dlls("kernel32")
            win_signatures.declare(user32, "user32")
            win_signatures.declare(kernel32, "kernel32")
            hinstance = int(kernel32.GetModuleHandleW(None) or 0)
            prototype = getattr(ctypes, "WINFUNCTYPE", None) or ctypes.CFUNCTYPE
            wndproc = prototype(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p)
            self._wndproc = wndproc(self._proc)
            # The class carries THIS window's procedure. It used to be built from a
            # throwaway PillWindow, whose `_wndproc` is None, so the class was registered
            # with a null window procedure and the window it made could not be created.
            wc = pill_win.PillWindow(dlls=self._dlls)._window_class(hinstance)
            wc.lpfnWndProc = ctypes.cast(self._wndproc, ctypes.c_void_p).value
            self._class = pill_win.unique_class_name("DrishtiClickMark")
            wc.lpszClassName = self._class
            user32.RegisterClassW(ctypes.pointer(wc))
            self._class_registered = True
            self._hinstance = hinstance
            pill_win.keep_class_proc(self._class, self._wndproc)
            style = (
                pill_win.WS_EX_LAYERED
                | pill_win.WS_EX_TRANSPARENT
                | pill_win.WS_EX_TOOLWINDOW
                | pill_win.WS_EX_TOPMOST
                | pill_win.WS_EX_NOACTIVATE
            )
            # Resolved here, once, so the window procedure below does no lookup: it runs
            # inside DispatchMessageW, on the message pump.
            self._def_proc = user32.DefWindowProcW
            hwnd = int(
                user32.CreateWindowExW(
                    style, self._class, "Drishti", pill_win.WS_POPUP, 0, 0, width, height, None, None, hinstance, None
                )
                or 0
            )
            if not hwnd:
                return False
            self._hwnd = hwnd
            user32.ShowWindow(hwnd, pill_win.SW_SHOWNOACTIVATE)
            return True
        except Exception:
            return False

    def _proc(self, hwnd: Any, msg: Any, wparam: Any, lparam: Any) -> int:  # pragma: no cover - Win32
        """The window procedure: every message goes straight back, and nothing else.

        The mark handles no message of its own - it is a picture - so this is the whole of
        it. DefWindowProcW is held on the object from `open`, because a window procedure
        runs inside the message pump and looks nothing up there.
        """
        return int(self._def_proc(hwnd, msg, wparam, lparam) or 0)

    def show(self, image: Any, x: int, y: int) -> None:  # pragma: no cover - Win32
        """Paint the mark with its top-left at (x, y), in virtual-screen pixels."""
        import ctypes

        if self._hwnd is None:
            return
        gdi32 = self._dlls("gdi32")
        user32 = self._dlls("user32")
        width, height = image.size
        screen_dc = int(user32.GetDC(None) or 0)
        mem_dc = int(gdi32.CreateCompatibleDC(screen_dc) or 0)
        info = pill_win.BITMAPINFOHEADER()
        info.biSize = ctypes.sizeof(pill_win.BITMAPINFOHEADER)
        info.biWidth = width
        info.biHeight = -height
        info.biPlanes = 1
        info.biBitCount = 32
        bitmap = int(gdi32.CreateDIBSection(mem_dc, ctypes.pointer(info), 0, None, None, 0) or 0)
        gdi32.SelectObject(mem_dc, bitmap)
        payload = pill_win.to_premultiplied_bgra(image)
        gdi32.SetBitmapBits(bitmap, len(payload), payload)
        blend = pill_win.BLENDFUNCTION(pill_win.AC_SRC_OVER, 0, 255, pill_win.AC_SRC_ALPHA)
        user32.UpdateLayeredWindow(
            self._hwnd,
            screen_dc,
            ctypes.pointer(pill_win.POINT(int(x), int(y))),
            ctypes.pointer(pill_win.SIZE(width, height)),
            mem_dc,
            ctypes.pointer(pill_win.POINT(0, 0)),
            0,
            ctypes.pointer(blend),
            pill_win.ULW_ALPHA,
        )
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(mem_dc)
        user32.ReleaseDC(None, screen_dc)

    def hide(self) -> None:  # pragma: no cover - Win32
        if self._hwnd is not None:
            self._dlls("user32").ShowWindow(self._hwnd, 0)  # SW_HIDE

    def close(self) -> None:  # pragma: no cover - Win32
        if self._hwnd is not None:
            self._dlls("user32").DestroyWindow(self._hwnd)
            self._hwnd = None
        if self._class_registered and self._hinstance is not None:
            # The class goes with the window. A class left registered keeps the address of
            # a window procedure that dies with this object, and the next mark to open would
            # be a call into freed memory.
            pill_win.release_class(self._dlls("user32"), self._class, self._hinstance)
            self._class_registered = False
            self._hinstance = None


def mark_window(dlls: Any = None) -> ClickMarker | None:
    """The marker the product uses: the mark's own window, or None off Windows."""
    window = MarkWindow(dlls)
    size = mark_module.click_mark(1.0).image.size
    if not window.open(size[0] * 2, size[1] * 2):
        return None
    return ClickMarker(
        show=lambda image, x, y: window.show(image, x, y),
        hide=window.hide,
        displays=lambda: _monitors(),
        scale_for=_scale_for,
    )


def _monitors() -> list[Any]:  # pragma: no cover - Win32
    try:
        from drishti.capture.displays_win import list_displays

        return list_displays()
    except Exception:
        return []


def _scale_for(display: int) -> float:  # pragma: no cover - Win32
    """The monitor's DPI scale, read from Windows rather than assumed.

    The vendored display list reports 1.0 for every monitor, so it cannot answer
    this; the mark has to be drawn at the size the person's screen implies.
    """
    try:
        import ctypes

        shcore = pill_win._dll("shcore")  # the same typed loader the pill uses
        dpi_x = ctypes.c_uint()
        dpi_y = ctypes.c_uint()
        monitors = _monitors()
        chosen = next((m for m in monitors if getattr(m, "display_id", 0) == display), None)
        if chosen is None:
            return 1.0
        hmon = ctypes.c_void_p(0)  # 0: the primary monitor
        if shcore.GetDpiForMonitor(hmon, 0, ctypes.byref(dpi_x), ctypes.byref(dpi_y)) != 0:
            return 1.0
        return float(dpi_x.value) / 96.0
    except Exception:
        return 1.0
