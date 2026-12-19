"""The eye is the handle: a press on it moves the surface, and the spot is remembered.

He asked for the eye to be movable rather than fixed where it opens, so this holds the
four things that make moving it safe:

* a press on the eye takes hold of the window, and a press that does not move does
  nothing - dragging and clicking cannot be confused, because the answers still fire on
  mouse-down and the eye never answers anything;
* the answers and the mode word are still clicks, and a drag cannot start on them;
* the spot is the eye's own, kept in the client's state folder, and it comes back on the
  next start;
* the eye is clamped inside the work area, so a drop over the edge cannot leave a
  surface nobody can see or reach.

The window is driven through the same fake user32 the placement tests use: no Windows
here, so the messages are delivered to the window procedure directly.
"""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any

from drishti.pill import draw, hit, win
from drishti.pill.face import remember
from drishti.pill.model import PillModel
from drishti.pill.theme import PillTheme

from tests.test_pill import FakeUser32, fake_loader, with_work_area

WORK = (0, 0, 1920, 1040)


def _window(place: Path | None = None) -> tuple[win.PillWindow, FakeUser32]:
    user32, gdi32 = with_work_area(*WORK)
    window = win.PillWindow(PillTheme(), dlls=fake_loader(user32, gdi32), interactive=True)
    window.open()
    if place is not None:
        window.set_place(place)
    return window, user32


def _show(window: win.PillWindow, model: PillModel) -> dict[str, Any]:
    geometry = draw.panel_geometry(model, window.theme, time.monotonic())
    window.show(draw.render(model, window.theme, at=time.monotonic()), geometry)
    return geometry


def _press(window: win.PillWindow, x: float, y: float) -> int:
    answer = int(window._default_proc(4242, win.WM_LBUTTONDOWN, 0, (int(y) << 16) | (int(x) & 0xFFFF)))
    window.deliver()  # the press is answered off the message pump, not inside it
    return answer


def _release(window: win.PillWindow) -> int:
    answer = int(window._default_proc(4242, win.WM_LBUTTONUP, 0, 0))
    window.deliver()
    return answer


def _pointers(user32: FakeUser32, *places: tuple[int, int]) -> list[tuple[int, int]]:
    """Make GetCursorPos report these places, one per call, then hold the last."""
    remaining = list(places)
    seen: list[tuple[int, int]] = []

    def GetCursorPos(ptr: Any) -> int:
        point = ctypes.cast(ptr, ctypes.POINTER(wintypes.POINT)).contents
        where = remaining.pop(0) if len(remaining) > 1 else remaining[0]
        point.x, point.y = where
        seen.append(where)
        return 1

    user32.GetCursorPos = GetCursorPos  # type: ignore[method-assign]
    return seen


def _eye_centre(geometry: dict[str, Any]) -> tuple[int, int]:
    eye = geometry["eye"]
    return (int((eye[0] + eye[2]) / 2), int((eye[1] + eye[3]) / 2))


def _eye_on_screen(window: win.PillWindow, model: PillModel, geometry: dict[str, Any]) -> tuple[int, int, int, int]:
    width = int(round(float(geometry["width"])))
    height = int(round(float(geometry["height"])))
    x, y = window.position(WORK[2], WORK[3], height=height, width=width, eye=window._eye_offset((width, height)))
    eye = geometry["eye"]
    scale = window.theme.scale
    return (
        x + int(round(float(eye[0]) * scale)),
        y + int(round(float(eye[1]) * scale)),
        x + int(round(float(eye[2]) * scale)),
        y + int(round(float(eye[3]) * scale)),
    )


# --- a press on the eye is a drag, and nothing else ---------------------------


def test_a_press_on_the_eye_takes_hold_and_answers_nothing() -> None:
    window, user32 = _window()
    clicked: list[str] = []
    window.on_click = clicked.append
    geometry = _show(window, PillModel())
    _pointers(user32, (960, 60))

    x, y = _eye_centre(geometry)
    _press(window, x, y)

    assert clicked == [], "a press on the eye answered something"
    assert window._drag is not None, "a press on the eye did not take hold of the surface"


