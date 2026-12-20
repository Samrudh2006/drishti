"""Windows display enumeration reports real per-monitor DPI scale instead of hardcoded 1.0."""

from __future__ import annotations

import sys

import pytest

# `displays_win` calls `ctypes.WinDLL` and `ctypes.WINFUNCTYPE` at import, so it cannot be
# imported on Linux or macOS at all - and an import at module scope made collection fail
# there, which took every job in the suite down with one AttributeError. The product imports
# this module inside the functions that need it (capture/displays.py, clickmark.py), and
# tests/test_everything_imports.py already lists it as Windows-only; this file was the one
# place that did not.
if sys.platform == "win32":  # pragma: no cover - the guard is the point
    from drishti.capture import displays_win
else:
    displays_win = None  # type: ignore[assignment]

pytestmark = pytest.mark.skipif(
    sys.platform != "win32", reason="Win32 display enumeration"
)


@pytest.mark.parametrize(
    ("dpi", "expected"),
    [
        (96, 1.0),
        (120, 1.25),
        (144, 1.5),
        (192, 2.0),
    ],
)
def test_dpi_to_scale_mapping(dpi: int, expected: float) -> None:
    assert displays_win.dpi_to_scale(dpi) == expected


@pytest.mark.skipif(sys.platform != "win32", reason="Windows-only monitor DPI check")
def test_real_monitor_scale_matches_system_dpi() -> None:
    import ctypes

    displays = displays_win.list_displays()
    sys_dpi = ctypes.WinDLL("user32").GetDpiForSystem()
    expected = round(sys_dpi / 96.0, 2)
    assert displays, "no displays returned"
    main = next((d for d in displays if d.is_main), displays[0])
    assert main.scale == expected, f"expected scale {expected} for {sys_dpi} DPI, got {main.scale}"
