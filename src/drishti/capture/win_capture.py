"""The Windows rungs themselves: ctypes calls, no new dependency.

Every rung here imports on any OS and only reaches for a Windows DLL when it is
actually grabbed, so the Linux CI job imports this file and the Windows CI job
is what exercises the real calls. On the Linux build box none of the Windows API
behaviour has been executed; `README.md` and the report say so, and the Windows
job is where it gets its first real run.

The call sequence and the bitmap plumbing *are* exercised here, on Linux, by
injecting a fake pair of DLLs (`dlls=`), which is why the loader is a parameter
instead of a hard-wired `ctypes.WinDLL` call. What that leaves unproven is only
what Windows itself does, not whether we call it correctly.

The order the ladder uses is: PrintWindow, BitBlt, DXGI, then the `mss` backend
the engine already ships. `mss` is last on purpose: the ladder can then never do
worse than the capture path that works today.
"""

from __future__ import annotations

import ctypes
import importlib
import importlib.util
import sys
import time
from typing import Any, Callable

from PIL import Image

from .ladder import CaptureUnavailable, CaptureLadder, Display

_PW_RENDERFULLCONTENT = 0x00000002
_SRCCOPY = 0x00CC0020
_CAPTUREBLT = 0x40000000
_DIB_RGB_COLORS = 0
_BI_RGB = 0

DllLoader = Callable[[str], Any]

_DLLS: dict[str, Any] = {}


class RECT(ctypes.Structure):
    # LONG is 32-bit on Windows whatever the build box's `long` is, so the field
    # type is spelled out: the struct must be 16 bytes everywhere it is built.
    _fields_ = [
        ("left", ctypes.c_int32),
        ("top", ctypes.c_int32),
        ("right", ctypes.c_int32),
        ("bottom", ctypes.c_int32),
    ]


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


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", ctypes.c_uint32 * 3)]


def _on_windows() -> bool:
    return sys.platform == "win32"


def _dll(name: str) -> Any:
    """Load and bind a Win32 DLL once. Only called on Windows."""
    cached = _DLLS.get(name)
    if cached is not None:
        return cached
    if not _on_windows():
        raise CaptureUnavailable(f"{name} is Windows-only")
    loader = getattr(ctypes, "WinDLL", None)
    if loader is None:  # a non-Windows ctypes build: unreachable, but typed
        raise CaptureUnavailable(f"{name} needs a Windows ctypes build")
    dll = loader(name, use_last_error=True)
    if name == "user32":
        dll.GetDC.restype = ctypes.c_void_p
        dll.GetDC.argtypes = [ctypes.c_void_p]
        dll.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        dll.GetForegroundWindow.restype = ctypes.c_void_p
        dll.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(RECT)]
        dll.PrintWindow.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint]
        dll.GetWindowDC.restype = ctypes.c_void_p
        dll.GetWindowDC.argtypes = [ctypes.c_void_p]
    elif name == "gdi32":
        dll.CreateCompatibleDC.restype = ctypes.c_void_p
        dll.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
        dll.CreateCompatibleBitmap.restype = ctypes.c_void_p
        dll.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
        dll.SelectObject.restype = ctypes.c_void_p
        dll.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        dll.BitBlt.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint32,
        ]
        dll.GetDIBits.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_uint,
            ctypes.c_uint,
            ctypes.c_void_p,
            ctypes.POINTER(BITMAPINFO),
            ctypes.c_uint,
        ]
        dll.DeleteObject.argtypes = [ctypes.c_void_p]
        dll.DeleteDC.argtypes = [ctypes.c_void_p]
    _DLLS[name] = dll
    return dll


def _foreground_window() -> int:
    return int(_dll("user32").GetForegroundWindow() or 0)


def _dib_to_image(load: DllLoader, mem_dc: int, bitmap: int, width: int, height: int) -> Image.Image:
    """Copy a device-independent bitmap out of a memory DC into a PIL image."""
    info = BITMAPINFO()
    info.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    info.bmiHeader.biWidth = width
    info.bmiHeader.biHeight = -height  # negative: top-down rows, like a screen
    info.bmiHeader.biPlanes = 1
    info.bmiHeader.biBitCount = 32
    info.bmiHeader.biCompression = _BI_RGB
    buffer = ctypes.create_string_buffer(width * height * 4)
    got = int(load("gdi32").GetDIBits(mem_dc, bitmap, 0, height, buffer, ctypes.pointer(info), _DIB_RGB_COLORS) or 0)
    if got != height:
        raise CaptureUnavailable(f"GetDIBits copied {got} of {height} rows")
    return Image.frombytes("RGB", (width, height), bytes(buffer), "raw", "BGRX", 0, 1)


class _Surface:
    """A memory DC sized to a window or a screen rectangle, released on exit."""

    def __init__(self, load: DllLoader, width: int, height: int, source_dc: int) -> None:
        self.width = width
        self.height = height
        self._load = load
        self._gdi = load("gdi32")
        self.dc = int(self._gdi.CreateCompatibleDC(source_dc) or 0)
        self.bitmap = int(self._gdi.CreateCompatibleBitmap(source_dc, width, height) or 0)
        if not self.dc or not self.bitmap:
            raise CaptureUnavailable("could not create a compatible bitmap")
        self._gdi.SelectObject(self.dc, self.bitmap)

    def image(self) -> Image.Image:
        return _dib_to_image(self._load, self.dc, self.bitmap, self.width, self.height)

    def close(self) -> None:
        if self.bitmap:
            self._gdi.DeleteObject(self.bitmap)
            self.bitmap = 0
        if self.dc:
            self._gdi.DeleteDC(self.dc)
            self.dc = 0


