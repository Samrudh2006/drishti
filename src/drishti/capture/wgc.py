"""Windows.Graphics.Capture as a ladder rung: the seam, and what fills it.

Why this rung is worth having. WGC asks DWM for a window's own composited
frames, so a window that another window covers still yields a picture, the frame
is the window's content rather than a rectangle of the screen, and a minimized
window reports that it has nothing instead of handing back a black rectangle the
dead-frame check then has to guess about. Those are the three failures the
ladder meets on Windows today: PrintWindow returns a blank frame for some
GPU-composited apps, BitBlt only sees the screen, and DXGI duplicates a whole
display rather than one window.

Provenance. The approach was read out of cua's driver
(libs/cua-spacesd/crates/cua-spacesd-desktop/src/windows_capture.rs, FSL-1.1-MIT)
and nothing was taken from it: that file is source-available rather than
permissive, so it is an idea credit like openskydive's, and the code here is
ours.

What is here, and what is not. The rung, the frame conversions, the session
lifecycle and every failure the ladder has to tell apart are here and are tested
on any OS, because the WinRT side is a session object the tests replace with a
fake. The WinRT binding itself is NOT written: a COM vtable index guessed wrong
is exactly the plausible-but-wrong code this project does not ship, and not one
line of it could be executed on the Linux build box. `winrt_session()` below
names the exact call list the binding has to make, in order, so it is one
sitting's work on a Windows machine - and until then `available()` says no and
the ladder is exactly what it is today.
"""

from __future__ import annotations

import ctypes
import sys
from dataclasses import dataclass
from typing import Callable, Protocol

from PIL import Image

from .ladder import CaptureUnavailable, Display

UNBOUND = (
    "Windows.Graphics.Capture is not bound in this build: the WinRT and D3D11 "
    "calls (RoGetActivationFactory, CreateForWindow, D3D11CreateDevice, "
    "CreateDirect3D11DeviceFromDXGIDevice, CreateFreeThreaded, CreateCaptureSession, "
    "StartCapture, TryGetNextFrame, a staging CopyResource and Map) are named in "
    "capture/wgc.py and not written"
)


@dataclass(frozen=True)
class Frame:
    """One frame as the session hands it over: BGRA rows, possibly padded."""

    width: int
    height: int
    stride: int
    data: bytes


class Session(Protocol):
    """What the rung needs from the OS, and the whole of what it needs."""

    suspended: str

    def next_frame(self, timeout_s: float) -> Frame | None: ...

    def close(self) -> None: ...


SessionFactory = Callable[[int], Session]


def bgra_to_image(frame: Frame) -> Image.Image:
    """BGRA rows, padded or not, into an RGB image.

    A staging texture's rows are `RowPitch` apart, which is usually wider than
    the picture, so the padding is dropped row by row. Reading it as one packed
    block instead would skew every row a little further than the last.
    """
    if frame.width <= 0 or frame.height <= 0:
        raise CaptureUnavailable(f"frame is {frame.width}x{frame.height}")
    need = frame.stride * frame.height
    if frame.stride < frame.width * 4:
        raise CaptureUnavailable(f"frame stride {frame.stride} is narrower than {frame.width} pixels")
    if len(frame.data) < need:
        raise CaptureUnavailable(f"frame holds {len(frame.data)} bytes, needs {need}")
    if frame.stride == frame.width * 4:
        packed = frame.data[:need]
    else:
        row = frame.width * 4
        packed = b"".join(frame.data[y * frame.stride : y * frame.stride + row] for y in range(frame.height))
    return Image.frombytes("RGB", (frame.width, frame.height), packed, "raw", "BGRX", 0, 1)