def test_a_press_that_does_not_move_keeps_nothing_and_saves_nothing(tmp_path: Path) -> None:
    place = tmp_path / "pill-position.json"
    window, user32 = _window(place)
    geometry = _show(window, PillModel())
    _pointers(user32, (960, 60), (961, 60))

    x, y = _eye_centre(geometry)
    _press(window, x, y)
    window._default_proc(4242, win.WM_MOUSEMOVE, 0, ((y + 1) << 16) | x)
    _release(window)

    assert window.anchor() is None, "a press that did not move placed the eye"
    assert not place.exists(), "a press that did not move was saved as a position"
    assert "moved" not in window.calls, "the window moved for a press that did not"


def test_the_answers_are_still_clicks_and_do_not_start_a_drag() -> None:
    window, user32 = _window()
    clicked: list[str] = []
    window.on_click = clicked.append
    model = PillModel().ask("Run this? open chrome", time.monotonic() + 20)
    geometry = _show(window, model)
    _pointers(user32, (960, 60))

    box = geometry["decision"]
    _press(window, (box[0] + box[2]) / 2, (box[1] + box[3]) / 2)

    assert clicked == [hit.YES], f"a press on Yes reported {clicked}"
    assert window._drag is None, "a press on an answer took hold of the surface"


def test_the_mode_word_is_a_click_and_not_a_handle() -> None:
    window, user32 = _window()
    clicked: list[str] = []
    window.on_click = clicked.append
    geometry = _show(window, PillModel().plan(["open Chrome"]).set_mode("dry-run"))
    _pointers(user32, (960, 60))

    box = geometry["mode_box"]
    _press(window, (box[0] + box[2]) / 2, (box[1] + box[3]) / 2)

    assert clicked == [hit.MODE], f"a press on the mode word reported {clicked}"
    assert window._drag is None, "the mode word became a drag handle"


def test_the_margin_around_the_eye_is_not_a_handle() -> None:
    window, user32 = _window()
    geometry = _show(window, PillModel())
    eye = geometry["eye"]
    _pointers(user32, (960, 60))

    _press(window, eye[2] + 3, eye[1] + 3)  # the 6px margin, not the eye

    assert window._drag is None, "the empty margin around the eye took hold of the surface"


# --- dragging moves the window, and the spot is kept ---------------------------


def test_dragging_the_eye_moves_the_window_and_remembers_the_spot(tmp_path: Path) -> None:
    place = tmp_path / "pill-position.json"
    window, user32 = _window(place)
    geometry = _show(window, PillModel())
    # The press, then the pointer 200 right and 120 down.
    _pointers(user32, (960, 60), (1160, 180))

    x, y = _eye_centre(geometry)
    _press(window, x, y)
    window._default_proc(4242, win.WM_MOUSEMOVE, 0, ((y + 120) << 16) | (x + 200))
    window.deliver()
    _release(window)

    anchor = window.anchor()
    assert anchor == (886 + 200, 30 + 120), f"the eye was left at {anchor}"
    assert place.exists(), "the spot was not remembered"
    assert "moved" in window.calls, "the window did not move with the pointer"


def test_the_spot_comes_back_on_the_next_start(tmp_path: Path) -> None:
    place = tmp_path / "pill-position.json"
    remember(place, 420, 300)

    window, _ = _window(place)
    assert window.anchor() == (420, 300), "the saved spot was not taken"

    geometry = _show(window, PillModel())
    left, top, _, _ = _eye_on_screen(window, PillModel(), geometry)
    assert (left, top) == (420, 300), "the eye did not come back where it was left"


def test_a_saved_spot_off_this_screen_is_clamped_not_restored_as_is(tmp_path: Path) -> None:
    """A monitor that has since been unplugged is a spot nobody can see or press."""
    place = tmp_path / "pill-position.json"
    remember(place, 5000, 5000)

    window, _ = _window(place)
    anchor = window.anchor()
    assert anchor is not None
    geometry = _show(window, PillModel())
    left, top, right, bottom = _eye_on_screen(window, PillModel(), geometry)
    assert left >= WORK[0] and top >= WORK[1], f"the eye came back off the screen at {(left, top)}"
    assert right <= WORK[2] and bottom <= WORK[3], f"the eye came back past the work area at {(right, bottom)}"


def test_a_drop_past_the_edge_keeps_the_eye_inside_the_work_area(tmp_path: Path) -> None:
    place = tmp_path / "pill-position.json"
    window, user32 = _window(place)
    geometry = _show(window, PillModel())
    _pointers(user32, (960, 60), (3000, 3000))

    x, y = _eye_centre(geometry)
    _press(window, x, y)
    window._default_proc(4242, win.WM_MOUSEMOVE, 0, (3000 << 16) | 3000)
    _release(window)

    anchor = window.anchor()
    assert anchor is not None
    assert anchor[0] + window.theme.eye_w <= WORK[2], f"the eye was dropped past the right edge: {anchor}"
    assert anchor[1] + window.theme.eye_h <= WORK[3], f"the eye was dropped past the bottom edge: {anchor}"


