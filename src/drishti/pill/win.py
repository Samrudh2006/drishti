"""Putting the pill on a Windows desktop without taking anything from the user.

Four properties matter here, and each one is a window style rather than a
promise:

* **It does not take focus by appearing.** `SW_SHOWNOACTIVATE` and `SWP_NOACTIVATE`, so
  the panel does not steal the keyboard from the app a run is driving just by being
  painted.
* **It does take focus when the person presses it.** The panel is the product's entry
  surface, and a surface that cannot be pressed or typed into is a picture. It was
  click-through (`WS_EX_TRANSPARENT`) and never-activating (`WS_EX_NOACTIVATE`) for as
  long as it was only a status line; on v0.1.4 a person installed it, saw the panel, and
  said it looked like a static image, which is exactly what those two flags make.
  A window built with `interactive=False` keeps the old behaviour for a surface that only
  shows state.
* **It never appears in its own capture.** `SetWindowDisplayAffinity` with
  `WDA_EXCLUDEFROMCAPTURE`, falling back to `WDA_MONITOR` on older builds, so
  every capture path - ours, PrintWindow, BitBlt, Desktop Duplication - leaves
  the pill out. The model cannot see its own status line.
* **It floats.** `WS_EX_TOPMOST` and `SetWindowPos(HWND_TOPMOST)`.

Per-pixel alpha comes from `UpdateLayeredWindow`, which is what lets the rounded
pill sit on the desktop with clean corners instead of a black rectangle.

The DLL calls are injected (`dlls=`), so the call sequence and the pixel
conversion are tested here on Linux; what Windows does with them is unexecuted
until the first Windows run.
"""

from __future__ import annotations

import itertools
import os
import time

import ctypes
from collections import deque
from ctypes import wintypes
import sys
from pathlib import Path
from typing import Any, Callable

from PIL import Image, ImageChops

from .hit import EYE
from .theme import PillTheme

WM_MOUSEACTIVATE = 0x0021
WM_LBUTTONDOWN = 0x0201
WM_MOUSEMOVE = 0x0200
WM_LBUTTONUP = 0x0202
# How far the pointer has to travel before a press on the eye is a drag. Under this it
# is a press that did nothing, which is what the eye's own press is for: a person who
# taps the eye to wake the surface must not find it has crept two pixels sideways.
DRAG_SLOP = 3
IDC_ARROW = 32512
IDC_SIZEALL = 32646
MA_NOACTIVATE = 3
MA_ACTIVATE = 1
WM_KEYDOWN = 0x0100
WM_CLOSE = 0x0010

# The messages the window procedure queues instead of acting on. Everything that follows
# from one of them - a press moving the window to the front, a hover, a drag, a key, a
# dismissal - happens in `deliver`, on the pump thread, after DispatchMessageW has
# returned. A window procedure runs inside the message pump: a fault in there takes the
# process down, and a slow one freezes the surface the person is looking at.
_DEFERRED = frozenset({WM_LBUTTONDOWN, WM_MOUSEMOVE, WM_LBUTTONUP, WM_KEYDOWN, WM_CLOSE})


def _def_proc(user32: Any) -> Any:
    """`DefWindowProcW` with its signature pinned, or None when the backend has none.

    The types are set explicitly: without them ctypes converts lparam as a 32-bit int, and
    a 64-bit value from Windows raises OverflowError inside the window procedure. The
    window then opens and never paints, which looks like a rendering bug rather than a
    calling-convention one. Pinned once, when the window is built, so the procedure itself
    does no lookup.
    """
    call = getattr(user32, "DefWindowProcW", None)
    if call is None:
        return None
    try:
        call.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
        call.restype = ctypes.c_void_p
    except (AttributeError, TypeError):
        # A test seam's callable has no ctypes metadata; it needs none.
        pass
    return call
SW_HIDE = 0
VK_ESCAPE = 0x1B
PM_REMOVE = 1
IMDT_MOUSE = 2
IMO_HARDWARE = 1

WS_POPUP = 0x80000000
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008
WS_EX_NOACTIVATE = 0x08000000
SW_SHOWNOACTIVATE = 4
HWND_TOPMOST = -1
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
ULW_ALPHA = 0x00000002
AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01
WDA_NONE = 0x0
WDA_MONITOR = 0x1
SPI_GETWORKAREA = 0x0030  # SystemParametersInfo: the screen without the taskbar
WDA_EXCLUDEFROMCAPTURE = 0x11

DllLoader = Callable[[str], Any]

_DLLS: dict[str, Any] = {}


class WindowUnavailable(RuntimeError):
    """The pill cannot be put on screen here."""


