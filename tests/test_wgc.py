"""The WGC rung: what it does with a session, and what it does without one.

The WinRT binding is not written (see the module docstring), so every test here
drives the rung through a fake session. What that proves is the whole of the
rung's own behaviour: the pixels come out the right way up and the right way
round, padded rows are unskewed, a covered window still yields a frame because
the rung asks the window and never the screen, a minimized window and a silent
one are told apart, and a session is kept for one window and dropped when the
window changes. What it does not prove is what Windows does, which is the
binding's job and is unexecuted.
"""

from __future__ import annotations

import sys

import pytest
from PIL import Image

from drishti.capture.ladder import CaptureLadder, CaptureUnavailable
from drishti.capture.wgc import Frame, WgcRung, bgra_to_image, fit_to_item, winrt_session


class Display:
    x = 0.0
    y = 0.0
    width_pt = 1920.0
    height_pt = 1080.0


def frame(width: int, height: int, pixel: tuple[int, int, int], *, pad: int = 0) -> Frame:
    """A BGRA frame whose every pixel is `pixel` given as (r, g, b)."""
    r, g, b = pixel
    row = bytes((b, g, r, 255)) * width + bytes(pad)
    return Frame(width=width, height=height, stride=len(row), data=row * height)


class FakeSession:
    def __init__(self, *frames: Frame | None, suspended: str = "") -> None:
        self.frames = list(frames)
        self.suspended = suspended
        self.closed = 0
        self.asked = 0

    def next_frame(self, timeout_s: float) -> Frame | None:
        self.asked += 1
        return self.frames.pop(0) if self.frames else None

    def close(self) -> None:
        self.closed += 1


class Factory:
    """Hands out one fake session per window handle and remembers the handles."""

    def __init__(self, make) -> None:
        self.make = make
        self.handles: list[int] = []

    def __call__(self, hwnd: int) -> FakeSession:
        self.handles.append(hwnd)
        return self.make(hwnd)


def test_bgra_pixels_arrive_the_right_way_round() -> None:
    """A frame is BGRA in memory and RGB in the image, with alpha dropped."""
    image = bgra_to_image(frame(3, 2, (255, 0, 0)))
    assert image.mode == "RGB"
    assert image.size == (3, 2)
    assert image.getpixel((0, 0)) == (255, 0, 0)
    blue = bgra_to_image(frame(1, 1, (0, 0, 255)))
    assert blue.getpixel((0, 0)) == (0, 0, 255)


def test_padded_rows_are_unskewed() -> None:
    """A staging texture's rows are RowPitch apart; the padding must not shift them.

    The frame is built so that the padding is a different colour from the
    picture. Reading the block as packed would put padding in the last pixels of
    every row and walk further out of step with each row down.
    """
    width, height, pad = 2, 3, 8
    picture = bytes((10, 20, 30, 255)) * width
    rows = [picture + bytes((99, 99, 99, 255)) * 2 for _ in range(height)]
    image = bgra_to_image(Frame(width=width, height=height, stride=width * 4 + pad, data=b"".join(rows)))
    for y in range(height):
        for x in range(width):
            assert image.getpixel((x, y)) == (30, 20, 10), (x, y)


@pytest.mark.parametrize(
    "bad, reason",
    [
        (Frame(width=0, height=4, stride=16, data=b""), "frame is 0x4"),
        (Frame(width=4, height=1, stride=8, data=bytes(64)), "stride 8 is narrower"),
        (Frame(width=4, height=1, stride=16, data=bytes(8)), "needs 16"),
    ],
)
def test_a_frame_that_is_not_a_picture_is_refused(bad: Frame, reason: str) -> None:
    with pytest.raises(CaptureUnavailable) as caught:
        bgra_to_image(bad)
    assert reason in str(caught.value)


def test_a_frame_larger_than_the_item_is_cut_to_the_item() -> None:
    image = Image.new("RGB", (10, 8), (1, 2, 3))
    assert fit_to_item(image, (6, 4)).size == (6, 4)
    assert fit_to_item(image, (10, 8)).size == (10, 8)
    assert fit_to_item(image, (0, 0)) is image


def test_a_frame_smaller_than_the_item_is_left_alone() -> None:
    """A shrink has happened; cropping to the old item size would invent pixels."""
    image = Image.new("RGB", (4, 3), (1, 2, 3))
    assert fit_to_item(image, (10, 8)).size == (4, 3)


def test_the_rung_reports_unavailable_off_windows() -> None:
    rung = WgcRung(factory=lambda hwnd: FakeSession(frame(2, 2, (1, 1, 1))), platform="linux")
    assert rung.available() is False