# --- the surface still opens around the eye, wherever it was put --------------


def test_the_eye_stays_where_it_was_put_when_the_surface_opens() -> None:
    """The reason the spot is the eye's and not the window's.

    The frame is 160 wide at rest and 420 when there is something to say, and its
    height changes with every row. The eye's own box on the desktop is the same in all
    of them, which is what makes the surface safe to move: opening it cannot slide the
    thing the person just placed.
    """
    window, _ = _window()
    window.set_anchor(700, 320)
    boxes = set()
    for model in (PillModel(), PillModel().heard("open chrome"), PillModel().plan(["one", "two", "three"])):
        geometry = draw.panel_geometry(model, window.theme, time.monotonic())
        boxes.add(_eye_on_screen(window, model, geometry))
    assert len(boxes) == 1, f"the eye moved on the screen when the surface opened: {sorted(boxes)}"


def test_dragging_while_the_surface_is_open_moves_the_whole_surface(tmp_path: Path) -> None:
    """The eye is the handle and the card is attached to it, so both move.

    The alternative - moving only the resting eye - would mean the card stays behind
    while the eye it belongs to leaves, which is two surfaces pretending to be one.
    """
    place = tmp_path / "pill-position.json"
    window, user32 = _window(place)
    model = PillModel().plan(["open Chrome", "type the search", "press Enter"])
    geometry = _show(window, model)
    frame = (int(round(float(geometry["width"]))), int(round(float(geometry["height"]))))
    _pointers(user32, (960, 60), (760, 260))

    x, y = _eye_centre(geometry)
    _press(window, x, y)
    window._default_proc(4242, win.WM_MOUSEMOVE, 0, ((y + 200) << 16) | (x - 200))
    window.deliver()
    _release(window)

    moved = [call for call in window.calls if call == "moved"]
    assert moved, "the surface did not move"
    assert user32.window_size == frame, f"the moved window was {user32.window_size}, not the open surface's {frame}"
    anchor = window.anchor()
    assert anchor == (886 - 200, 30 + 200), f"the eye was left at {anchor}"
    # And the whole surface, not just the eye, is where the drag put it: the frame is
    # placed around the new anchor, so the card travels with the eye.
    width, height = frame
    x, y = window.position(WORK[2], WORK[3], height=height, width=width, eye=window._eye_offset(frame))
    assert x + int(round(window._eye_offset(frame)[0])) == anchor[0]
    assert y + int(round(window._eye_offset(frame)[1])) == anchor[1]
    assert x < WORK[2] // 2, "the open surface did not follow the eye left"


# --- the client tells the surface where to keep the spot ----------------------


def test_the_client_tells_the_surface_where_its_state_folder_is() -> None:
    """`_open_icon` hands the client's own state folder down, rather than a new one."""
    from drishti.client.icon import Icon

    class Surface:
        def __init__(self) -> None:
            self.folders: list[Any] = []

        def route(self, **kwargs: Any) -> None:
            pass

        def _set(self, *args: Any) -> None:
            pass

        def remember_place(self, folder: Any) -> None:
            self.folders.append(folder)

    surface = Surface()
    icon = Icon(build=lambda **kwargs: surface)
    icon.show(model_ready=True)
    icon.remember_place("/tmp/drishti-state")

    assert surface.folders == ["/tmp/drishti-state"], "the folder never reached the surface"


def test_build_wires_the_state_folder_to_the_pill(monkeypatch: Any) -> None:
    """The surface the client holds is `Indicator`, so the wire has to be made in build().

    This is the wire that was missing: the icon asked for the folder, the indicator had no
    way to pass it on, and the eye opened at the default every time while every test here
    passed.
    """
    from drishti import indicator as indicator_module

    recorded: list[Any] = []
    monkeypatch.setattr(indicator_module.PillIndicator, "open", lambda self: True)
    monkeypatch.setattr(indicator_module.PillIndicator, "remember_place", lambda self, folder: recorded.append(folder))

    surface = indicator_module.build()
    surface.remember_place("/tmp/drishti-state")

    assert recorded == ["/tmp/drishti-state"], "the indicator did not pass the folder to the pill"
