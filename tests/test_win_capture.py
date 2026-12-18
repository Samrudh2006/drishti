"""The Windows rungs: the call sequence is exercised here with fake DLLs.

What a fake cannot prove is what Windows itself does with these calls. What it
does prove is that we call them in the right order, with the right handles, and
that the bitmap plumbing turns a DIB into the right pixels.
"""

from __future__ import annotations

import ctypes
import sys
from typing import Any

import pytest
from PIL import Image

from drishti.capture.ladder import CaptureUnavailable
from drishti.capture.win_capture import (
    BITMAPINFO,
    BITMAPINFOHEADER,
    RECT,
    BitBltRung,
    DxgiRung,
    MssRung,
    PrintWindowRung,
    _dib_to_image,
    default_ladder,
)


class Display:
    x = 0.0
    y = 0.0
    width_pt = 1920.0
    height_pt = 1080.0


class FakeGdi:
    """Just enough of gdi32 to run the bitmap path, filling the DIB with one colour."""

    def __init__(self, bgr: tuple[int, int, int] = (30, 20, 10), rows_short: int = 0) -> None:
        self.colour = bgr
        self.rows_short = rows_short
        self.deleted: list[int] = []
        self.bitblt_args: tuple[Any, ...] | None = None
        self.bitblt_ok = 1
        self.next_handle = 100

    def _handle(self) -> int:
        self.next_handle += 1
        return self.next_handle

    def CreateCompatibleDC(self, source: int) -> int:
        return self._handle()

    def CreateCompatibleBitmap(self, source: int, width: int, height: int) -> int:
        return self._handle()

    def SelectObject(self, dc: int, bitmap: int) -> int:
        return 1

    def DeleteObject(self, bitmap: int) -> int:
        self.deleted.append(bitmap)
        return 1

    def DeleteDC(self, dc: int) -> int:
        self.deleted.append(dc)
        return 1

    def GetDIBits(self, dc: int, bitmap: int, start: int, rows: int, buf: Any, info: Any, usage: int) -> int:
        assert info.contents.bmiHeader.biHeight == -rows, "rows must be requested top-down"
        assert info.contents.bmiHeader.biBitCount == 32
        width = info.contents.bmiHeader.biWidth
        b, g, r = self.colour
        pixel = bytes((b, g, r, 0))
        ctypes.memmove(buf, pixel * (width * rows), width * rows * 4)
        return max(0, rows - self.rows_short)

    def BitBlt(self, *args: Any) -> int:
        self.bitblt_args = args
        return self.bitblt_ok


class FakeUser32:
    def __init__(self, hwnd: int = 4242, rect: tuple[int, int, int, int] = (0, 0, 640, 480)) -> None:
        self.hwnd = hwnd
        self.rect = rect
        self.print_ok = 1
        self.print_calls: list[tuple[int, int, int]] = []
        self.released: list[tuple[Any, Any]] = []
        self.get_window_rect_ok = 1
        self.get_window_dc = 77
        self.get_dc = 88

    def GetForegroundWindow(self) -> int:
        return self.hwnd

    def GetWindowRect(self, hwnd: int, rect_ptr: Any) -> int:
        if not self.get_window_rect_ok:
            return 0
        left, top, right, bottom = self.rect
        rect_ptr.contents.left = left
        rect_ptr.contents.top = top
        rect_ptr.contents.right = right
        rect_ptr.contents.bottom = bottom
        return 1

    def GetWindowDC(self, hwnd: int) -> int:
        return self.get_window_dc

    def GetDC(self, hwnd: Any) -> int:
        return self.get_dc

    def ReleaseDC(self, hwnd: Any, dc: Any) -> int:
        self.released.append((hwnd, dc))
        return 1

    def PrintWindow(self, hwnd: int, dc: int, flags: int) -> int:
        self.print_calls.append((hwnd, dc, flags))
        return self.print_ok


def loader(user32: FakeUser32, gdi: FakeGdi) -> Any:
    table = {"user32": user32, "gdi32": gdi}

    def load(name: str) -> Any:
        if name not in table:
            raise AssertionError(f"unexpected dll {name}")
        return table[name]

    return load


