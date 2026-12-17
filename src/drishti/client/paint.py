"""The client's ink window: a picture of the ink over whatever is on screen.

The window is the pill's sibling in the ways that matter and different in one: it covers
the desktop instead of sitting at the bottom of it, it never takes a click or the focus,
and it is excluded from capture so the model never sees its own drawing and decides to act
on it. The painting call is the pill's own, so there is one way to put a layered picture
on screen.

`exclude_from_capture=False` exists for the check that has to photograph the ink: a
window that cannot be captured cannot be photographed, and the check's whole job is to
show the ink on a real screen.
"""

from __future__ import annotations

import sys
from typing import Any


MAX_VERBS = 200


class InkWindow:
    """One desktop-sized layered window that shows the ink, or nothing."""

    def __init__(self, *, dlls: Any = None, exclude_from_capture: bool = True) -> None:
        from drishti.pill import win as pill_win

        self._dlls = dlls or pill_win._dll
        self._hwnd: int | None = None
        self._class = "DrishtiInk"
        self._exclude = exclude_from_capture
        self._painted = 0

    def desktop(self) -> tuple[int, int, int, int]:
        """The virtual desktop: (x, y, width, height), origin included."""
        from . import dpi

        screen = dpi.desktop()
        return (screen.x, screen.y, screen.width, screen.height)

    def open(self) -> bool:  # pragma: no cover - Win32
        import ctypes

        from drishti.pill import win as pill_win

        if self._dlls is pill_win._dll and sys.platform != "win32":
            return False
        x, y, width, height = self.desktop()
        try:
            user32 = self._dlls("user32")
            kernel32 = self._dlls("kernel32")
            hinstance = int(kernel32.GetModuleHandleW(None) or 0)
            prototype = getattr(ctypes, "WINFUNCTYPE", None) or ctypes.CFUNCTYPE
            wndproc = prototype(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p)
            self._wndproc = wndproc(self._proc)
            # The class must carry THIS window's procedure. PillWindow._window_class
            # reads its own `_wndproc`, which is None on an instance that was never
            # opened: the class then registers a NULL procedure, Windows dispatches the
            # first message to address zero, and the process fails outright at
            # 0xC0000409 - which is what the first two runs of --ink-check did, after
            # printing the desktop and nothing else.
            host = pill_win.PillWindow(dlls=self._dlls)
            host._wndproc = self._wndproc
            wc = host._window_class(hinstance)
            wc.lpszClassName = self._class
            user32.RegisterClassW(ctypes.pointer(wc))
            style = (
                pill_win.WS_EX_LAYERED
                | pill_win.WS_EX_TRANSPARENT
                | pill_win.WS_EX_TOOLWINDOW
                | pill_win.WS_EX_TOPMOST
                | pill_win.WS_EX_NOACTIVATE
            )
            hwnd = int(
                user32.CreateWindowExW(style, self._class, "Drishti", pill_win.WS_POPUP, x, y, width, height, None, None, hinstance, None)
                or 0
            )
            if not hwnd:
                return False
            self._hwnd = hwnd
            if self._exclude:
                pill_win.PillWindow(dlls=self._dlls)._exclude_from_capture(hwnd)
            user32.ShowWindow(hwnd, pill_win.SW_SHOWNOACTIVATE)
            return True
        except Exception:
            return False

    def _proc(self, hwnd: Any, msg: Any, wparam: Any, lparam: Any) -> int:  # pragma: no cover - Win32
        """Hand unhandled messages back to Windows.

        The types are set explicitly, for the same reason the pill's own window
        procedure sets them: without argtypes ctypes reads lparam as a 32-bit int, a
        64-bit value from Windows then raises inside the callback, and a raise inside
        a WINFUNCTYPE callback fails the process outright. The first run of
        --ink-check died at 0xC0000409 here, having printed the desktop and nothing
        else: the window procedure is where it stopped, not the drawing.
        """
        import ctypes

        call = self._dlls("user32").DefWindowProcW
        try:
            call.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
            call.restype = ctypes.c_void_p
        except (AttributeError, TypeError):
            pass
        return int(call(hwnd, msg, wparam, lparam) or 0)

    def show(self, image: Any) -> None:  # pragma: no cover - Win32
        """Paint one picture, with its top-left at the desktop's origin."""
        import ctypes

        from drishti.pill import win as pill_win

        if self._hwnd is None:
            return
        gdi32 = self._dlls("gdi32")
        user32 = self._dlls("user32")
        width, height = image.size
        x, y, _, _ = self.desktop()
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
        self._painted += 1

    def clear(self) -> None:  # pragma: no cover - Win32
        from PIL import Image

        if self._hwnd is not None:
            self.show(Image.new("RGBA", self.desktop()[2:], (0, 0, 0, 0)))

    def close(self) -> None:  # pragma: no cover - Win32
        if self._hwnd is not None:
            self._dlls("user32").DestroyWindow(self._hwnd)
            self._hwnd = None


class Ink:
    """The drawing layer the dispatcher hands a draw line to."""

    def __init__(self, window: InkWindow | None = None, *, frame: tuple[int, int] | None = None) -> None:
        self.window = window or InkWindow()
        self.frame = frame
        self.lines = 0

    def draw(self, line: str) -> dict[str, Any]:
        """Paint one drawing line and say what happened, in one sentence."""
        from drishti.client import ink as ink_module

        text = (line or "").strip()
        if not text:
            raise ValueError("the drawing line is empty")
        if self.window._hwnd is None and not self.window.open():
            raise ValueError("the ink window could not be opened on this machine")
        screen = self.window.desktop()
        frame = self.frame or (screen[2], screen[3])
        planned = ink_module.plan(text, frame=frame, screen=screen)
        if planned is None:
            raise ValueError("that line is a sentence, not a drawing")
        if isinstance(planned, ink_module.Refused):
            raise ValueError(planned.reason + (f": {planned.detail}" if planned.detail else ""))
        if self.lines >= MAX_VERBS:
            self.window.clear()
            self.lines = 0
        image = ink_module.render(planned, (screen[2], screen[3]))
        self.window.show(image)
        self.lines += 1
        return {"via": "ink", "drawn": planned.verb, "lines": self.lines}