class PrintWindowRung:
    """Ask a window to render itself into a bitmap.

    This is the only rung that can capture a window another window covers. It
    returns a window-sized frame, not a display-sized one, so a ladder switch can
    change the frame dimensions; the engine's change gate compares thumbnails and
    copes with that.
    """

    name = "printwindow"

    def __init__(self, hwnd_source: Callable[[], int] | None = None, dlls: DllLoader | None = None) -> None:
        self._dlls: DllLoader = dlls or _dll
        self._hwnd_source = hwnd_source or (lambda: int(self._dlls("user32").GetForegroundWindow() or 0))

    def available(self) -> bool:
        return _on_windows()

    def grab(self, display: Display, max_edge: int) -> Image.Image:
        user32 = self._dlls("user32")
        hwnd = self._hwnd_source()
        if not hwnd:
            raise CaptureUnavailable("no foreground window to print")
        rect = RECT()
        if not user32.GetWindowRect(hwnd, ctypes.pointer(rect)):
            raise CaptureUnavailable("GetWindowRect failed")
        width = int(rect.right - rect.left)
        height = int(rect.bottom - rect.top)
        if width <= 0 or height <= 0:
            raise CaptureUnavailable(f"window is {width}x{height}")
        window_dc = int(user32.GetWindowDC(hwnd) or 0)
        if not window_dc:
            raise CaptureUnavailable("GetWindowDC failed")
        surface = _Surface(self._dlls, width, height, window_dc)
        try:
            if not user32.PrintWindow(hwnd, surface.dc, _PW_RENDERFULLCONTENT):
                raise CaptureUnavailable("PrintWindow refused to render the window")
            return surface.image()
        finally:
            surface.close()
            user32.ReleaseDC(hwnd, window_dc)


class BitBltRung:
    """Copy the display rectangle straight out of the screen device context."""

    name = "bitblt"

    def __init__(self, dlls: DllLoader | None = None) -> None:
        self._dlls: DllLoader = dlls or _dll

    def available(self) -> bool:
        return _on_windows()

    def grab(self, display: Display, max_edge: int) -> Image.Image:
        user32 = self._dlls("user32")
        width = int(round(display.width_pt))
        height = int(round(display.height_pt))
        if width <= 0 or height <= 0:
            raise CaptureUnavailable(f"display is {width}x{height}")
        screen_dc = int(user32.GetDC(None) or 0)
        if not screen_dc:
            raise CaptureUnavailable("GetDC(NULL) failed")
        surface = _Surface(self._dlls, width, height, screen_dc)
        try:
            copied = self._dlls("gdi32").BitBlt(
                surface.dc,
                0,
                0,
                width,
                height,
                screen_dc,
                int(round(display.x)),
                int(round(display.y)),
                _SRCCOPY | _CAPTUREBLT,
            )
            if not copied:
                raise CaptureUnavailable("BitBlt failed")
            return surface.image()
        finally:
            surface.close()
            user32.ReleaseDC(None, screen_dc)


class DxgiRung:
    """Desktop Duplication through a Python binding when one is installed.

    The binding is optional: without it the rung reports unavailable and the
    ladder skips it, so DXGI can never be the reason capture stops working. A
    frame is only taken when Desktop Duplication reports a new one.
    """

    name = "dxgi"
    _BINDINGS = ("dxcam", "bettercam")

    def __init__(self) -> None:
        self._camera: Any = None
        self._binding: str | None = None
        # Frames here arrive from Desktop Duplication rather than from a read of the
        # screen, so the last one can be handed out again after the stream stops. The
        # time of the last real frame is what dates anything read from it.
        self.delivered_monotonic: float | None = None

    def _find(self) -> str | None:
        for module in self._BINDINGS:
            if importlib.util.find_spec(module) is not None:
                return module
        return None

    def available(self) -> bool:
        return _on_windows() and self._find() is not None

    def note(self) -> str:
        """Why this rung is unavailable, in a sentence the probe can print."""
        if not _on_windows():
            return "not a Windows machine"
        if self._find() is None:
            return "no Desktop Duplication binding installed (dxcam or bettercam); the ladder skips this rung"
        return ""

    def grab(self, display: Display, max_edge: int) -> Image.Image:
        if self._camera is None:
            self._binding = self._find()
            if self._binding is None:
                raise CaptureUnavailable("no DXGI binding installed")
            module = importlib.import_module(self._binding)
            self._camera = module.create(device_idx=0, output_idx=0, output_color="RGB")
        frame = self._camera.grab()
        if frame is None:
            raise CaptureUnavailable("Desktop Duplication had no new frame")
        self.delivered_monotonic = time.monotonic()
        return Image.fromarray(frame)


class MssRung:
    """The backend the engine already ships: the ladder's floor."""

    name = "mss"

    def __init__(self, backend: Any = None) -> None:
        self._backend: Any = backend

    def available(self) -> bool:
        return True

    def grab(self, display: Display, max_edge: int) -> Image.Image:
        if self._backend is None:
            from drishti.capture.backends import MSSBackend

            self._backend = MSSBackend()
        img: Image.Image = self._backend.grab(display, max_edge)
        return img


def default_ladder() -> CaptureLadder:
    """WGC, then PrintWindow, then BitBlt, then DXGI, then the engine's own mss.

    WGC is first because it is the only rung that reads a window another window
    covers, and it reports a minimized window instead of returning black. It is
    also the only rung whose OS binding is not written yet (capture/wgc.py says
    what is missing), so on a machine where it cannot open it reports
    unavailable and the ladder starts at PrintWindow exactly as before.
    """
    from .wgc import WgcRung

    return CaptureLadder([WgcRung(), PrintWindowRung(), BitBltRung(), DxgiRung(), MssRung()])