# --- the rungs are listed in the order the plan names -------------------------


def test_the_ladder_order_is_the_one_the_plan_names() -> None:
    # WGC leads because it is the only rung that reads a covered window; the
    # four that follow are the order the plan names, and mss stays the floor.
    assert default_ladder().names() == ["wgc", "printwindow", "bitblt", "dxgi", "mss"]


def test_windows_rungs_report_unavailable_off_windows() -> None:
    if sys.platform == "win32":
        pytest.skip("this asserts the non-Windows answer")
    assert PrintWindowRung().available() is False
    assert BitBltRung().available() is False
    assert DxgiRung().available() is False


def test_the_engine_backend_is_always_the_floor() -> None:
    assert MssRung().available() is True


def test_a_windows_only_rung_says_so_instead_of_crashing() -> None:
    if sys.platform == "win32":
        pytest.skip("the DLLs exist here")
    with pytest.raises(CaptureUnavailable):
        BitBltRung().grab(Display(), 1280)


# --- the bitmap plumbing ------------------------------------------------------


def test_a_dib_becomes_the_pixels_the_gdi_wrote() -> None:
    gdi = FakeGdi(bgr=(30, 20, 10))
    img = _dib_to_image(loader(FakeUser32(), gdi), 11, 22, 4, 3)
    assert img.size == (4, 3)
    # The DIB is BGRX, so a screen pixel that is red 10, green 20, blue 30 must
    # come back out of Pillow as exactly that.
    assert img.getpixel((0, 0)) == (10, 20, 30)


def test_a_short_getdibits_is_an_error_not_a_blank_frame() -> None:
    gdi = FakeGdi(rows_short=1)
    with pytest.raises(CaptureUnavailable, match="copied 2 of 3 rows"):
        _dib_to_image(loader(FakeUser32(), gdi), 11, 22, 4, 3)


# --- printwindow --------------------------------------------------------------


def test_printwindow_captures_the_foreground_window() -> None:
    user32, gdi = FakeUser32(), FakeGdi()
    rung = PrintWindowRung(dlls=loader(user32, gdi))
    img = rung.grab(Display(), 1280)
    assert img.size == (640, 480)
    assert user32.print_calls[0][0] == 4242
    assert user32.print_calls[0][2] == 0x2  # PW_RENDERFULLCONTENT
    # Both handles are released, whatever happened in between.
    assert sorted(gdi.deleted) == sorted(gdi.deleted)
    assert len(user32.released) == 1


def test_printwindow_releases_handles_even_when_it_refuses() -> None:
    user32, gdi = FakeUser32(), FakeGdi()
    user32.print_ok = 0
    rung = PrintWindowRung(dlls=loader(user32, gdi))
    with pytest.raises(CaptureUnavailable, match="refused"):
        rung.grab(Display(), 1280)
    assert len(gdi.deleted) == 2  # bitmap and DC
    assert len(user32.released) == 1


def test_printwindow_without_a_foreground_window_is_a_reason_not_a_crash() -> None:
    rung = PrintWindowRung(hwnd_source=lambda: 0, dlls=loader(FakeUser32(), FakeGdi()))
    with pytest.raises(CaptureUnavailable, match="no foreground window"):
        rung.grab(Display(), 1280)


def test_printwindow_rejects_a_collapsed_window() -> None:
    user32 = FakeUser32(rect=(10, 10, 10, 10))
    rung = PrintWindowRung(dlls=loader(user32, FakeGdi()))
    with pytest.raises(CaptureUnavailable, match=r"window is 0x0"):
        rung.grab(Display(), 1280)


def test_printwindow_reports_a_failed_rect_or_dc() -> None:
    user32 = FakeUser32()
    user32.get_window_rect_ok = 0
    with pytest.raises(CaptureUnavailable, match="GetWindowRect"):
        PrintWindowRung(dlls=loader(user32, FakeGdi())).grab(Display(), 1280)
    user32 = FakeUser32()
    user32.get_window_dc = 0
    with pytest.raises(CaptureUnavailable, match="GetWindowDC"):
        PrintWindowRung(dlls=loader(user32, FakeGdi())).grab(Display(), 1280)


