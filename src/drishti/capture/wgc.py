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

What is proven where. The rung, the frame conversions, the session lifecycle and
every failure the ladder has to tell apart are tested on any OS, because the
WinRT side is a session object the tests replace with a fake. The binding itself
is written and unexecuted: every call below is made through a raw COM vtable, no
line of it can run on the Linux build box, and a vtable index guessed wrong
would be the plausible-but-wrong code this project does not ship.

So the rung does not take the binding's word for anything. `available()` is true
only after a real frame has been converted from the window at least once on this
machine: the first probe runs one grab, and a binding that opens every interface
and then hands back nothing is not available, it is unproven. That is the rule
the Windows job enforces - a rung that claims available and then delivers no
frame is a failure - and `tests/test_wgc.py` pins both halves of it.
"""

from __future__ import annotations

import ctypes
import sys
import time
from dataclasses import dataclass
from typing import Any, Callable, Protocol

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
        self._proven = False
        self._probed = False
        self._note = ""
        # This rung receives frames the system pushes. When the stream stops - a
        # secure desktop, the display sleeping, a driver reset - there is no new frame
        # to hand back, so the time of the last one is what dates anything read from
        # it. The capturer refuses to call a matching look a verification once this
        # falls outside its freshness window.
        self.delivered_monotonic: float | None = None

    def available(self) -> bool:
        """True only once this window has actually produced a frame here.

        A binding that opens every interface and then hands back nothing is not
        available, it is unproven, and saying otherwise would make the ladder
        skip four rungs that work in favour of one that does not. The first call
        pays for one grab; after that the answer is a latch.
        """
        if self._platform != "win32":
            return False
        if self._proven:
            return True
        if self._probed:
            return False
        self._probed = True
        try:
            self.grab(_SELF_TEST_DISPLAY, 0)
        except Exception as exc:
            # Keep the reason: a probe that says "unavailable" and not why is a
            # probe nobody can act on, and the first run of this binding happens
            # on a machine we are not sitting at.
            self._note = f"{type(exc).__name__}: {exc}"
            return False
        return self._proven

    def note(self) -> str:
        """Why this rung is not available, in its own words, for the probe."""
        return self._note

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
        self.delivered_monotonic = time.monotonic()
        image = fit_to_item(bgra_to_image(frame), self._item_size(hwnd))
        self._proven = True
        return image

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


class _SelfTestDisplay:
    """The display a self-test grab is handed: the rung never reads it."""

    x = 0.0
    y = 0.0
    width_pt = 0.0
    height_pt = 0.0


_SELF_TEST_DISPLAY = _SelfTestDisplay()

# --- the WinRT binding -------------------------------------------------------
#
# Every index below is the position of that method in the interface as the
# Windows SDK IDL declares it: IUnknown is 0-2 and IInspectable adds three, so
# an interface's own first method sits at 6. These are the numbers that cannot be
# checked on a build box, which is why the rung proves itself with a frame before
# it claims to be available.

_IUNKNOWN_QI = 0
_IUNKNOWN_RELEASE = 2
_FIRST_METHOD = 6

_ITEM_INTEROP_CREATE_FOR_WINDOW = 3
_ITEM_GET_SIZE = 7
_POOL_STATICS_CREATE_FREE_THREADED = 7
_POOL_TRY_GET_NEXT_FRAME = 7
_POOL_CREATE_CAPTURE_SESSION = 10
_SESSION_START_CAPTURE = 6
_FRAME_GET_SURFACE = 8
_ACCESS_GET_INTERFACE = 3
_TEXTURE_GET_DESC = 10
_DEVICE_CREATE_TEXTURE_2D = 5
_CONTEXT_MAP = 14
_CONTEXT_UNMAP = 15
_CONTEXT_COPY_RESOURCE = 47

_IID_ITEM = "79C3F95B-31F7-4EC2-A464-632EF5D30760"
_IID_ITEM_INTEROP = "3628E81B-3CAC-4C60-B7F4-23CE0E0C3356"
_IID_POOL_STATICS = "7784056A-67AA-4D53-AE54-1088D5A8CA8E"
_IID_DXGI_ACCESS = "A9B3D012-3DF2-4EE3-B8D1-8695F457D3C1"
_IID_TEXTURE_2D = "6F15AAF2-D208-4E89-9AB4-489535D34F9C"
_IID_DXGI_DEVICE = "54EC77FA-1377-44E6-8C32-88FD5F44C84C"

_B8G8R8A8 = 87  # DirectXPixelFormat.B8G8R8A8UIntNormalized
_D3D_DRIVER_TYPE_HARDWARE = 1
_D3D11_CREATE_DEVICE_BGRA_SUPPORT = 0x20
_D3D11_SDK_VERSION = 7
_D3D11_USAGE_STAGING = 3
_D3D11_CPU_ACCESS_READ = 0x10000
_D3D11_MAP_READ = 4
_D3D11_RESOURCE_DIMENSION_TEXTURE2D = 3


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_uint32),
        ("Data2", ctypes.c_uint16),
        ("Data3", ctypes.c_uint16),
        ("Data4", ctypes.c_ubyte * 8),
    ]


def guid(text: str) -> _GUID:
    """`79C3F95B-31F7-4EC2-A464-632EF5D30760` as the struct COM wants."""
    parts = text.split("-")
    if len(parts) != 5:
        raise CaptureUnavailable(f"{text!r} is not a GUID")
    tail = bytes.fromhex(parts[3] + parts[4])
    if len(tail) != 8:
        raise CaptureUnavailable(f"{text!r} is not a GUID")
    return _GUID(int(parts[0], 16), int(parts[1], 16), int(parts[2], 16), (ctypes.c_ubyte * 8)(*tail))


class _SizeInt32(ctypes.Structure):
    _fields_ = [("Width", ctypes.c_int32), ("Height", ctypes.c_int32)]


class _TextureDesc(ctypes.Structure):
    _fields_ = [
        ("Width", ctypes.c_uint32),
        ("Height", ctypes.c_uint32),
        ("MipLevels", ctypes.c_uint32),
        ("ArraySize", ctypes.c_uint32),
        ("Format", ctypes.c_uint32),
        ("SampleDesc_Count", ctypes.c_uint32),
        ("SampleDesc_Quality", ctypes.c_uint32),
        ("Usage", ctypes.c_uint32),
        ("BindFlags", ctypes.c_uint32),
        ("CPUAccessFlags", ctypes.c_uint32),
        ("MiscFlags", ctypes.c_uint32),
    ]


class _MappedSubresource(ctypes.Structure):
    _fields_ = [
        ("pData", ctypes.c_void_p),
        ("RowPitch", ctypes.c_uint32),
        ("DepthPitch", ctypes.c_uint32),
    ]


def _on_windows() -> bool:
    return sys.platform == "win32"


_WINDLLS: dict[str, Any] = {}


def _win_dll(name: str) -> Any:
    """Load and bind a Win32 DLL once. Only ever called on Windows."""
    cached = _WINDLLS.get(name)
    if cached is not None:
        return cached
    loader = getattr(ctypes, "WinDLL", None)
    if loader is None:
        raise CaptureUnavailable(f"{name} needs a Windows ctypes build")
    dll = loader(name)
    _WINDLLS[name] = dll
    return dll


# An HRESULT a person can act on, for the ones a probe will actually meet. A bare
# code sends the next reader into our COM binding looking for a bug, when the answer
# is that this Windows image does not carry the interface at all.
_HRESULT_SENTENCES = {
    0x80004002: "this Windows image has no Graphics Capture interface (E_NOINTERFACE)",
}


def _check(hr: int, what: str) -> None:
    if hr != 0:
        code = hr & 0xFFFFFFFF
        said = _HRESULT_SENTENCES.get(code)
        raise CaptureUnavailable(f"{what} failed: 0x{code:08X}" + (f" - {said}" if said else ""))


def _method(pointer: int, index: int, *argtypes: Any) -> Any:
    """One vtable slot, as a callable whose first argument is the interface."""
    vtable = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    proto = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)(ctypes.c_long, ctypes.c_void_p, *argtypes)
    return proto(vtable[index])


def _release(pointer: int | None) -> None:
    if pointer:
        try:
            _method(pointer, _IUNKNOWN_RELEASE)(pointer)
        except Exception:
            pass


def _query(pointer: int, iid: str) -> int:
    out = ctypes.c_void_p()
    hr = _method(pointer, _IUNKNOWN_QI, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p))(
        pointer, ctypes.byref(guid(iid)), ctypes.byref(out)
    )
    _check(int(hr), f"QueryInterface({iid})")
    return int(out.value or 0)


_winrt_ready = False


def _winrt_init() -> None:
    """RoInitialize once per process, multithreaded: the pool is free-threaded."""
    global _winrt_ready
    if _winrt_ready:
        return
    if not _on_windows():
        raise CaptureUnavailable("Windows.Graphics.Capture is Windows-only")
    combase = _win_dll("combase.dll")
    combase.RoInitialize.argtypes = [ctypes.c_int]
    combase.RoInitialize.restype = ctypes.c_long
    hr = int(combase.RoInitialize(1))  # RO_INIT_MULTITHREADED
    if hr not in (0, 1):  # S_OK or S_FALSE (already initialised)
        _check(hr, "RoInitialize")
    _winrt_ready = True


def _hstring(text: str) -> ctypes.c_void_p:
    combase = _win_dll("combase.dll")
    combase.WindowsCreateString.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]
    combase.WindowsCreateString.restype = ctypes.c_long
    out = ctypes.c_void_p()
    _check(int(combase.WindowsCreateString(text, len(text), ctypes.byref(out))), "WindowsCreateString")
    return out


def _activate(class_name: str, iid: str) -> int:
    """RoGetActivationFactory, for a WinRT class's static or interop interface."""
    combase = _win_dll("combase.dll")
    combase.RoGetActivationFactory.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(_GUID),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    combase.RoGetActivationFactory.restype = ctypes.c_long
    out = ctypes.c_void_p()
    name = _hstring(class_name)
    hr = int(combase.RoGetActivationFactory(name, ctypes.byref(guid(iid)), ctypes.byref(out)))
    _check(hr, f"RoGetActivationFactory({class_name})")
    return int(out.value or 0)


