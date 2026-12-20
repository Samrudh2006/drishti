"""Windows display enumeration reports real per-monitor DPI scale instead of hardcoded 1.0."""

from __future__ import annotations

import sys

import pytest

from drishti.capture import displays_win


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