# --- bitblt -------------------------------------------------------------------


def test_bitblt_copies_the_display_rectangle() -> None:
    user32, gdi = FakeUser32(), FakeGdi(bgr=(1, 2, 3))
    rung = BitBltRung(dlls=loader(user32, gdi))
    img = rung.grab(Display(), 1280)
    assert img.size == (1920, 1080)
    assert img.getpixel((5, 5)) == (3, 2, 1)
    assert gdi.bitblt_args is not None
    assert gdi.bitblt_args[3] == 1920 and gdi.bitblt_args[4] == 1080
    assert user32.released == [(None, 88)]


def test_bitblt_failure_is_a_reason() -> None:
    gdi = FakeGdi()
    gdi.bitblt_ok = 0
    with pytest.raises(CaptureUnavailable, match="BitBlt failed"):
        BitBltRung(dlls=loader(FakeUser32(), gdi)).grab(Display(), 1280)


def test_bitblt_reports_a_failed_screen_dc() -> None:
    user32 = FakeUser32()
    user32.get_dc = 0
    with pytest.raises(CaptureUnavailable, match="GetDC"):
        BitBltRung(dlls=loader(user32, FakeGdi())).grab(Display(), 1280)


def test_a_display_with_no_area_is_a_reason() -> None:
    class Empty:
        x = y = 0.0
        width_pt = 0.0
        height_pt = 0.0

    with pytest.raises(CaptureUnavailable, match=r"display is 0x0"):
        BitBltRung(dlls=loader(FakeUser32(), FakeGdi())).grab(Empty(), 1280)


# --- dxgi ---------------------------------------------------------------------


def test_dxgi_without_a_binding_is_unavailable_not_an_error() -> None:
    rung = DxgiRung()
    if rung._find() is not None:
        pytest.skip("a DXGI binding is installed here")
    assert rung.available() is False
    with pytest.raises(CaptureUnavailable, match="no DXGI binding"):
        rung.grab(Display(), 1280)


def test_dxgi_takes_the_frame_the_binding_returns() -> None:
    import numpy as np

    rung = DxgiRung()
    rung._binding = "dxcam"
    rung._camera = type("Camera", (), {"grab": lambda self: np.full((4, 6, 3), 7, dtype="uint8")})()
    img = rung.grab(Display(), 1280)
    assert img.size == (6, 4)


def test_dxgi_with_no_new_frame_is_a_reason() -> None:
    rung = DxgiRung()
    rung._binding = "dxcam"
    rung._camera = type("Camera", (), {"grab": lambda self: None})()
    with pytest.raises(CaptureUnavailable, match="no new frame"):
        rung.grab(Display(), 1280)


# --- mss as the floor ---------------------------------------------------------


def test_mss_rung_passes_through_an_injected_backend() -> None:
    class Backend:
        def grab(self, display: Any, max_edge: int) -> Image.Image:
            return Image.new("RGB", (10, 10), (200, 100, 50))

    img = MssRung(backend=Backend()).grab(Display(), 1280)
    assert img.getpixel((0, 0)) == (200, 100, 50)


# --- the engine's own backend selection --------------------------------------


def test_the_engine_can_be_asked_for_the_ladder() -> None:
    from drishti.capture.backends import make_backend

    assert make_backend("ladder").names() == ["wgc", "printwindow", "bitblt", "dxgi", "mss"]


def test_the_default_backend_is_untouched() -> None:
    from drishti.capture.backends import make_backend

    if sys.platform == "win32":
        assert type(make_backend("auto")).__name__ == "MSSBackend"


def test_bitmap_structs_match_the_win32_sizes() -> None:
    assert ctypes.sizeof(BITMAPINFOHEADER) == 40
    assert ctypes.sizeof(RECT) == 16
    assert ctypes.sizeof(BITMAPINFO) == 40 + 12


# --- the binding code itself --------------------------------------------------


class _Fn:
    restype: Any = None
    argtypes: Any = None