def fit_to_item(image: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Cut a frame down to the item it came from.

    WGC may deliver a frame larger than the item after a resize; the item's own
    size is what the pointer coordinates are expressed in, so anything past it is
    not part of the window. A frame smaller than the item is left alone: a
    shrink has happened and cropping it would cut real content.
    """
    width, height = size
    if width <= 0 or height <= 0:
        return image
    if image.width < width or image.height < height:
        return image
    if (image.width, image.height) == (width, height):
        return image
    return image.crop((0, 0, width, height))


class WgcRung:
    """One window's composited frames, from a session the rung keeps open."""

    name = "wgc"

    def __init__(
        self,
        hwnd_source: Callable[[], int] | None = None,
        factory: SessionFactory | None = None,
        item_size: Callable[[int], tuple[int, int]] | None = None,
        *,
        timeout_s: float = 0.4,
        platform: str | None = None,
    ) -> None:
        self._hwnd_source = hwnd_source or _foreground_window
        self._factory = factory or winrt_session
        self._item_size = item_size or _window_size
        self._timeout_s = timeout_s
        self._platform = sys.platform if platform is None else platform
        self._session: Session | None = None
        self._hwnd = 0

    def available(self) -> bool:
        return self._platform == "win32"

    def grab(self, display: Display, max_edge: int) -> Image.Image:
        hwnd = int(self._hwnd_source() or 0)
        if not hwnd:
            raise CaptureUnavailable("no window to capture")
        session = self._session_for(hwnd)
        if session.suspended:
            raise CaptureUnavailable(f"window is {session.suspended}")
        frame = session.next_frame(self._timeout_s)
        if frame is None:
            raise CaptureUnavailable(f"no frame in {self._timeout_s:.2f}s")
        return fit_to_item(bgra_to_image(frame), self._item_size(hwnd))

    def _session_for(self, hwnd: int) -> Session:
        if self._session is not None and self._hwnd == hwnd:
            return self._session
        self.close()
        try:
            self._session = self._factory(hwnd)
        except CaptureUnavailable:
            raise
        except Exception as exc:  # a binding that cannot open is a rung that cannot run
            raise CaptureUnavailable(f"{type(exc).__name__}: {exc}") from exc
        self._hwnd = hwnd
        return self._session

    def close(self) -> None:
        session, self._session, self._hwnd = self._session, None, 0
        if session is not None:
            try:
                session.close()
            except Exception:
                pass


def _foreground_window() -> int:
    from .win_capture import _foreground_window as foreground

    return int(foreground())


def _window_size(hwnd: int) -> tuple[int, int]:
    from .win_capture import RECT, _dll

    rect = RECT()
    if not _dll("user32").GetWindowRect(hwnd, ctypes.pointer(rect)):
        return (0, 0)
    return (int(rect.right - rect.left), int(rect.bottom - rect.top))


def winrt_session(hwnd: int) -> Session:
    """The WinRT session. Not bound in this build; here is the call list.

    In order, with the interface each call belongs to, so whoever writes it on a
    Windows machine does not have to rediscover the shape:

    1. RoInitialize(RO_INIT_MULTITHREADED), once per process.
    2. WindowsCreateString + RoGetActivationFactory for
       "Windows.Graphics.Capture.GraphicsCaptureItem", asked for
       IGraphicsCaptureItemInterop {3628E81B-3CAC-4C60-B7F4-23CE0E0C3356},
       then CreateForWindow(hwnd, IID_IGraphicsCaptureItem
       {79C3F95B-31F7-4EC2-A464-632EF5D30760}).
    3. D3D11CreateDevice with D3D11_CREATE_DEVICE_BGRA_SUPPORT, then
       CreateDirect3D11DeviceFromDXGIDevice(dxgi, &inspectable) from d3d11.dll.
    4. RoGetActivationFactory for "Windows.Graphics.Capture.Direct3D11CaptureFramePool",
       asked for IDirect3D11CaptureFramePoolStatics
       {7784056A-67AA-4D53-AE54-1088D5A8CA8E}, then CreateFreeThreaded(device,
       B8G8R8A8UIntNormalized, 2 buffers, item.Size) - the free-threaded pool is
       the one that needs no dispatcher.
    5. IDirect3D11CaptureFramePool::CreateCaptureSession(item), then
       IGraphicsCaptureSession::StartCapture().
    6. Per frame: TryGetNextFrame(), IDirect3D11CaptureFrame::get_Surface,
       QI IDirect3DDxgiInterfaceAccess {A9B3D012-3DF2-4EE3-B8D1-8695F457D3C1},
       GetInterface(IID_ID3D11Texture2D), GetDesc for width and height, then a
       staging texture (D3D11_USAGE_STAGING, CPU_ACCESS_READ), CopyResource,
       Map(READ), read RowPitch * height bytes, Unmap, and release the frame.
    7. A minimized window: the session reports "minimized" from the frame that
       arrives empty (or from IsIconic) rather than from a failed call, so the
       ladder falls through without an exception.
    """
    raise CaptureUnavailable(UNBOUND)
