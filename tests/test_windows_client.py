"""The Windows client pieces, exercised where they can run.

On Linux the platform-free parts are checked; on Windows the same tests plus the
real API calls. The Windows job in CI is what turns the second group from
untested into tested.
"""

from __future__ import annotations

import ctypes
import sys

import pytest

from drishti.client import dpi, win_input

WINDOWS = pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")


@pytest.mark.windows
@WINDOWS
def test_input_structs_match_what_windows_expects() -> None:
    sizes = win_input.struct_sizes()
    assert sizes["INPUT"] == sizes["expected_INPUT"]


def test_the_structs_are_defined_wherever_they_are_imported() -> None:
    sizes = win_input.struct_sizes()
    assert sizes["INPUT"] >= sizes["MOUSEINPUT"]
    assert sizes["expected_INPUT"] in (28, 40)


def test_the_union_is_as_large_as_its_biggest_member() -> None:
    assert ctypes.sizeof(win_input.INPUT) >= ctypes.sizeof(win_input.MOUSEINPUT)


def test_a_non_windows_machine_refuses_instead_of_pretending() -> None:
    if sys.platform == "win32":
        pytest.skip("this is the Windows path")
    with pytest.raises(OSError):
        win_input.move(10, 10, (0, 0, 100, 100))
    with pytest.raises(OSError):
        dpi.desktop()


@pytest.mark.windows
@WINDOWS
def test_dpi_awareness_can_be_set() -> None:
    assert dpi.enable() is True


@pytest.mark.windows
@WINDOWS
def test_the_desktop_rectangle_is_plausible() -> None:
    desktop = dpi.desktop()
    assert desktop.width > 0 and desktop.height > 0
    assert desktop.contains(desktop.x, desktop.y)


@pytest.mark.windows
@WINDOWS
def test_absolute_mapping_lands_inside_the_virtual_desktop() -> None:
    desktop = dpi.desktop()
    win_input.move(desktop.x + desktop.width // 2, desktop.y + desktop.height // 2,
                   (desktop.x, desktop.y, desktop.width, desktop.height))


def test_a_mouse_event_carries_its_flags_and_data() -> None:
    item = win_input._mouse(win_input.MOUSEEVENTF_WHEEL, data=-240)
    assert item.type == win_input.INPUT_MOUSE
    assert item.union.mi.dwFlags == win_input.MOUSEEVENTF_WHEEL
    assert item.union.mi.mouseData & 0xFFFFFFFF == (-240) & 0xFFFFFFFF


def test_a_key_event_carries_its_scan_code_and_flags() -> None:
    item = win_input._key(scan=0x41, flags=win_input.KEYEVENTF_UNICODE)
    assert item.type == win_input.INPUT_KEYBOARD
    assert item.union.ki.wScan == 0x41
    assert item.union.ki.dwFlags == win_input.KEYEVENTF_UNICODE


def test_typing_builds_one_down_and_one_up_per_utf16_unit(monkeypatch) -> None:
    sent: list[list] = []

    def fake_send(inputs):
        sent.append(list(inputs))
        return len(inputs)

    monkeypatch.setattr(win_input, "_send", fake_send)
    win_input.type_text("ab", per_char_s=0)
    assert len(sent[0]) == 4  # a down, a up, b down, b up
    assert sent[0][0].union.ki.wScan == ord("a")
    assert sent[0][1].union.ki.dwFlags & win_input.KEYEVENTF_KEYUP


def test_pressing_keys_releases_in_reverse_order(monkeypatch) -> None:
    sent: list[list] = []
    monkeypatch.setattr(win_input, "_send", lambda inputs: sent.append(list(inputs)) or len(inputs))
    win_input.press_keys([0x11, 0x53])
    order = [item.union.ki.wVk for item in sent[0]]
    assert order == [0x11, 0x53, 0x53, 0x11]
    assert sent[0][0].union.ki.dwFlags == 0
    assert sent[0][3].union.ki.dwFlags & win_input.KEYEVENTF_KEYUP


def test_a_click_moves_then_presses_then_releases(monkeypatch) -> None:
    sent: list[list] = []
    monkeypatch.setattr(win_input, "_send", lambda inputs: sent.append(list(inputs)) or len(inputs))
    win_input.click(100, 200, (0, 0, 1920, 1080), button="right")
    flags = [item.union.mi.dwFlags for item in sent[0]]
    assert flags[0] & win_input.MOUSEEVENTF_MOVE
    assert flags[1] == win_input.MOUSEEVENTF_RIGHTDOWN
    assert flags[2] == win_input.MOUSEEVENTF_RIGHTUP


def test_a_double_click_sends_five_events(monkeypatch) -> None:
    sent: list[list] = []
    monkeypatch.setattr(win_input, "_send", lambda inputs: sent.append(list(inputs)) or len(inputs))
    win_input.click(10, 10, (0, 0, 100, 100), double=True)
    assert len(sent[0]) == 5


def test_scrolling_converts_to_wheel_units(monkeypatch) -> None:
    sent: list[list] = []
    monkeypatch.setattr(win_input, "_send", lambda inputs: sent.append(list(inputs)) or len(inputs))
    win_input.scroll(-2)
    assert sent[0][0].union.mi.mouseData & 0xFFFFFFFF == (-240) & 0xFFFFFFFF