def _d3d_device() -> tuple[int, int]:
    """A BGRA-capable D3D11 device and its immediate context."""
    d3d11 = _win_dll("d3d11.dll")
    device, context = ctypes.c_void_p(), ctypes.c_void_p()
    feature = ctypes.c_int(0)
    d3d11.D3D11CreateDevice.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_uint,
        ctypes.c_void_p,
        ctypes.c_uint,
        ctypes.c_uint,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    d3d11.D3D11CreateDevice.restype = ctypes.c_long
    hr = int(
        d3d11.D3D11CreateDevice(
            None,
            _D3D_DRIVER_TYPE_HARDWARE,
            None,
            _D3D11_CREATE_DEVICE_BGRA_SUPPORT,
            None,
            0,
            _D3D11_SDK_VERSION,
            ctypes.byref(device),
            ctypes.byref(feature),
            ctypes.byref(context),
        )
    )
    _check(hr, "D3D11CreateDevice")
    return int(device.value or 0), int(context.value or 0)


class _WinRtSession:
    """One window's capture session, polled for frames, no event handler.

    Polling with TryGetNextFrame instead of a FrameArrived delegate is deliberate:
    a WinRT delegate has to be implemented in ctypes as a COM object, and that is
    the part of this binding with the most ways to be subtly wrong. Polling asks
    the same pool the same question with one call.
    """

    def __init__(self, hwnd: int) -> None:
        self.suspended = ""
        self._pool = 0
        self._session = 0
        self._device = 0
        self._context = 0
        self._item = 0
        self._size = _SizeInt32(0, 0)
        try:
            self._open(hwnd)
        except Exception:
            self.close()
            raise

    def _open(self, hwnd: int) -> None:
        _winrt_init()
        interop = _activate("Windows.Graphics.Capture.GraphicsCaptureItem", _IID_ITEM_INTEROP)
        try:
            item = ctypes.c_void_p()
            hr = _method(interop, _ITEM_INTEROP_CREATE_FOR_WINDOW, ctypes.c_void_p, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p))(
                interop, ctypes.c_void_p(hwnd), ctypes.byref(guid(_IID_ITEM)), ctypes.byref(item)
            )
            _check(int(hr), "IGraphicsCaptureItemInterop::CreateForWindow")
            self._item = int(item.value or 0)
        finally:
            _release(interop)
        size = _SizeInt32(0, 0)
        hr = _method(self._item, _ITEM_GET_SIZE, ctypes.POINTER(_SizeInt32))(self._item, ctypes.byref(size))
        _check(int(hr), "IGraphicsCaptureItem::get_Size")
        self._size = size
        if size.Width <= 0 or size.Height <= 0:
            raise CaptureUnavailable(f"item is {size.Width}x{size.Height}")
        self._device, self._context = _d3d_device()
        dxgi = _query(self._device, _IID_DXGI_DEVICE)
        try:
            inspectable = ctypes.c_void_p()
            d3d11 = _win_dll("d3d11.dll")
            d3d11.CreateDirect3D11DeviceFromDXGIDevice.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
            d3d11.CreateDirect3D11DeviceFromDXGIDevice.restype = ctypes.c_long
            hr = int(d3d11.CreateDirect3D11DeviceFromDXGIDevice(ctypes.c_void_p(dxgi), ctypes.byref(inspectable)))
            _check(hr, "CreateDirect3D11DeviceFromDXGIDevice")
            device = int(inspectable.value or 0)
        finally:
            _release(dxgi)
        statics = _activate("Windows.Graphics.Capture.Direct3D11CaptureFramePool", _IID_POOL_STATICS)
        try:
            pool = ctypes.c_void_p()
            hr = _method(
                statics,
                _POOL_STATICS_CREATE_FREE_THREADED,
                ctypes.c_void_p,
                ctypes.c_int,
                ctypes.c_int,
                _SizeInt32,
                ctypes.POINTER(ctypes.c_void_p),
            )(statics, ctypes.c_void_p(device), _B8G8R8A8, 2, size, ctypes.byref(pool))
            _check(int(hr), "Direct3D11CaptureFramePool::CreateFreeThreaded")
            self._pool = int(pool.value or 0)
        finally:
            _release(statics)
        session = ctypes.c_void_p()
        hr = _method(self._pool, _POOL_CREATE_CAPTURE_SESSION, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))(
            self._pool, ctypes.c_void_p(self._item), ctypes.byref(session)
        )
        _check(int(hr), "IDirect3D11CaptureFramePool::CreateCaptureSession")
        self._session = int(session.value or 0)
        hr = _method(self._session, _SESSION_START_CAPTURE)(self._session)
        _check(int(hr), "IGraphicsCaptureSession::StartCapture")

    def next_frame(self, timeout_s: float) -> Frame | None:
        import time

        deadline = time.monotonic() + max(0.0, timeout_s)
        while True:
            frame = self._try_frame()
            if frame is not None:
                return frame
            if time.monotonic() >= deadline:
                return None
            time.sleep(0.008)

    def _try_frame(self) -> Frame | None:
        frame = ctypes.c_void_p()
        hr = _method(self._pool, _POOL_TRY_GET_NEXT_FRAME, ctypes.POINTER(ctypes.c_void_p))(self._pool, ctypes.byref(frame))
        if int(hr) != 0 or not frame.value:
            return None
        pointer = int(frame.value)
        try:
            return self._read(pointer)
        finally:
            _release(pointer)

    def _read(self, frame: int) -> Frame | None:
        surface = ctypes.c_void_p()
        _check(
            int(_method(frame, _FRAME_GET_SURFACE, ctypes.POINTER(ctypes.c_void_p))(frame, ctypes.byref(surface))),
            "IDirect3D11CaptureFrame::get_Surface",
        )
        access = _query(int(surface.value or 0), _IID_DXGI_ACCESS)
        _release(int(surface.value or 0))
        texture = ctypes.c_void_p()
        staging = ctypes.c_void_p()
        try:
            _check(
                int(
                    _method(access, _ACCESS_GET_INTERFACE, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p))(
                        access, ctypes.byref(guid(_IID_TEXTURE_2D)), ctypes.byref(texture)
                    )
                ),
                "IDirect3DDxgiInterfaceAccess::GetInterface",
            )
            desc = _TextureDesc()
            _check(int(_method(int(texture.value or 0), _TEXTURE_GET_DESC, ctypes.POINTER(_TextureDesc))(int(texture.value or 0), ctypes.byref(desc))), "ID3D11Texture2D::GetDesc")
            staged = _TextureDesc()
            staged.Width, staged.Height = desc.Width, desc.Height
            staged.MipLevels, staged.ArraySize = 1, 1
            staged.Format = desc.Format
            staged.SampleDesc_Count = 1
            staged.Usage = _D3D11_USAGE_STAGING
            staged.CPUAccessFlags = _D3D11_CPU_ACCESS_READ
            _check(
                int(
                    _method(self._device, _DEVICE_CREATE_TEXTURE_2D, ctypes.POINTER(_TextureDesc), ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))(
                        self._device, ctypes.byref(staged), None, ctypes.byref(staging)
                    )
                ),
                "ID3D11Device::CreateTexture2D",
            )
            _check(
                int(_method(self._context, _CONTEXT_COPY_RESOURCE, ctypes.c_void_p, ctypes.c_void_p)(self._context, staging, texture)),
                "ID3D11DeviceContext::CopyResource",
            )
            mapped = _MappedSubresource()
            _check(
                int(
                    _method(self._context, _CONTEXT_MAP, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint, ctypes.POINTER(_MappedSubresource))(
                        self._context, staging, 0, _D3D11_MAP_READ, 0, ctypes.byref(mapped)
                    )
                ),
                "ID3D11DeviceContext::Map",
            )
            try:
                if not mapped.pData:
                    return None
                size = int(mapped.RowPitch) * int(desc.Height)
                data = ctypes.string_at(mapped.pData, size)
            finally:
                _method(self._context, _CONTEXT_UNMAP, ctypes.c_void_p, ctypes.c_uint)(self._context, staging, 0)
            return Frame(width=int(desc.Width), height=int(desc.Height), stride=int(mapped.RowPitch), data=data)
        finally:
            _release(int(staging.value or 0))
            _release(int(texture.value or 0))
            _release(access)

    def close(self) -> None:
        for name in ("_session", "_pool", "_device", "_context", "_item"):
            pointer = getattr(self, name, 0)
            setattr(self, name, 0)
            _release(pointer)


def winrt_session(hwnd: int) -> Session:
    """The WinRT session for one window. Unexecuted on the build box."""
    return _WinRtSession(hwnd)