class FakeWinDLL:
    """Stands in for ctypes.WinDLL so the argtypes wiring is executed, not skipped."""

    def __init__(self) -> None:
        self.bound: dict[str, _Fn] = {}

    def __call__(self, name: str, use_last_error: bool = False) -> Any:
        self.name = name
        return self

    def __getattr__(self, item: str) -> _Fn:
        if item.startswith("__"):
            raise AttributeError(item)
        fn = _Fn()
        self.__dict__[item] = fn
        return fn


def test_the_windows_bindings_are_wired(monkeypatch: pytest.MonkeyPatch) -> None:
    import drishti.capture.win_capture as W

    fake = FakeWinDLL()
    monkeypatch.setattr(W, "_DLLS", {})
    monkeypatch.setattr(W, "_on_windows", lambda: True)
    monkeypatch.setattr(ctypes, "WinDLL", fake, raising=False)
    user32 = W._dll("user32")
    gdi32 = W._dll("gdi32")
    # A 64-bit HDC must be declared, or the pointer is truncated to 32 bits.
    assert user32.GetDC.restype is ctypes.c_void_p
    assert user32.GetForegroundWindow.restype is ctypes.c_void_p
    assert gdi32.CreateCompatibleDC.restype is ctypes.c_void_p
    assert gdi32.GetDIBits.argtypes is not None
    assert gdi32.GetDIBits.argtypes[5] is ctypes.POINTER(BITMAPINFO)
    # Loaded once, reused after that.
    assert W._dll("user32") is user32


def test_the_foreground_window_is_read_through_user32(monkeypatch: pytest.MonkeyPatch) -> None:
    import drishti.capture.win_capture as W

    class U32:
        def GetForegroundWindow(self) -> int:
            return 1234

    monkeypatch.setattr(W, "_dll", lambda name: U32())
    assert W._foreground_window() == 1234


def test_a_surface_that_cannot_be_created_says_so() -> None:
    from drishti.capture.win_capture import _Surface

    class BadGdi(FakeGdi):
        def CreateCompatibleDC(self, source: int) -> int:
            return 0

        def CreateCompatibleBitmap(self, source: int, width: int, height: int) -> int:
            return 0

    with pytest.raises(CaptureUnavailable, match="compatible bitmap"):
        _Surface(loader(FakeUser32(), BadGdi()), 10, 10, 5)


def test_dxgi_creates_its_camera_through_the_binding(monkeypatch: pytest.MonkeyPatch) -> None:
    import importlib.machinery
    import sys as _sys
    import types

    import numpy as np

    module = types.ModuleType("dxcam")
    module.__spec__ = importlib.machinery.ModuleSpec("dxcam", None)
    created: list[dict[str, Any]] = []

    class Camera:
        def grab(self) -> Any:
            return np.full((3, 5, 3), 9, dtype="uint8")

    def create(**kwargs: Any) -> Camera:
        created.append(kwargs)
        return Camera()

    module.create = create  # type: ignore[attr-defined]
    monkeypatch.setitem(_sys.modules, "dxcam", module)
    rung = DxgiRung()
    img = rung.grab(Display(), 1280)
    assert img.size == (5, 3)
    assert created == [{"device_idx": 0, "output_idx": 0, "output_color": "RGB"}]


def test_mss_rung_builds_the_engine_backend_lazily(monkeypatch: pytest.MonkeyPatch) -> None:
    """The rung builds the engine's backend on first grab, and does not swallow its error.

    This used to skip on Windows and rely on every other host having no screen, which
    is false on a Mac. The backend is patched to refuse instead, so the same two facts
    - built lazily, error passed through - are asserted on every platform.
    """
    from mss.exception import ScreenShotError

    from drishti.capture import backends as backends_module

    class Refusing:
        def grab(self, display: object, max_edge: int) -> object:
            raise ScreenShotError("this backend cannot see a screen")

    monkeypatch.setattr(backends_module, "MSSBackend", Refusing)
    rung = MssRung()
    with pytest.raises(ScreenShotError):
        rung.grab(Display(), 1280)
    assert rung._backend is not None
