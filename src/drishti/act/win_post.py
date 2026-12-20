"""The Win32 calls background posting needs, and no others.

`act/background.py` decides what to post and to which window; this file is how
Windows is asked. The split is on purpose: everything that can be wrong in a way a
test can catch (the message a line becomes, the lparam it carries, whether a point
belongs to the target) lives in the pure module, and this one is only calls.

Two facts this file is careful about, because both have silently wrong answers:

* A window's process is read as a pid *and* a creation time. Windows reuses pids,
  so a pid alone can name a different run of the same program a second later.
* PostMessageW returning true means the message reached the window's queue, not
  that the app acted on it. Nothing here reports an effect: the caller looks at the
  field or the control, and `act/background.py` has the words for that answer.

Nothing in this file moves the pointer or presses a key. That is the point of it.
"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from typing import Any, TypeAlias

from drishti._win32 import ensure_dpi_aware

from .background import Msg, Target

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

# typeshed declares these on Windows targets only and the type check runs on Linux,
# so each names the type the checker should use rather than one that runs: off Windows
# the branch is unreachable, and `_win32.py` keeps the same shape for the same reason.
if sys.platform == "win32":
    _Dll: TypeAlias = ctypes.WinDLL
    _WinFunc: TypeAlias = ctypes.WINFUNCTYPE
else:
    # Nothing here is ever called off Windows; the names exist so the checker has a
    # type for a module that imports cleanly on any platform.
    _Dll: TypeAlias = Any
    _WinFunc: TypeAlias = Any

class GUITHREADINFO(ctypes.Structure):
    """What a window's own thread says about focus, caret and active window.

    A window that is not in front has no focus window in the usual sense, so a
    background app's caret and active window are the two places its keyboard input
    is really going. Reading all three is what lets a posted keystroke land where a
    person's keystroke would have.
    """

    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hwndActive", wintypes.HWND),
        ("hwndFocus", wintypes.HWND),
        ("hwndCapture", wintypes.HWND),
        ("hwndMenuOwner", wintypes.HWND),
        ("hwndMoveSize", wintypes.HWND),
        ("hwndCaret", wintypes.HWND),
        ("rcCaret", wintypes.RECT),
    ]


def creation_time(handle: int) -> int:
    """A process creation time as one integer, or 0 when it cannot be read.

    The two halves of the FILETIME are packed the way the comparison needs them:
    the value is only ever compared with another value read the same way, and the
    high half is what makes it differ between two runs of one program.
    """
    low, high = handle & 0xFFFFFFFF, (handle >> 32) & 0xFFFFFFFF
    return (high << 32) | low


def window_label(exe: str, pid: int, klass: str = "") -> str:
    """How a window is named in an answer: the program, its process, and its class.

    Pure, so the sentence a person reads is testable on any machine. The class is the
    part that says whether a posted message went to a control or to the frame around it.
    """
    label = f"{exe} (pid {pid})" if exe and pid else (f"pid {pid}" if pid else "")
    return f"{label} [{klass}]" if label and klass else label


class WinDesk:
    """The desktop, through ctypes. One per client, built on the desktop thread."""

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise RuntimeError("background posting is a Windows path; this is not Windows")
        ensure_dpi_aware()
        self._user32: Any = _Dll("user32", use_last_error=True)
        self._kernel32: Any = _Dll("kernel32", use_last_error=True)
        self._user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        self._user32.PostMessageW.restype = wintypes.BOOL

    # -- windows ------------------------------------------------------------

    def window_at(self, x: float, y: float) -> int:  # pragma: no cover - a Windows call
        point = wintypes.POINT(int(round(x)), int(round(y)))
        handle = self._user32.WindowFromPoint(point)
        return int(handle or 0)

    def owner(self, handle: int) -> tuple[int, int] | None:  # pragma: no cover - a Windows call
        """The pid and creation time behind a window, or None when it cannot be read."""
        if not handle:
            return None
        pid = wintypes.DWORD()
        self._user32.GetWindowThreadProcessId(wintypes.HWND(handle), ctypes.byref(pid))
        if not pid.value:
            return None
        process = self._kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not process:
            return None
        try:
            created = wintypes.FILETIME()
            exited = wintypes.FILETIME()
            kernel = wintypes.FILETIME()
            user = wintypes.FILETIME()
            if not self._kernel32.GetProcessTimes(
                process,
                ctypes.byref(created),
                ctypes.byref(exited),
                ctypes.byref(kernel),
                ctypes.byref(user),
            ):
                return None
            packed = (created.dwHighDateTime << 32) | created.dwLowDateTime
            return (int(pid.value), int(packed))
        finally:
            self._kernel32.CloseHandle(process)

    def name(self, handle: int) -> str:  # pragma: no cover - a Windows call
        """What a person calls the program behind a window: "notepad.exe (pid 4242)".

        The window's class is in it too. A posted click that does nothing is either aimed
        at the wrong window or at a window that ignores messages, and the class is what
        tells those apart in a log: `...BUTTON...` is the control, a frame's class is not.
        """
        if not handle:
            return ""
        pid = wintypes.DWORD()
        self._user32.GetWindowThreadProcessId(wintypes.HWND(handle), ctypes.byref(pid))
        klass = ""
        try:
            buffer = ctypes.create_unicode_buffer(256)
            if self._user32.GetClassNameW(wintypes.HWND(handle), buffer, len(buffer)):
                klass = buffer.value
        except Exception:
            klass = ""
        exe = ""
        process = self._kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value) if pid.value else 0
        if process:
            try:
                size = wintypes.DWORD(1024)
                path = ctypes.create_unicode_buffer(1024)
                if self._kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size)):
                    exe = path.value.replace("\\", "/").rsplit("/", 1)[-1]
            finally:
                self._kernel32.CloseHandle(process)
        return window_label(exe, int(pid.value), klass)

    def to_client(self, handle: int, x: float, y: float) -> tuple[int, int]:  # pragma: no cover - a Windows call
        point = wintypes.POINT(int(round(x)), int(round(y)))
        if not self._user32.ScreenToClient(wintypes.HWND(handle), ctypes.byref(point)):
            return (int(round(x)), int(round(y)))
        return (int(point.x), int(point.y))

    def keys_to(self, target: Target) -> int:  # pragma: no cover - a Windows call
        """The window of `target` that takes keys when the app is not in front.

        The thread's focus window first, then its caret's window, then its active
        window, then the top-level window itself: each is where a keystroke would
        have gone if the person had been typing into that app. Every candidate is
        checked against the target's pid and creation time, because a window that
        changed hands mid-line is not the app this line was planned for.
        """
        top = self._top_window(target.pid)
        if not top:
            return 0
        thread = self._user32.GetWindowThreadProcessId(wintypes.HWND(top), None)
        candidates: list[int] = []
        info = GUITHREADINFO()
        info.cbSize = ctypes.sizeof(GUITHREADINFO)
        if thread and self._user32.GetGUIThreadInfo(thread, ctypes.byref(info)):
            candidates = [int(info.hwndFocus or 0), int(info.hwndCaret or 0), int(info.hwndActive or 0)]
        candidates.append(top)
        for handle in candidates:
            if handle and target.owns(self.owner(handle)):
                return handle
        return 0

    def _top_window(self, pid: int) -> int:  # pragma: no cover - a Windows call
        """The first visible, titled top-level window of a process."""
        found: list[int] = []
        callback_type = _WinFunc(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        handles: list[int] = []

        def collect(hwnd: int, _param: int) -> bool:
            handles.append(int(hwnd))
            return True

        self._user32.EnumWindows(callback_type(collect), 0)
        for hwnd in handles:
            if not self._user32.IsWindowVisible(wintypes.HWND(hwnd)):
                continue
            owner = wintypes.DWORD()
            self._user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(owner))
            if int(owner.value) != pid:
                continue
            if self._user32.GetWindowTextLengthW(wintypes.HWND(hwnd)) > 0:
                found.append(int(hwnd))
        return found[0] if found else 0

    def post(self, handle: int, msg: Msg) -> str:  # pragma: no cover - a Windows call
        """Post one message; empty when Windows took it, otherwise why it did not."""
        posted = self._user32.PostMessageW(
            wintypes.HWND(handle), wintypes.UINT(msg.msg), wintypes.WPARAM(msg.wparam), wintypes.LPARAM(msg.lparam)
        )
        if posted:
            return ""
        error = ctypes.get_last_error()  # type: ignore[attr-defined]
        if error == 5:
            # UIPI: a lower-integrity process cannot post to a higher one. This is the
            # ordinary reason an app cannot be driven in the background at all, and it
            # is a fact about the app rather than about the line.
            from drishti.failures import row as failure_row

            return failure_row("elevated_window").sentence
        return f"Windows refused the message (error {error or 'unknown'})"


class WinKeys:
    """The key tables, read from Windows: virtual-key code, scan code, extended bit."""

    def __init__(self) -> None:
        from .windows import EXTENDED_VKS, VK_NAMES

        self._names = VK_NAMES
        self._extended = EXTENDED_VKS
        self._user32: Any = _Dll("user32")

    def vk(self, key: str) -> int | None:
        return self._names.get(key)

    def scan(self, vk: int) -> int:  # pragma: no cover - a Windows call
        # MAPVK_VK_TO_VSC: the scan code a real keyboard sends for this key.
        return int(self._user32.MapVirtualKeyW(vk, 0)) & 0xFF

    def extended(self, vk: int) -> bool:
        return vk in self._extended
