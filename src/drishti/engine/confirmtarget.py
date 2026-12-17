"""Read the exact Windows target of a confirmation, without acting on it."""

from __future__ import annotations

import asyncio
import importlib
import sys
import threading
from dataclasses import dataclass
from typing import Any

from .controlguard import Control

CAPABILITY = "confirm.target.windows"
UNAVAILABLE = "confirm.unavailable"
READ_SECONDS = 2.0


class NoConfirmationWindow(RuntimeError):
    """The client could not put a confirmation on an interactive desktop."""


@dataclass(frozen=True)
class Target:
    control: Control
    runtime_id: tuple[int, ...]
    focus_id: tuple[int, ...]
    editable: bool = False
    is_password: bool = False

    @property
    def text_field(self) -> bool:
        return self.control.enabled and self.editable and not self.is_password

    def binding(self, point: tuple[int, int] | None) -> dict[str, Any]:
        return {
            "point": list(point) if point is not None else None,
            "window": self.control.window,
            "role": self.control.role,
            "name": self.control.name,
            "bounds": list(self.control.bounds),
            "runtime_id": list(self.runtime_id),
            "focus_id": list(self.focus_id),
        }


def _read_standard_edit(user32: Any, hwnd: int, thread: int, pid: int) -> Target | None:
    """A classic Win32 Edit exposes its real identity and focus without a UIA provider."""
    import ctypes
    from ctypes import wintypes

    class GuiThreadInfo(ctypes.Structure):
        _fields_ = [
            ("size", wintypes.DWORD),
            ("flags", wintypes.DWORD),
            ("active", wintypes.HWND),
            ("focus", wintypes.HWND),
            ("capture", wintypes.HWND),
            ("menu", wintypes.HWND),
            ("move_size", wintypes.HWND),
            ("caret", wintypes.HWND),
            ("caret_rect", wintypes.RECT),
        ]

    info = GuiThreadInfo()
    info.size = ctypes.sizeof(info)
    if not user32.GetGUIThreadInfo(thread, ctypes.byref(info)) or not info.focus or info.active != hwnd:
        return None
    focus = ctypes.c_void_p(info.focus)
    cls = ctypes.create_unicode_buffer(32)
    if not user32.GetClassNameW(focus, cls, len(cls)) or cls.value.lower() != "edit":
        return None
    focus_pid = wintypes.DWORD()
    if not user32.GetWindowThreadProcessId(focus, ctypes.byref(focus_pid)) or focus_pid.value != pid:
        return None
    if not user32.IsChild(ctypes.c_void_p(hwnd), focus) or not user32.IsWindowVisible(focus):
        return None
    rect, name = wintypes.RECT(), ctypes.create_unicode_buffer(256)
    if not user32.GetWindowRect(focus, ctypes.byref(rect)):
        return None
    user32.GetWindowTextW(ctypes.c_void_p(hwnd), name, len(name))  # caption, never the document text
    box = rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top
    if min(box[2:]) <= 0 or user32.GetForegroundWindow() != hwnd:
        return None
    identity = (int(info.focus),)
    style = int(user32.GetWindowLongW(focus, -16))  # GWL_STYLE
    return Target(
        Control(0, "edit", name.value, box, bool(user32.IsWindowEnabled(focus)), f"win32:{hwnd}:{pid}"),
        identity,
        identity,
        editable=bool(style) and not bool(style & 0x0800),  # ES_READONLY
        is_password=bool(style & 0x0020),  # ES_PASSWORD
    )


def _read(point: tuple[int, int] | None) -> Target | None:
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    from drishti._win32 import ensure_dpi_aware
    from drishti.structure.uia_win import role_for

    ensure_dpi_aware()
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    hwnd = user32.GetForegroundWindow()
    pid = wintypes.DWORD()
    if not hwnd:
        return None
    thread = user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not thread or not pid.value:
        return None
    if point is None and (edit := _read_standard_edit(user32, hwnd, thread, pid.value)) is not None:
        return edit
    auto = importlib.import_module("uiautomation")
    with auto.UIAutomationInitializerInThread():
        focus = auto.GetFocusedControl()
        control = focus if point is None else auto.ControlFromPoint(*point)
        # A top-level window or overlay in front of the expected app is not
        # the app's control, even when it has the same name and position.
        if control is None or control.ProcessId != pid.value or control.IsOffscreen:
            return None
        rect = control.BoundingRectangle
        box = (int(rect.left), int(rect.top), int(rect.width()), int(rect.height()))
        role = role_for(str(control.ControlTypeName))
        name = str(control.Name).strip()
        identity = tuple(control.GetRuntimeId() or ())
        focus_id = tuple(focus.GetRuntimeId() or ()) if focus is not None else ()
        if not role or not identity or not focus_id or min(box[2:]) <= 0:
            return None
        if user32.GetForegroundWindow() != hwnd:
            return None
        password = bool(control.IsPassword)
        editable = False
        if point is None and role in {"edit", "document"} and not password:
            # Edit role alone is not evidence of a writable or non-password field.
            pattern = control.GetPattern(auto.PatternId.ValuePattern)
            editable = pattern is not None and pattern.IsReadOnly is False
        return Target(Control(0, role, name, box, bool(control.IsEnabled), f"{hwnd}:{pid.value}"),
                      identity, focus_id, editable=editable, is_password=password)


async def read_target(point: tuple[int, int] | None) -> Target | None:
    """A live read, bounded even when another app's accessibility provider is stuck."""
    loop = asyncio.get_running_loop()
    answer: asyncio.Future[Target | None] = loop.create_future()

    def publish(value: Target | None) -> None:
        if not answer.done():
            answer.set_result(value)

    def work() -> None:
        try:
            value = _read(point)
        except Exception:
            value = None
        try:
            loop.call_soon_threadsafe(publish, value)
        except RuntimeError:  # session and its loop have already closed
            pass

    threading.Thread(target=work, name="confirm-target", daemon=True).start()
    try:
        return await asyncio.wait_for(answer, READ_SECONDS)
    except TimeoutError:
        return None


async def matches_binding(binding: Any) -> bool:
    """Check again immediately before injection, after the dispatcher's visual beat."""
    if not isinstance(binding, dict) or "point" not in binding:
        return False
    point = binding["point"]
    if point is not None and not (isinstance(point, list) and len(point) == 2 and all(type(x) is int for x in point)):
        return False
    xy = None if point is None else (point[0], point[1])
    target = await read_target(xy)
    return bool(target and target.control.enabled and target.binding(xy) == binding)


async def matches_text_focus(binding: Any) -> bool:
    target = await read_target(None)
    return bool(target and target.text_field and target.binding(None) == binding)