def test_available_needs_a_frame_converted_not_just_interfaces_opened() -> None:
    """The rule the Windows job enforces, asserted here.

    A session that opens and then hands back nothing is unproven, not available:
    claiming otherwise would make the ladder skip four working rungs for one that
    has never produced a pixel.
    """
    empty = WgcRung(hwnd_source=lambda: 9, factory=lambda hwnd: FakeSession(None), item_size=lambda hwnd: (2, 2), platform="win32")
    assert empty.available() is False, "opening the binding is not evidence of a frame"

    served = FakeSession(frame(2, 2, (3, 4, 5)))
    real = WgcRung(hwnd_source=lambda: 9, factory=lambda hwnd: served, item_size=lambda hwnd: (2, 2), platform="win32")
    assert real.available() is True, "a converted frame is the evidence"
    assert served.asked == 1, "the proof is one real grab, and it is paid for once"


def test_a_rung_that_claims_available_and_then_delivers_nothing_is_a_failure() -> None:
    """The gate that moves when the binding goes green: availability is not a promise."""
    served = FakeSession(frame(2, 2, (3, 4, 5)))
    rung = WgcRung(hwnd_source=lambda: 9, factory=lambda hwnd: served, item_size=lambda hwnd: (2, 2), platform="win32")
    assert rung.available() is True
    assert rung.available() is True, "the answer is latched, not re-proved on every call"
    with pytest.raises(CaptureUnavailable) as caught:
        rung.grab(Display(), 1920)
    assert "no frame in" in str(caught.value)


def test_a_covered_window_still_yields_a_frame() -> None:
    """The rung asks the window's own session, so z-order cannot starve it.

    The window is 111 and the session is the only thing asked for pixels: the
    rung never consults the foreground window or the screen, which is why a
    window another window covers still yields its own picture.
    """
    covered = FakeSession(frame(4, 3, (7, 8, 9)), frame(4, 3, (7, 8, 9)))
    factory = Factory(lambda hwnd: covered)
    rung = WgcRung(hwnd_source=lambda: 111, factory=factory, item_size=lambda hwnd: (4, 3), platform="win32")
    image = rung.grab(Display(), 1920)
    assert image.size == (4, 3)
    assert image.getpixel((0, 0)) == (7, 8, 9)
    assert factory.handles == [111], "the rung must ask for the window, not for the screen"
    assert rung.grab(Display(), 1920).size == (4, 3)
    assert covered.asked == 2


def test_a_minimized_window_is_named_rather_than_guessed() -> None:
    rung = WgcRung(
        hwnd_source=lambda: 7,
        factory=lambda hwnd: FakeSession(suspended="minimized"),
        item_size=lambda hwnd: (4, 3),
        platform="win32",
    )
    with pytest.raises(CaptureUnavailable) as caught:
        rung.grab(Display(), 1920)
    assert "minimized" in str(caught.value)


def test_a_silent_window_is_a_timeout_not_a_black_frame() -> None:
    rung = WgcRung(
        hwnd_source=lambda: 7,
        factory=lambda hwnd: FakeSession(None),
        item_size=lambda hwnd: (4, 3),
        timeout_s=0.25,
        platform="win32",
    )
    with pytest.raises(CaptureUnavailable) as caught:
        rung.grab(Display(), 1920)
    assert "no frame in 0.25s" in str(caught.value)


def test_one_session_per_window_and_a_new_one_when_the_window_changes() -> None:
    window = {"hwnd": 100}
    sessions: list[FakeSession] = []

    def make(hwnd: int) -> FakeSession:
        session = FakeSession(frame(2, 2, (1, 1, 1)), frame(2, 2, (1, 1, 1)), frame(2, 2, (1, 1, 1)))
        sessions.append(session)
        return session

    factory = Factory(make)
    rung = WgcRung(hwnd_source=lambda: window["hwnd"], factory=factory, item_size=lambda hwnd: (2, 2), platform="win32")
    rung.grab(Display(), 100)
    rung.grab(Display(), 100)
    assert factory.handles == [100], "the second grab reused the open session"
    window["hwnd"] = 200
    rung.grab(Display(), 100)
    assert factory.handles == [100, 200]
    assert sessions[0].closed == 1, "the old window's session was left open"


def test_a_binding_that_cannot_open_is_a_rung_that_cannot_run() -> None:
    def boom(hwnd: int) -> FakeSession:
        raise OSError("activation factory refused")

    rung = WgcRung(hwnd_source=lambda: 5, factory=boom, platform="win32")
    with pytest.raises(CaptureUnavailable) as caught:
        rung.grab(Display(), 1920)
    assert "activation factory refused" in str(caught.value)