class INPUT_MESSAGE_SOURCE(ctypes.Structure):
    _fields_ = [("device_type", ctypes.c_int), ("origin_id", ctypes.c_int)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", ctypes.c_uint32),
        ("biWidth", ctypes.c_int32),
        ("biHeight", ctypes.c_int32),
        ("biPlanes", ctypes.c_uint16),
        ("biBitCount", ctypes.c_uint16),
        ("biCompression", ctypes.c_uint32),
        ("biSizeImage", ctypes.c_uint32),
        ("biXPelsPerMeter", ctypes.c_int32),
        ("biYPelsPerMeter", ctypes.c_int32),
        ("biClrUsed", ctypes.c_uint32),
        ("biClrImportant", ctypes.c_uint32),
    ]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_ubyte),
        ("BlendFlags", ctypes.c_ubyte),
        ("SourceConstantAlpha", ctypes.c_ubyte),
        ("AlphaFormat", ctypes.c_ubyte),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_int32), ("y", ctypes.c_int32)]


class SIZE(ctypes.Structure):
    _fields_ = [("cx", ctypes.c_int32), ("cy", ctypes.c_int32)]


def _point(lparam: int) -> tuple[int, int]:
    """A mouse message's position, as the two signed 16-bit halves Windows packs it in."""
    return int(ctypes.c_int16(lparam).value), int(ctypes.c_int16(lparam >> 16).value)


def _on_windows() -> bool:
    return sys.platform == "win32"


def _dll(name: str) -> Any:
    cached = _DLLS.get(name)
    if cached is not None:
        return cached
    if not _on_windows():
        raise WindowUnavailable(f"{name} is Windows-only")
    loader = getattr(ctypes, "WinDLL", None)
    if loader is None:
        raise WindowUnavailable(f"{name} needs a Windows ctypes build")
    _DLLS[name] = loader(name, use_last_error=True)
    return _DLLS[name]


def has_input_desktop() -> bool:
    """Whether this thread is on the desktop that can receive the person's input."""
    if not _on_windows():
        return False
    try:
        user32, kernel32 = _dll("user32"), _dll("kernel32")
        session = wintypes.DWORD()
        if (
            not kernel32.ProcessIdToSessionId(kernel32.GetCurrentProcessId(), ctypes.byref(session))
            or not session.value
        ):
            return False  # services in session 0 cannot show a person a window
        user32.OpenInputDesktop.restype = wintypes.HANDLE
        user32.GetThreadDesktop.restype = wintypes.HANDLE
        opened = user32.OpenInputDesktop(0, False, 0x0001)  # DESKTOP_READOBJECTS
        if not opened:
            return False

        def name(handle: Any) -> str:
            buffer = ctypes.create_unicode_buffer(256)
            if user32.GetUserObjectInformationW(ctypes.c_void_p(handle), 2, buffer, ctypes.sizeof(buffer), None):
                return str(buffer.value)
            return ""

        try:
            thread = user32.GetThreadDesktop(kernel32.GetCurrentThreadId())
            active = name(opened)
            return bool(thread and active and active.casefold() == name(thread).casefold())
        finally:
            user32.CloseDesktop(ctypes.c_void_p(opened))
    except (OSError, AttributeError, WindowUnavailable):
        return False


def to_premultiplied_bgra(image: Image.Image) -> bytes:
    """The byte order UpdateLayeredWindow wants: premultiplied BGRA, top-down.

    Premultiplied, not straight alpha: a straight-alpha buffer renders the pill's
    soft shadow as a grey halo on Windows.
    """
    rgba = image.convert("RGBA")
    red, green, blue, alpha = rgba.split()
    # Multiplying by the alpha channel is the premultiply, and PIL does it in C:
    # the loop this replaced ran over every byte in Python, 6.6 ms for a 420x64
    # pill against 0.4 ms here, which is the difference between a frame clock that
    # is affordable and one that costs a quarter of a core.
    return Image.merge(
        "RGBA",
        (
            ImageChops.multiply(blue, alpha),
            ImageChops.multiply(green, alpha),
            ImageChops.multiply(red, alpha),
            alpha,
        ),
    ).tobytes()


# A registered window class keeps the address of its window procedure for as long as the
# class exists, and native code calls that address on the message pump's thread - where
# there is no Python frame, so a call into a freed trampoline is an access violation that
# takes the process with it. Two things follow, and both are here rather than at each call
# site: a class name has to be one no other window can be using, and the procedure has to
# outlive the class.
#
# The class name used to be built from id(self). CPython reuses an id once the object that
# held it is freed, so a second window could be handed the first one's class name, and with
# it a registration whose window procedure had already been freed along with that object.
_CLASS_SERIAL = itertools.count(1)
_LIVE_PROCS: dict[str, Any] = {}


def unique_class_name(prefix: str) -> str:
    """A window class name nothing else in this process can be using."""
    return f"{prefix}-{os.getpid()}-{next(_CLASS_SERIAL)}"


def keep_class_proc(class_name: str, proc: Any) -> None:
    """Hold a window procedure for as long as its class is registered."""
    _LIVE_PROCS[class_name] = proc


