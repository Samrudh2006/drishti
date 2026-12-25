"""Windows UI Automation runner for built-in Calculator and Guide highlight.

Keeps authority with the user:
- Calculator mode presses named UIA buttons, reads back the display text, and
  stops immediately if the result does not match `expected_result`.
- Guide mode locates the named control and draws a visual highlight frame around
  it without clicking or pressing it.
"""

from __future__ import annotations

import subprocess
import sys
import time
from typing import Any
from drishti import win_signatures

_DIGIT_NAMES: dict[str, str] = {
    "0": "Zero",
    "1": "One",
    "2": "Two",
    "3": "Three",
    "4": "Four",
    "5": "Five",
    "6": "Six",
    "7": "Seven",
    "8": "Eight",
    "9": "Nine",
    "+": "Plus",
    "-": "Minus",
    "−": "Minus",
    "*": "Multiply by",
    "×": "Multiply by",
    "/": "Divide by",
    "÷": "Divide by",
    "=": "Equals",
    "C": "Clear",
}


def button_names_for_expression(expr: str) -> list[str]:
    """Convert an expression like '48 × 7' into Windows Calculator UIA button names."""
    out: list[str] = ["Clear"]
    for ch in expr:
        if ch in _DIGIT_NAMES:
            out.append(_DIGIT_NAMES[ch])
    out.append("Equals")
    return out


def _find_calc_window(auto: Any, timeout_s: float = 5.0) -> Any:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        win = auto.WindowControl(searchDepth=1, Name="Calculator")
        if win.Exists(0.2, 0.05):
            return win
        time.sleep(0.2)
    return None


def run_calculator_uia(expr: str, expected_result: str) -> tuple[bool, str]:
    """Drive Windows Calculator via UIA and verify the displayed result."""
    if sys.platform != "win32":
        return (False, "Windows Calculator UIA is only available on Windows.")
    try:
        import importlib

        auto: Any = importlib.import_module("uiautomation")
    except Exception as exc:
        return (False, f"uiautomation unavailable: {exc}")

    win = _find_calc_window(auto, timeout_s=0.6)
    if win is None:
        subprocess.Popen(["calc.exe"])
        win = _find_calc_window(auto, timeout_s=6.0)
    if win is None:
        return (False, "Calculator window did not open.")

    try:
        win.SetActive()
    except Exception:
        pass

    for name in button_names_for_expression(expr):
        btn = win.ButtonControl(Name=name)
        if not btn.Exists(1.5, 0.05):
            return (False, f"Calculator button '{name}' not found (ensure Standard mode).")
        btn.Click(simulateMove=False)
        time.sleep(0.08)

    res_ctrl = win.TextControl(AutomationId="CalculatorResults")
    if not res_ctrl.Exists(1.5, 0.05):
        return (False, "Could not read CalculatorResults display.")
    raw = str(res_ctrl.Name or "").strip()
    digits = raw.replace("Display is", "").strip()
    if digits != expected_result:
        return (False, f"Result mismatch: Calculator showed '{digits}', expected '{expected_result}'.")
    return (True, f"Calculator verified: {digits}")


def highlight_control_uia(window_title: str, control_name: str, *, duration_s: float = 1.6) -> tuple[bool, str]:
    """Highlight a named control on Windows without pressing it."""
    if sys.platform != "win32":
        return (False, "Windows UIA highlight is only available on Windows.")
    try:
        import ctypes
        import importlib

        auto: Any = importlib.import_module("uiautomation")
    except Exception as exc:
        return (False, f"uiautomation unavailable: {exc}")

    win = auto.WindowControl(searchDepth=1, SubName=window_title or "Calculator")
    if not win.Exists(1.5, 0.05):
        return (False, f"Window '{window_title or 'Calculator'}' not found.")

    target = _DIGIT_NAMES.get(control_name, control_name)
    ctrl = win.Control(Name=target)
    if not ctrl.Exists(1.5, 0.05):
        return (False, f"Control '{target}' not found inside '{win.Name}'.")

    rect = ctrl.BoundingRectangle
    try:
        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        win_signatures.declare(user32, "user32")
        win_signatures.declare(gdi32, "gdi32")
        hdc = user32.GetDC(0)
        pen = gdi32.CreatePen(0, 4, 0x003BA1E9)
        old_pen = gdi32.SelectObject(hdc, pen)
        old_brush = gdi32.SelectObject(hdc, gdi32.GetStockObject(5))
        gdi32.Rectangle(hdc, int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
        time.sleep(duration_s)
        gdi32.SelectObject(hdc, old_pen)
        gdi32.SelectObject(hdc, old_brush)
        gdi32.DeleteObject(pen)
        user32.ReleaseDC(0, hdc)
        user32.InvalidateRect(0, None, True)
    except Exception:
        pass
    return (True, f"Highlighted '{target}' in '{win.Name}' without pressing it.")