def test_the_ladder_falls_through_a_dead_rung_to_the_one_that_works() -> None:
    """The rung can never be the reason capture stops: a fallback still serves."""
    wgc = WgcRung(
        hwnd_source=lambda: 3,
        factory=lambda hwnd: FakeSession(suspended="minimized"),
        platform="win32",
    )

    class Working:
        name = "working"

        def available(self) -> bool:
            return True

        def grab(self, display: Display, max_edge: int) -> Image.Image:
            return Image.new("RGB", (8, 6), (40, 50, 60))

    ladder = CaptureLadder([wgc, Working()])
    image = ladder.grab(Display(), 1920)
    assert image.size == (8, 6)
    assert ladder.current == "working"
    described = ladder.describe()
    rungs = {r["name"]: r for r in described["rungs"]}  # type: ignore[index,union-attr]
    assert rungs["wgc"]["available"] is False, "a rung that cannot open says so in the probe"
    assert described["current"] == "working"


def test_the_ladder_uses_the_wgc_frame_when_the_rung_can_serve() -> None:
    wgc = WgcRung(
        hwnd_source=lambda: 3,
        factory=lambda hwnd: FakeSession(frame(5, 4, (200, 100, 50)), frame(5, 4, (200, 100, 50))),
        item_size=lambda hwnd: (5, 4),
        platform="win32",
    )

    class Never:
        name = "never"

        def available(self) -> bool:
            return True

        def grab(self, display: Display, max_edge: int) -> Image.Image:
            raise AssertionError("the ladder went past a rung that served")

    ladder = CaptureLadder([wgc, Never()])
    image = ladder.grab(Display(), 1920)
    assert image.size == (5, 4)
    assert ladder.current == "wgc"


def test_the_rung_is_in_the_windows_ladder_and_is_tried_first() -> None:
    """Wired, and first: it is the only rung that reads a covered window."""
    from drishti.capture.win_capture import default_ladder

    names = default_ladder().names()
    assert names[0] == "wgc", names
    assert "printwindow" in names and names[-1] == "mss", names


def test_the_probe_says_why_a_rung_is_not_available() -> None:
    """The first run of this binding happens on a machine we are not at."""
    def boom(hwnd: int) -> FakeSession:
        raise OSError("RoGetActivationFactory failed: 0x80040154")

    wgc = WgcRung(hwnd_source=lambda: 4, factory=boom, platform="win32")
    ladder = CaptureLadder([wgc])
    described = ladder.describe()
    rung = described["rungs"][0]  # type: ignore[index]
    assert rung["available"] is False
    assert "RoGetActivationFactory failed" in rung["note"], rung


def test_the_binding_refuses_to_open_off_windows() -> None:
    if sys.platform == "win32":
        pytest.skip("this asserts the non-Windows answer")
    with pytest.raises(CaptureUnavailable) as caught:
        winrt_session(1)
    assert "Windows-only" in str(caught.value)


def test_the_vtable_indices_are_the_ones_the_idl_declares() -> None:
    """A blind binding's worst failure is a shifted index; pin the numbers.

    Each is the method's position in its interface with IUnknown at 0-2 and
    IInspectable's three methods after it, so an interface's own first method is
    6. If a later edit moves one of these, this fails instead of the user's
    machine.
    """
    from drishti.capture import wgc

    assert (wgc._IUNKNOWN_QI, wgc._IUNKNOWN_RELEASE, wgc._FIRST_METHOD) == (0, 2, 6)
    assert wgc._ITEM_INTEROP_CREATE_FOR_WINDOW == 3
    assert wgc._ITEM_GET_SIZE == 7
    assert wgc._POOL_STATICS_CREATE_FREE_THREADED == 7
    assert wgc._POOL_TRY_GET_NEXT_FRAME == 7
    assert wgc._POOL_CREATE_CAPTURE_SESSION == 10
    assert wgc._SESSION_START_CAPTURE == 6
    assert wgc._FRAME_GET_SURFACE == 8
    assert wgc._ACCESS_GET_INTERFACE == 3
    assert wgc._TEXTURE_GET_DESC == 10
    assert wgc._DEVICE_CREATE_TEXTURE_2D == 5
    assert (wgc._CONTEXT_MAP, wgc._CONTEXT_UNMAP, wgc._CONTEXT_COPY_RESOURCE) == (14, 15, 47)


def test_a_guid_is_parsed_the_way_com_reads_it() -> None:
    from drishti.capture.wgc import guid

    parsed = guid("79C3F95B-31F7-4EC2-A464-632EF5D30760")
    assert (parsed.Data1, parsed.Data2, parsed.Data3) == (0x79C3F95B, 0x31F7, 0x4EC2)
    assert bytes(parsed.Data4) == bytes.fromhex("A464632EF5D30760")
    with pytest.raises(CaptureUnavailable):
        guid("not-a-guid")


def test_a_failed_hresult_says_the_step_and_the_code() -> None:
    from drishti.capture.wgc import _check

    with pytest.raises(CaptureUnavailable) as caught:
        _check(-2147024809, "IDirect3D11CaptureFramePool::CreateCaptureSession")
    assert "CreateCaptureSession" in str(caught.value)
    assert "0x80070057" in str(caught.value)