def release_class(user32: Any, class_name: str, hinstance: int) -> None:
    """Unregister a class and let go of the procedure it was pointing at."""
    _LIVE_PROCS.pop(class_name, None)
    user32.UnregisterClassW(class_name, hinstance)


class PillWindow:
    """A layered, never-activating window that shows one image."""

    name = "pill"

    def __init__(
        self, theme: PillTheme | None = None, dlls: DllLoader | None = None, *, interactive: bool = False
    ) -> None:
        self.theme = theme or PillTheme()
        self._mem_dc = 0
        self._bitmap = 0
        self._buffer_size: tuple[int, int] | None = None
        self._window_size: tuple[int, int] | None = None
        self._dlls: DllLoader = dlls or _dll
        self._hwnd: int | None = None
        self._class_name = ""
        self._class_registered = False
        self._hinstance: int | None = None
        self._interactive = interactive
        self._decision: tuple[dict[bool, tuple[int, int, int, int]], float, int] | None = None
        self.answer: bool | None = None
        # What produced the answer, so it can be carried to the brain instead of a bare
        # "yes". Windows attested the message's origin in `_click`; that reading is the
        # only thing that separates a person's click from a client answering itself.
        self.decision: dict[str, Any] | None = None
        # The moment the question was painted, on the same monotonic clock as `at`, so
        # an input from before the question can be told apart from an answer to it.
        self.shown_at: float | None = None
        self._wndproc: Any = None
        # What the window procedure queued, drained by the thread that pumps. The
        # procedure itself does nothing with a message but put it here.
        self._inbox: deque[tuple[int, int, int]] = deque()
        # DefWindowProcW, resolved once. A procedure cannot look anything up.
        self._def_proc: Any = None
        try:
            self._def_proc = _def_proc(self._dlls("user32"))
        except Exception:
            self._def_proc = None
        self.calls: list[str] = []
        # What a press on the panel does, and what a key does, decided by the caller: the
        # window knows where the rows are, not what pressing one means.
        self.on_click: Callable[[str], None] | None = None
        self.on_key: Callable[[int], None] | None = None
        # A press of Esc, Alt+F4 or the window's own close box. The window hides first and
        # then says so: a surface a person cannot dismiss is worse than one that never
        # opened, and v0.1.4 shipped one that could not be dismissed at all.
        self.on_dismiss: Callable[[], None] | None = None
        self._hidden = False
        # The geometry of the last frame painted. A press is answered from this rather
        # than from a guess, so the target cannot drift from the picture.
        self._geometry: dict[str, Any] | None = None
        # Where the person put the eye: its own top-left on the desktop, not the
        # window's. The window changes width and height as the surface opens, and the
        # eye must not, so the spot that is remembered is the eye's.
        self._anchor: tuple[int, int] | None = None
        # The file the spot is kept in, from the caller: the client's own state folder.
        self._place: Path | None = None
        # A drag in progress: the cursor where the press landed, and the anchor it
        # started from. None between drags.
        self._drag: tuple[int, int, int, int] | None = None
        self._dragged = False
        # The size of the frame on screen, so a drag can move the window without
        # repainting it: UpdateLayeredWindow has already put the picture there.
        self._frame: tuple[int, int] | None = None
        # Where the eye was dropped, for the caller that wants to hear about it.
        self.on_moved: Callable[[int, int], None] | None = None

    # -- placement ---------------------------------------------------------

    def _work_area(self) -> tuple[int, int, int, int] | None:
        """The screen without the taskbar, which is where the pill may sit.

        The bottom margin is measured from the work area, not the screen: on
        Windows the taskbar is part of the screen, so a pill placed 72px above
        the screen's bottom edge lands on top of the taskbar.
        """
        try:
            user32 = self._dlls("user32")
            rect = wintypes.RECT()
            if user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
                return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
        except Exception:
            return None
        return None

    def position(
        self,
        screen_width: int,
        screen_height: int,
        height: int | None = None,
        width: int | None = None,
        eye: tuple[float, float] | None = None,
    ) -> tuple[int, int]:
        """Where to put this frame, inside the work area, for the size being painted.

        Two placements, and the difference is whether the person has moved the eye:

        * Untouched, the frame sits top centre, `margin_top` below the top of the work
          area, which is where it has always been.
        * Once the eye has been dragged, the frame is placed around the eye's own
          remembered spot, so the eye is where it was put whatever the surface is
          doing. The spot is the eye's, not the window's, because the window's width
          and height change as the surface opens and the eye does not.

        Both placements then keep the whole frame inside the work area, top edge first
        because that is where the surface lives, then the bottom for a work area too
        short to give it its margin at all. Near an edge that last clamp wins over the
        remembered spot: the frame is pulled inside and the eye comes with it, because
        a card half off the screen is worse than an eye a few pixels from where it was
        dropped, and the eye is still fully on screen either way.
        """
        # The width and height of the frame about to be painted, not the theme's:
        # the surface is the eye's own box at rest and opens to its full width when
        # there is something to say, and centring the window on the theme's width
        # would put the resting eye 130px off centre and then slide it as it opened.
        width = max(1, int(self.theme.px_width if width is None else width))
        painted = max(1, int(self.theme.px_height if height is None else height))
        work = self._work_area()
        left, top, right, bottom = work if work is not None else (0, 0, screen_width, screen_height)
        margin = int(round(self.theme.margin_top * self.theme.scale))
        if self._anchor is not None:
            eye_w, eye_h = self.theme.px_eye()
            # The eye's own offset inside the frame, from the geometry that was painted
            # when the caller had it; the theme's numbers otherwise.
            eye_x, eye_y = eye if eye is not None else ((width - eye_w) / 2, float(self._rest_offset()))
            ax = min(max(int(self._anchor[0]), left), max(left, right - eye_w))
            ay = min(max(int(self._anchor[1]), top), max(top, bottom - eye_h))
            x = int(round(ax - eye_x))
            y = int(round(ay - eye_y))
        else:
            x = max(left, min((screen_width - width) // 2, max(left, right - width)))
            y = top + margin
        x = max(left, min(x, max(left, right - width)))
        y = min(y, bottom - painted)
        y = max(y, top)
        return (x, y)

    def _rest_offset(self) -> int:
        """The eye's own distance from the top of the frame, which is the same in every state."""
        return int(round(self.theme.rest_margin * self.theme.scale))

    # -- where the eye was left -------------------------------------------

    def set_place(self, path: Path) -> None:
        """Keep the eye's spot in this file, and take the spot it holds, if any."""
        from .face import restore

        self._place = path
        screen = _screen_size(self)
        eye_w, eye_h = self.theme.px_eye()
        self._anchor = restore(path, eye_w, eye_h, screen[0], screen[1])

    def anchor(self) -> tuple[int, int] | None:
        """The eye's own top-left on the desktop, or None while it has not been moved."""
        return self._anchor

    def set_anchor(self, x: int, y: int) -> None:
        """Put the eye here, without saving: the caller decides whether a spot is kept."""
        self._anchor = (int(x), int(y))

    def style(self) -> int:
        """The window's extended style.

        An interactive window is the panel: it takes clicks, so it must not be
        `WS_EX_TRANSPARENT`, and it must be able to take the keyboard, so it must not be
        `WS_EX_NOACTIVATE`. A window built for display only keeps both, which is what the
        pill was before it became the way into the product.
        """
        passive = 0 if self._interactive else (WS_EX_TRANSPARENT | WS_EX_NOACTIVATE)
        return WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_TOPMOST | passive

    # -- window lifecycle --------------------------------------------------

    def open(self, width: int = 1920, height: int = 1080) -> int:
        # A custom DLL loader is the test seam: with one injected, the calls are
        # exercised anywhere. The real loader only exists on Windows.
        if self._dlls is _dll and not _on_windows():
            raise WindowUnavailable("the pill needs Windows")
        user32 = self._dlls("user32")
        kernel32 = self._dlls("kernel32")
        if self._dlls is _dll:
            kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
            kernel32.GetModuleHandleW.restype = wintypes.HMODULE
            user32.CreateWindowExW.argtypes = [
                wintypes.DWORD,
                wintypes.LPCWSTR,
                wintypes.LPCWSTR,
                wintypes.DWORD,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                wintypes.HWND,
                wintypes.HMENU,
                wintypes.HINSTANCE,
                wintypes.LPVOID,
            ]
            user32.CreateWindowExW.restype = wintypes.HWND
            user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
        hinstance = int(kernel32.GetModuleHandleW(None) or 0)
        # WINFUNCTYPE exists on Windows only; CFUNCTYPE is the same calling
        # convention for the fake-DLL tests that run elsewhere.
        prototype = getattr(ctypes, "WINFUNCTYPE", None) or ctypes.CFUNCTYPE
        WNDPROC = prototype(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p)
        self._wndproc = WNDPROC(self._default_proc)
        self._class_name = unique_class_name("DrishtiPillWindow")
        wc = self._window_class(hinstance)
        user32.RegisterClassW(ctypes.pointer(wc))
        self._class_registered = True
        keep_class_proc(self._class_name, self._wndproc)
        self._hinstance = hinstance
        x, y = self.position(width, height)
        hwnd = int(
            user32.CreateWindowExW(
                self.style(),
                self._class_name,
                "Drishti",
                WS_POPUP,
                x,
                y,
                self.theme.px_width,
                self.theme.px_height,
                None,
                None,
                hinstance,
                None,
            )
            or 0
        )
        if not hwnd:
            self.close()
            raise WindowUnavailable("CreateWindowExW failed")
        self._hwnd = hwnd
        self._window_size = (self.theme.px_width, self.theme.px_height)
        self.calls.append("create")
        self._exclude_from_capture(hwnd)
        user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
        user32.SetWindowPos(
            hwnd, HWND_TOPMOST, x, y, self.theme.px_width, self.theme.px_height, SWP_NOACTIVATE | SWP_SHOWWINDOW
        )
        self.calls.extend(["show", "topmost"])
        return hwnd

    def _default_proc(self, hwnd: Any, msg: Any, wparam: Any, lparam: Any) -> int:
        """The window procedure: queue the message, answer at once, do nothing else.

        `WM_MOUSEACTIVATE` is the one message whose answer cannot wait, because Windows
        reads it before the press is delivered, and its answer is a constant. Everything
        else this window cares about is put in the inbox for `deliver`, and everything it
        does not care about goes straight back to Windows.
        """
        if self._interactive:
            if msg == WM_MOUSEACTIVATE:
                # Activate: a panel the person pressed has to be able to take the
                # keyboard, or the press lands and the typing goes to whatever was in
                # front. `MA_NOACTIVATE` is what made the panel a picture.
                return MA_ACTIVATE
            if msg in _DEFERRED:
                self._inbox.append((msg, int(wparam or 0), int(lparam or 0)))
                return 0
        return int(self._def_proc(hwnd, msg, wparam, lparam) or 0)

    def deliver(self) -> int:
        """Do what the window procedure only queued. Called on the thread that pumps.

        The messages are in the order Windows sent them, so a press still precedes its
        release and a drag still moves by the deltas it arrived with.
        """
        delivered = 0
        while self._inbox:
            msg, wparam, lparam = self._inbox.popleft()
            delivered += 1
            self._deliver(msg, wparam, lparam)
        return delivered

    def _deliver(self, msg: int, wparam: int, lparam: int) -> None:
        if msg == WM_LBUTTONDOWN:
            point = _point(lparam)
            try:
                self._click(lparam)
            except (AttributeError, OSError):
                pass  # cannot establish a real mouse input source
            self._pressed(point)
        elif msg == WM_MOUSEMOVE:
            if self._drag is not None:
                self._drag_move()
            else:
                self._hover(_point(lparam))
        elif msg == WM_LBUTTONUP:
            self._drag_end()
        elif msg == WM_KEYDOWN:
            if wparam == VK_ESCAPE:
                # Esc closes the panel. It is the key a person tries first, and the one
                # that did nothing when the window could not take the keyboard.
                self.hide()
            else:
                self._key(wparam)
        elif msg == WM_CLOSE:
            # Alt+F4 and the close box both land here. Hiding rather than ignoring is the
            # whole point: there is no state where the panel is on top and deaf.
            self.hide()

    def rect(self) -> tuple[int, int, int, int] | None:
        """Where this window is on the desktop, or None when it cannot be read.

        The input monitor asks: a press inside this rectangle is a press on our own strip,
        and that is the person using the product rather than taking the run away from it.
        """
        hwnd = self._hwnd
        if hwnd is None:
            return None
        try:
            box = wintypes.RECT()
            if not self._dlls("user32").GetWindowRect(hwnd, ctypes.byref(box)):
                return None
        except (AttributeError, OSError, TypeError):
            return None
        return int(box.left), int(box.top), int(box.right), int(box.bottom)

    def _pressed(self, point: tuple[int, int]) -> None:
        """A press on the panel: bring it forward, then say what was hit.

        The window is activated first, so the keyboard follows the click - the second
        half of what made it look like a picture.
        """
        hwnd = self._hwnd
        if hwnd is None:
            return
        try:
            user32 = self._dlls("user32")
            if self._dlls is _dll:
                # Without these the handle is passed as a 32-bit int and truncated on a
                # 64-bit build, so the window that comes forward is not this one.
                user32.SetForegroundWindow.argtypes = [wintypes.HWND]
                user32.SetForegroundWindow.restype = wintypes.BOOL
                user32.SetFocus.argtypes = [wintypes.HWND]
                user32.SetFocus.restype = wintypes.HWND
            user32.SetForegroundWindow(hwnd)
            user32.SetFocus(hwnd)
        except (AttributeError, OSError):
            pass  # activation is best effort; the press is still reported
        target = self.hit_target(*point)
        if target == EYE:
            # The eye is the handle: a press here starts a drag and nothing else. A press
            # that never moves does nothing, which is what makes dragging and clicking
            # impossible to confuse: the answers are pressed on mouse-down as they always
            # were, and the eye is never an answer.
            self._begin_drag()
            return
        if target and self.on_click is not None:
            try:
                self.on_click(target)
            except Exception:
                pass  # a click handler that raises is not a window that dies

    # -- moving the eye ----------------------------------------------------

    def _cursor(self) -> tuple[int, int] | None:
        """Where the pointer is on the desktop, or None when it cannot be read."""
        try:
            point = wintypes.POINT()
            if self._dlls("user32").GetCursorPos(ctypes.byref(point)):
                return (int(point.x), int(point.y))
        except (AttributeError, OSError, TypeError):
            return None
        return None

    def _begin_drag(self) -> None:
        """Take hold of the eye: remember where the pointer and the eye were."""
        hwnd = self._hwnd
        cursor = self._cursor()
        if hwnd is None or cursor is None or self._frame is None:
            return
        anchor = self._anchor
        if anchor is None:
            # Nothing has been moved yet, so the eye is where the frame puts it: a drag
            # must start from the spot the person is looking at, not from the default.
            x, y = self.position(*_screen_size(self), height=self._frame[1], width=self._frame[0])
            anchor = (x + int(round(self._eye_offset(self._frame)[0])), y + self._rest_offset())
        self._drag = (cursor[0], cursor[1], anchor[0], anchor[1])
        self._dragged = False
        try:
            self._dlls("user32").SetCapture(hwnd)
        except (AttributeError, OSError, TypeError):
            pass  # without capture the drag still works inside the window

    def _eye_offset(self, frame: tuple[int, int]) -> tuple[float, float]:
        """The eye's own top-left inside a frame of this size."""
        eye = self._geometry.get("eye") if isinstance(self._geometry, dict) else None
        if isinstance(eye, tuple) and len(eye) == 4:
            return (float(eye[0]) * self.theme.scale, float(eye[1]) * self.theme.scale)
        eye_w, _ = self.theme.px_eye()
        return ((frame[0] - eye_w) / 2, float(self._rest_offset()))

    def _drag_move(self) -> None:
        """The pointer moved while the eye was held: move the frame with it."""
        hwnd = self._hwnd
        if self._drag is None or self._frame is None or hwnd is None:
            return
        cursor = self._cursor()
        if cursor is None:
            return
        press_x, press_y, anchor_x, anchor_y = self._drag
        dx, dy = cursor[0] - press_x, cursor[1] - press_y
        if not self._dragged and abs(dx) + abs(dy) <= DRAG_SLOP:
            return
        self._dragged = True
        self._anchor = (anchor_x + dx, anchor_y + dy)
        width, height = self._frame
        x, y = self.position(*_screen_size(self), height=height, width=width)
        try:
            # Move, do not repaint: the picture is already on the layered window, and a
            # drag that repainted every mouse move would put the frame clock and the
            # pointer in a fight over the same pixels.
            self._dlls("user32").SetWindowPos(hwnd, HWND_TOPMOST, x, y, width, height, SWP_NOACTIVATE | SWP_SHOWWINDOW)
            self.calls.append("moved")
        except (AttributeError, OSError, TypeError):
            pass

    def _drag_end(self) -> None:
        """Let go: a drag that moved keeps the spot, and a press that did not keeps nothing."""
        if self._drag is None:
            return
        self._drag = None
        try:
            self._dlls("user32").ReleaseCapture()
        except (AttributeError, OSError, TypeError):
            pass
        if not self._dragged or self._anchor is None:
            self._dragged = False
            return
        self._dragged = False
        # The spot that is kept is the one the frame was actually placed at, clamped to
        # the work area, so a drop over the edge of the screen does not remember a place
        # the eye was never shown at.
        if self._frame is not None:
            width, height = self._frame
            x, y = self.position(*_screen_size(self), height=height, width=width)
            eye_x, eye_y = self._eye_offset(self._frame)
            self._anchor = (x + int(round(eye_x)), y + int(round(eye_y)))
        if self._place is not None:
            from .face import remember

            remember(self._place, *self._anchor)
        if self.on_moved is not None:
            try:
                self.on_moved(*self._anchor)
            except Exception:
                pass  # a listener that raises is not a window that dies

    def _hover(self, point: tuple[int, int]) -> None:
        """The pointer over the eye says it can be taken hold of; anywhere else, it does not."""
        try:
            user32 = self._dlls("user32")
            grab = self.hit_target(*point) == EYE
            cursor = user32.LoadCursorW(None, ctypes.c_void_p(IDC_SIZEALL if grab else IDC_ARROW))
            if cursor:
                user32.SetCursor(cursor)
        except (AttributeError, OSError, TypeError):
            pass  # a cursor is a nicety; a window that fails over one is not

    def hide(self) -> None:
        """Take the panel off the screen, and tell the caller it was dismissed."""
        hwnd = self._hwnd
        self._hidden = True
        if hwnd is not None:
            try:
                self._dlls("user32").ShowWindow(hwnd, SW_HIDE)
            except (AttributeError, OSError):
                pass  # the callback below still runs: hiding is what the person asked for
        dismiss = self.on_dismiss
        if dismiss is not None:
            try:
                dismiss()
            except Exception:
                pass  # a dismiss handler that raises must not leave the window up

    def unhide(self) -> None:
        """Put the panel back, after a dismiss or before a new state is painted."""
        hwnd = self._hwnd
        self._hidden = False
        if hwnd is not None:
            try:
                self._dlls("user32").ShowWindow(hwnd, SW_SHOWNOACTIVATE)
            except (AttributeError, OSError):
                pass

    def _key(self, keycode: int) -> None:
        if self.on_key is not None:
            try:
                self.on_key(keycode)
            except Exception:
                pass

    def hit_target(self, x: float, y: float) -> str:
        """What is drawn at this point, from the geometry of the last frame painted."""
        if self._geometry is None or self.theme is None:
            return ""
        from .hit import hit_test

        try:
            return hit_test(self._geometry, self.theme, x, y)
        except Exception:
            return ""

    def arm_decision(self, boxes: dict[bool, tuple[int, int, int, int]], deadline: float) -> None:
        """Arm only after the question was painted. An older mouse-down is not a click."""
        tick = int(self._dlls("kernel32").GetTickCount()) & 0xFFFFFFFF
        self._decision = (boxes, deadline, tick)
        self.decision = None
        self.shown_at = time.monotonic()

    def _click(self, lparam: int) -> None:
        if self._decision is None or self.answer is not None:
            return
        boxes, deadline, armed_at = self._decision
        if time.monotonic() >= deadline:
            return
        user32 = self._dlls("user32")
        at = int(user32.GetMessageTime()) & 0xFFFFFFFF
        if not 0 < ((at - armed_at) & 0xFFFFFFFF) < 0x80000000:
            return
        source = INPUT_MESSAGE_SOURCE()
        # Posted messages and the agent's SendInput are not decisions by a person.
        # If Windows cannot attest the origin, leave the question unanswered.
        if not user32.GetCurrentInputMessageSource(ctypes.byref(source)):
            return
        if source.device_type != IMDT_MOUSE or source.origin_id != IMO_HARDWARE:
            return
        x, y = ctypes.c_int16(lparam).value, ctypes.c_int16(lparam >> 16).value
        for answer, (x0, y0, x1, y1) in boxes.items():
            if x0 <= x < x1 and y0 <= y < y1:
                self.answer = answer
                # The reading that makes this an answer: a hardware mouse, after the
                # question was painted, inside the box drawn for this button.
                self.decision = {
                    "how": "click",
                    "attested": True,
                    "at": time.monotonic(),
                    "point": [x, y],
                    "inside": True,
                    "window": str(self._hwnd or ""),
                }
                return
        # A click inside the window but outside the two buttons is not an answer, and
        # it is recorded as such rather than ignored: a person who missed the button
        # should see the question still open, not a yes.
        self.decision = {
            "how": "click",
            "attested": True,
            "at": time.monotonic(),
            "point": [x, y],
            "inside": False,
            "window": str(self._hwnd or ""),
        }

    def pump(self) -> None:
        """Run this window's pending input on the thread that opened it."""
        user32 = self._dlls("user32")
        msg = wintypes.MSG()
        for _ in range(64):
            if not user32.PeekMessageW(ctypes.byref(msg), self._hwnd, 0, 0, PM_REMOVE):
                break
            user32.DispatchMessageW(ctypes.byref(msg))
        # What the procedure queued while those messages were dispatched, now that
        # Windows is off the stack.
        self.deliver()

    def _window_class(self, hinstance: int) -> Any:
        """A minimal WNDCLASS: the pill paints itself, so it needs no custom proc."""

        class WNDCLASS(ctypes.Structure):
            _fields_ = [
                ("style", ctypes.c_uint),
                ("lpfnWndProc", ctypes.c_void_p),
                ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int),
                ("hInstance", ctypes.c_void_p),
                ("hIcon", ctypes.c_void_p),
                ("hCursor", ctypes.c_void_p),
                ("hbrBackground", ctypes.c_void_p),
                ("lpszMenuName", ctypes.c_wchar_p),
                ("lpszClassName", ctypes.c_wchar_p),
            ]

        wc = WNDCLASS()
        wc.style = 0
        wc.lpfnWndProc = ctypes.cast(self._wndproc, ctypes.c_void_p).value
        wc.hInstance = hinstance
        wc.lpszClassName = self._class_name
        return wc

    def _exclude_from_capture(self, hwnd: int) -> None:
        """Keep the pill out of every capture path, on any Windows build.

        One exception, for evidence only: DRISHTI_PILL_CAPTURABLE=1 leaves the
        pill capturable so a CI run can photograph the product's own interface on
        a real desktop. It is off by default and nothing else sets it, so the
        rule that the model never sees its own status line still holds in use.
        """
        if os.environ.get("DRISHTI_PILL_CAPTURABLE") == "1":
            self.calls.append("exclude:skipped-for-evidence")
            return
        user32 = self._dlls("user32")
        for affinity in (WDA_EXCLUDEFROMCAPTURE, WDA_MONITOR):
            try:
                if user32.SetWindowDisplayAffinity(hwnd, affinity):
                    self.calls.append(f"exclude:{affinity}")
                    return
            except Exception:
                continue
        self.calls.append("exclude:failed")

    def show(self, image: Image.Image, geometry: dict[str, Any] | None = None) -> None:
        """Paint one frame: the pill for the current state."""
        if self._hwnd is None:
            raise WindowUnavailable("the window is not open")
        if geometry is not None:
            self._geometry = geometry
        if self._hidden:
            # A dismissed panel comes back when there is something new to say, and only
            # then: nothing reopens it on a clock.
            self.unhide()
        gdi32 = self._dlls("gdi32")
        user32 = self._dlls("user32")
        width, height = image.size
        # The DC and the bitmap are made once and reused: a frame clock paints
        # thirty times a second, and creating and destroying a DIB section per
        # frame is the part of the old path that had nothing to do with the
        # pixels. They are rebuilt only when the pill changes size.
        if self._mem_dc == 0 or self._bitmap == 0 or self._buffer_size != (width, height):
            self._release_buffer(gdi32)
            screen_dc = int(user32.GetDC(None) or 0)
            self._mem_dc = int(gdi32.CreateCompatibleDC(screen_dc) or 0)
            info = BITMAPINFOHEADER()
            info.biSize = ctypes.sizeof(BITMAPINFOHEADER)
            info.biWidth = width
            info.biHeight = -height
            info.biPlanes = 1
            info.biBitCount = 32
            self._bitmap = int(gdi32.CreateDIBSection(self._mem_dc, ctypes.pointer(info), 0, None, None, 0) or 0)
            gdi32.SelectObject(self._mem_dc, self._bitmap)
            self._buffer_size = (width, height)
            user32.ReleaseDC(None, screen_dc)
        mem_dc = self._mem_dc
        bitmap = self._bitmap
        premultiplied = to_premultiplied_bgra(image)
        gdi32.SetBitmapBits(bitmap, len(premultiplied), premultiplied)
        blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
        # The size of the frame on screen, so a drag can move the window without
        # repainting it, and so the eye's own offset inside the frame is known.
        self._frame = (width, height)
        eye = self._eye_offset((width, height))
        x, y = self.position(*_screen_size(self), height=height, width=width, eye=eye)
        # A layered window does not grow with its surface: UpdateLayeredWindow
        # defines the picture, and Windows clips it to the window's own rect. The
        # panel is 159 tall at rest and taller once it carries a task and its
        # steps, so the window is sized to the frame that is about to be painted,
        # in the same call and before the paint, rather than at the resting height
        # and left to clip a plan's last rows off the bottom.
        if self._window_size != (width, height):
            user32.SetWindowPos(self._hwnd, HWND_TOPMOST, x, y, width, height, SWP_NOACTIVATE | SWP_SHOWWINDOW)
            self._window_size = (width, height)
            self.calls.append("resize")
        screen_dc = int(user32.GetDC(None) or 0)
        try:
            drawn = user32.UpdateLayeredWindow(
                self._hwnd,
                screen_dc,
                ctypes.pointer(POINT(x, y)),
                ctypes.pointer(SIZE(width, height)),
                mem_dc,
                ctypes.pointer(POINT(0, 0)),
                0,
                ctypes.pointer(blend),
                ULW_ALPHA,
            )
        finally:
            user32.ReleaseDC(None, screen_dc)
        if self._interactive and not drawn:
            raise WindowUnavailable("UpdateLayeredWindow did not paint the confirmation")
        self.calls.append("paint")

    def _release_buffer(self, gdi32: Any) -> None:
        """Let go of the reused DC and bitmap. Called on close and on a size change."""
        try:
            if self._bitmap:
                gdi32.DeleteObject(self._bitmap)
            if self._mem_dc:
                gdi32.DeleteDC(self._mem_dc)
        except Exception:  # pragma: no cover - a DLL that is already gone
            pass
        self._bitmap = 0
        self._mem_dc = 0
        self._buffer_size = None

    def close(self) -> None:
        self._decision = None
        hwnd, self._hwnd = self._hwnd, None
        hinstance, self._hinstance = self._hinstance, None
        if hwnd is not None:
            try:
                self._release_buffer(self._dlls("gdi32"))
            finally:
                self._dlls("user32").DestroyWindow(hwnd)
                self.calls.append("close")
        if hinstance is not None and self._class_registered:
            # Unconditionally, and not only for the real DLLs: a class left registered keeps
            # the address of a procedure that has gone, and the next window of that class is
            # a call into freed memory.
            release_class(self._dlls("user32"), self._class_name, hinstance)
            self._class_registered = False


def _screen_size(window: PillWindow) -> tuple[int, int]:
    try:
        user32 = window._dlls("user32")
        return (int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1)))
    except Exception:
        return (1920, 1080)


def open_pill(theme: PillTheme | None = None, *, interactive: bool = True) -> PillWindow | None:
    """Open the pill if this machine can, otherwise None (never an exception).

    Interactive by default: the panel is the product's entry surface, and the whole point
    of this file's change is that it takes the press. A display-only pill passes
    `interactive=False` and keeps the click-through behaviour.
    """
    window = PillWindow(theme, interactive=interactive)
    try:
        window.open()
    except Exception:
        return None
    return window
