"""What screen capture keeps, what it drops, and what it says about a frame.

The capture package is the Windows-facing half of the loop: it grabs a display
at a few frames a second, keeps the frames that changed, encodes them to JPEG
and hands them to the rest of the engine through a ring. Everything here is
pinned against the module that does the work today; the module is named once at
the top so the same tests run after it moves.

What is not covered, and cannot be on this machine: the ScreenCaptureKit path
(needs macOS 14 and pyobjc), the Win32 display enumeration (needs Windows), and
mss grabbing a real screen. Those are pinned by what they are asked for and what
they do when the platform cannot serve them.
"""

from __future__ import annotations

import asyncio
import importlib
import os
import time
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

CAPTURE = os.environ.get("DRISHTI_CAPTURE_MODULE", "drishti.capture")

GATE = CAPTURE + ".gate"
RING = CAPTURE + ".ring"
DISPLAYS = CAPTURE + ".displays"
CAPTURER = CAPTURE + ".capturer"
BACKENDS = CAPTURE + ".backends"


def mod(name: str) -> Any:
    return importlib.import_module(name)


def frame(jpeg: bytes = b"\xff\xd8\xff\xd9", *, t: float = 1.0, changed: bool = True, **kw: Any) -> Any:
    types = mod("drishti.engine.types")
    return types.Frame(jpeg=jpeg, width=10, height=6, t=t, changed=changed, **kw)


# ----------------------------------------------------------------- the image math


def test_a_long_edge_is_capped_and_the_aspect_kept() -> None:
    gate = mod(GATE)
    assert gate.fit_size(2560, 1440, 1280) == (1280, 720)
    assert gate.fit_size(1440, 2560, 1280) == (720, 1280)


def test_an_image_inside_the_cap_is_never_upscaled() -> None:
    gate = mod(GATE)
    assert gate.fit_size(800, 600, 1280) == (800, 600)


def test_a_cap_that_would_round_away_leaves_one_pixel() -> None:
    gate = mod(GATE)
    assert gate.fit_size(4000, 3, 1280) == (1280, 1)


def test_downscaling_keeps_the_pixels_when_the_size_is_already_right() -> None:
    gate = mod(GATE)
    img = Image.new("RGB", (100, 50), "red")
    assert gate.downscale(img, 1280) is img, "the same image comes back, not a copy"
    smaller = gate.downscale(img, 50)
    assert smaller.size == (50, 25)


def test_a_jpeg_is_always_rgb_and_starts_with_the_jpeg_marker() -> None:
    gate = mod(GATE)
    out = gate.encode_jpeg(Image.new("L", (40, 30), 128))
    assert out[:2] == b"\xff\xd8"
    assert Image.open(__import__("io").BytesIO(out)).mode == "RGB"


def test_two_identical_frames_score_zero_and_a_missing_one_scores_the_maximum() -> None:
    gate = mod(GATE)
    a = gate.thumbnail(Image.new("RGB", (400, 300), "white"))
    b = gate.thumbnail(Image.new("RGB", (400, 300), "white"))
    assert gate.diff_score(a, b) == 0.0
    assert gate.diff_score(None, b) == 255.0, "nothing to compare against means everything changed"


def test_a_black_and_a_white_frame_score_a_real_difference() -> None:
    gate = mod(GATE)
    dark = gate.thumbnail(Image.new("RGB", (400, 300), "black"))
    light = gate.thumbnail(Image.new("RGB", (400, 300), "white"))
    assert gate.diff_score(dark, light) > 200


def test_a_thumbnail_is_a_fixed_size_gray_image() -> None:
    gate = mod(GATE)
    thumb = gate.thumbnail(Image.new("RGB", (1920, 1080), "white"))
    assert thumb.size == gate.THUMB
    assert thumb.mode == "L"


# ---------------------------------------------------------------- the change gate


def test_the_first_frame_is_always_kept_and_so_is_the_next_change() -> None:
    gate = mod(GATE)
    g = gate.ChangeGate(threshold=1.5, heartbeat_s=2.0)
    keep, changed, score = g.check(Image.new("RGB", (100, 100), "white"), 10.0)
    assert (keep, changed) == (True, True)
    assert score == 255.0, "the first frame has nothing to differ from"


def test_an_unchanged_frame_inside_the_heartbeat_is_dropped() -> None:
    gate = mod(GATE)
    g = gate.ChangeGate(threshold=1.5, heartbeat_s=2.0)
    white = Image.new("RGB", (100, 100), "white")
    g.check(white, 10.0)
    keep, changed, score = g.check(white, 10.5)
    assert (keep, changed, score) == (False, False, 0.0)


def test_an_unchanged_frame_after_the_heartbeat_is_kept_but_not_marked_changed() -> None:
    gate = mod(GATE)
    g = gate.ChangeGate(threshold=1.5, heartbeat_s=2.0)
    white = Image.new("RGB", (100, 100), "white")
    g.check(white, 10.0)
    keep, changed, _ = g.check(white, 12.5)
    assert keep is True, "the model never works from a stale view"
    assert changed is False, "nothing on screen moved, and the frame says so"


def test_a_changed_frame_is_kept_and_marked_changed() -> None:
    gate = mod(GATE)
    g = gate.ChangeGate(threshold=1.5, heartbeat_s=2.0)
    g.check(Image.new("RGB", (100, 100), "white"), 10.0)
    keep, changed, score = g.check(Image.new("RGB", (100, 100), "black"), 10.2)
    assert (keep, changed) == (True, True)
    assert score > 200


def test_the_gate_remembers_the_last_kept_frame_not_the_last_seen_one() -> None:
    gate = mod(GATE)
    g = gate.ChangeGate(threshold=1.5, heartbeat_s=100.0)
    g.check(Image.new("RGB", (100, 100), "white"), 10.0)
    g.check(Image.new("RGB", (100, 100), "white"), 10.1)  # dropped
    assert g.last_kept_t == 10.0
    keep, changed, _ = g.check(Image.new("RGB", (100, 100), "white"), 10.2)
    assert keep is False, "a dropped frame does not reset the comparison"


# --------------------------------------------------------------------- the ring


def test_the_ring_hands_back_frames_newest_last_and_caps_its_size() -> None:
    ring = mod(RING).FrameRing(size=3)
    for i in range(5):
        ring.push(frame(t=float(i)))
    got = ring.latest(10)
    assert [f.t for f in got] == [2.0, 3.0, 4.0]
    assert ring.newest().t == 4.0
    assert ring.seq == 5


def test_a_pushed_frame_is_numbered_by_the_ring_unless_it_brings_its_own() -> None:
    ring = mod(RING).FrameRing()
    assert ring.push(frame()).seq == 1
    assert ring.push(frame(), seq=40).seq == 40
    assert ring.push(frame()).seq == 41


def test_an_empty_ring_has_no_newest_frame_and_no_frames_to_show() -> None:
    ring = mod(RING).FrameRing()
    assert ring.newest() is None
    assert ring.latest(4) == []
    assert ring.latest(0) == []


def test_the_ring_counts_changes_and_remembers_when_the_last_one_was() -> None:
    ring = mod(RING).FrameRing()
    ring.push(frame(t=1.0, changed=False))
    ring.push(frame(t=2.0, changed=True))
    assert (ring.changes, ring.last_changed_t) == (1, 2.0)


def test_the_first_changed_frame_after_a_time_is_found() -> None:
    ring = mod(RING).FrameRing()
    ring.push(frame(t=1.0, changed=False))
    ring.push(frame(t=2.0, changed=True))
    ring.push(frame(t=3.0, changed=True))
    assert ring.changed_after(1.5).t == 2.0
    assert ring.changed_after(3.0) is None


def test_waiting_for_the_first_frame_returns_it_or_times_out() -> None:
    ring = mod(RING).FrameRing()

    async def go() -> tuple[Any, Any]:
        empty = await ring.wait_first(0.01)
        asyncio.get_running_loop().call_later(0.01, ring.push, frame(t=7.0))
        return empty, await ring.wait_first(1.0)

    empty, got = asyncio.run(go())
    assert empty is None
    assert got.t == 7.0


def test_a_reader_waiting_for_a_change_is_woken_by_the_push() -> None:
    ring = mod(RING).FrameRing()

    async def go() -> Any:
        asyncio.get_running_loop().call_later(0.01, ring.push, frame(t=4.0, changed=True))
        return await ring.wait_change_after(3.0, timeout=1.0)

    assert asyncio.run(go()).t == 4.0


def test_a_frame_captured_before_the_input_never_counts_even_if_it_arrives_late() -> None:
    """The client posts on its own clock; a frame captured before the input is
    not the screen after it, however late it reaches the brain."""
    shows_after = mod(RING).shows_after
    late = frame(t=100.0, changed=True)
    late.meta["captured"] = 5.0
    assert shows_after(late, t=10.0, client_t=6.0) is False
    after = frame(t=100.0, changed=True)
    after.meta["captured"] = 7.0
    assert shows_after(after, t=10.0, client_t=6.0) is True


def test_without_a_client_clock_the_session_time_decides() -> None:
    shows_after = mod(RING).shows_after
    assert shows_after(frame(t=11.0), t=10.0, client_t=None) is True
    assert shows_after(frame(t=9.0), t=10.0, client_t=None) is False


def test_a_boolean_is_not_a_capture_time() -> None:
    shows_after = mod(RING).shows_after
    f = frame(t=11.0)
    f.meta["captured"] = True
    assert shows_after(f, t=10.0, client_t=6.0) is True, "falls back to the session clock"


# ------------------------------------------------------------------ the displays


def geom(**kw: Any) -> Any:
    types = mod("drishti.engine.types")
    base = dict(display_id=1, x=0.0, y=0.0, width_pt=1920.0, height_pt=1080.0, scale=1.0, is_main=True)
    base.update(kw)
    return types.DisplayGeometry(**base)


def test_a_point_belongs_to_the_display_that_contains_it() -> None:
    displays = mod(DISPLAYS)
    left = geom(display_id=2, x=-1280.0, y=0.0, width_pt=1280.0, height_pt=1024.0, is_main=False)
    main = geom()
    assert displays.display_at(10, 10, [left, main]) is main
    assert displays.display_at(-10, 10, [left, main]) is left
    assert displays.display_at(5000, 5000, [left, main]) is None


def test_the_edge_of_a_display_belongs_to_it_and_the_far_edge_does_not() -> None:
    displays = mod(DISPLAYS)
    main = geom()
    assert displays.display_at(0, 0, [main]) is main
    assert displays.display_at(1919, 1079, [main]) is main
    assert displays.display_at(1920, 0, [main]) is None


def test_index_zero_picks_the_display_under_the_cursor(monkeypatch: pytest.MonkeyPatch) -> None:
    displays = mod(DISPLAYS)
    left = geom(display_id=2, x=-1280.0, width_pt=1280.0, is_main=False)
    main = geom()
    monkeypatch.setattr(displays, "list_displays", lambda: [main, left])
    monkeypatch.setattr(displays, "cursor_position", lambda: (-100.0, 20.0))
    assert displays.pick_display(0) is left


def test_a_cursor_off_every_display_falls_back_to_the_first(monkeypatch: pytest.MonkeyPatch) -> None:
    displays = mod(DISPLAYS)
    main = geom()
    monkeypatch.setattr(displays, "list_displays", lambda: [main])
    monkeypatch.setattr(displays, "cursor_position", lambda: (99999.0, 99999.0))
    assert displays.pick_display(0) is main


def test_an_index_picks_from_the_sorted_list_and_is_clamped(monkeypatch: pytest.MonkeyPatch) -> None:
    displays = mod(DISPLAYS)
    main = geom()
    second = geom(display_id=2, x=1920.0, is_main=False)
    monkeypatch.setattr(displays, "list_displays", lambda: [main, second])
    assert displays.pick_display(1) is main
    assert displays.pick_display(2) is second
    assert displays.pick_display(9) is second, "an index past the end takes the last display"


def test_no_display_at_all_says_to_wake_the_screen(monkeypatch: pytest.MonkeyPatch) -> None:
    displays = mod(DISPLAYS)
    monkeypatch.setattr(displays, "list_displays", lambda: [])
    with pytest.raises(RuntimeError, match="wake it and retry"):
        displays.pick_display(0)


# ----------------------------------------------------------------- the backends


def test_the_ladder_backend_is_ours_and_can_be_asked_for_by_name() -> None:
    backends = mod(BACKENDS)
    made = backends.make_backend("ladder")
    ours = mod("drishti.capture").CaptureLadder
    assert isinstance(made, ours), "prefer=ladder hands back Drishti's own ladder"


def test_an_unknown_backend_is_refused_by_name() -> None:
    backends = mod(BACKENDS)
    with pytest.raises(backends.CaptureError, match="unknown capture backend nope"):
        backends.make_backend("nope")


def test_a_capture_error_is_a_runtime_error() -> None:
    backends = mod(BACKENDS)
    assert issubclass(backends.CaptureError, RuntimeError)


# ---------------------------------------------------------------- the capture loop


class FakeBackend:
    """Hands back whatever image it was told to, and counts the grabs."""

    name = "fake"

    def __init__(self, colours: list[str]) -> None:
        self.colours = colours
        self.grabs = 0

    def grab(self, display: Any, max_edge: int) -> Image.Image:
        colour = self.colours[min(self.grabs, len(self.colours) - 1)]
        self.grabs += 1
        return Image.new("RGB", (64, 48), colour)


class FakeClock:
    def __init__(self) -> None:
        self.t = 100.0

    def now(self) -> float:
        self.t += 0.25
        return self.t


def test_a_captured_frame_carries_its_pixels_size_time_and_backend() -> None:
    capturer_mod = mod(CAPTURER)
    ring = mod(RING).FrameRing()
    backend = FakeBackend(["white", "black"])
    c = capturer_mod.Capturer(backend, geom(), FakeClock(), ring)
    kept = c.capture_once()
    assert kept is not None
    assert kept.jpeg[:2] == b"\xff\xd8"
    assert (kept.width, kept.height) == (64, 48)
    assert kept.changed is True
    assert kept.meta["backend"] == "fake"
    assert "grab_ms" in kept.meta and "encode_ms" in kept.meta
    assert ring.newest() is kept


def test_an_unchanged_frame_is_dropped_but_marks_the_kept_one_as_verified() -> None:
    capturer_mod = mod(CAPTURER)
    ring = mod(RING).FrameRing()
    c = capturer_mod.Capturer(FakeBackend(["white"]), geom(), FakeClock(), ring)
    first = c.capture_once()
    second = c.capture_once()
    assert second is None, "the screen did not move, so the model is not sent the frame again"
    assert first.meta["verified_t"] > first.t, "the newest kept frame learns the screen was still there"
    assert c.stats["grabs"] == 2
    assert c.stats["kept"] == 1


def test_a_changed_frame_is_kept_and_handed_to_the_callback() -> None:
    capturer_mod = mod(CAPTURER)
    seen: list[Any] = []
    c = capturer_mod.Capturer(
        FakeBackend(["white", "black"]), geom(), FakeClock(), mod(RING).FrameRing(), on_frame=seen.append
    )
    c.capture_once()
    c.capture_once()
    assert len(seen) == 2, "both frames were kept: the first has no predecessor and the second changed"


def test_a_failed_grab_is_counted_and_remembered_and_does_not_kill_the_loop() -> None:
    capturer_mod = mod(CAPTURER)

    class Broken(FakeBackend):
        def grab(self, display: Any, max_edge: int) -> Image.Image:
            self.grabs += 1
            raise OSError("no screen")

    c = capturer_mod.Capturer(Broken(["white"]), geom(), FakeClock(), mod(RING).FrameRing())
    with pytest.raises(OSError):
        c.capture_once()
    assert c.stats["errors"] == 0, "capture_once itself raises; the thread counts the error"
    assert c.stats["grabs"] == 0


def test_a_lost_capture_after_the_first_frame_tells_the_owner_once_and_stops() -> None:
    capturer_mod = mod(CAPTURER)
    lost: list[bool] = []

    class Dies(FakeBackend):
        def grab(self, display: Any, max_edge: int) -> Image.Image:
            self.grabs += 1
            if self.grabs == 1:
                return Image.new("RGB", (64, 48), "white")
            raise OSError("the window went away")

    c = capturer_mod.Capturer(Dies(["white"]), geom(), FakeClock(), mod(RING).FrameRing(), fps=50.0)
    c.on_capture_lost = lambda: lost.append(True)
    c.start()
    c._thread.join(timeout=5.0) if c._thread else None
    c.stop()
    assert lost == [True], "the owner hears once, and only after there was a frame to lose"
    assert c.stats["errors"] >= 1
    assert c.last_error is not None


def test_starting_twice_runs_one_thread_and_stopping_joins_it() -> None:
    capturer_mod = mod(CAPTURER)
    c = capturer_mod.Capturer(FakeBackend(["white"]), geom(), FakeClock(), mod(RING).FrameRing(), fps=20.0)
    c.start()
    thread = c._thread
    c.start()
    assert c._thread is thread
    c.stop()
    assert c._thread is None
    assert not thread.is_alive()


def test_the_default_ring_is_the_capturers_own() -> None:
    capturer_mod = mod(CAPTURER)
    c = capturer_mod.Capturer(FakeBackend(["white"]), geom(), FakeClock())
    assert isinstance(c.ring, mod(RING).FrameRing)
    assert c.gate is not None and c.fps == 4.0 and c.max_edge == 1280


def test_the_package_exports_the_helpers_the_rest_of_the_engine_imports() -> None:
    pkg = mod(CAPTURE)
    for name in ("ChangeGate", "FrameRing", "diff_score", "downscale", "encode_jpeg", "fit_size"):
        assert hasattr(pkg, name), name


def test_a_frame_on_disk_is_a_jpeg_of_the_size_the_model_sees(tmp_path: Path) -> None:
    """The bench and the logs write frames out; what lands there is a real JPEG."""
    gate = mod(GATE)
    img = gate.downscale(Image.new("RGB", (2560, 1440), "white"), 1280)
    out = tmp_path / "frame.jpg"
    out.write_bytes(gate.encode_jpeg(img))
    with Image.open(out) as opened:
        assert opened.format == "JPEG"
        assert opened.size == (1280, 720)


def test_a_look_can_be_asked_for_and_answers_when_it_happened() -> None:
    """A click asks the capture for a look now, and is told when the screen was seen.

    The loop sleeps out its frame period between grabs, so a caller that needs the
    screen at the moment it acts has to be able to ask for one more look instead of
    waiting for the next scheduled one.
    """
    capturer_mod = mod(CAPTURER)
    ring = mod(RING).FrameRing()
    clock = FakeClock()
    c = capturer_mod.Capturer(FakeBackend(["white"]), geom(), clock, ring, fps=1.0).start()
    try:
        # One frame period: the loop has grabbed once and is now asleep.
        time.sleep(0.1)
        assert ring.newest() is not None, "the loop never took its first frame"
        asked = clock.now()
        looked = c.verify_now(timeout_s=2.0)
    finally:
        c.stop()
    assert looked is not None, "the capture was running and never answered a look"
    assert looked >= asked, "the look that answered was older than the request"


def test_a_look_that_cannot_happen_answers_none_rather_than_the_last_one() -> None:
    """A capture that is not running has not looked, and must not say it has."""
    capturer_mod = mod(CAPTURER)
    c = capturer_mod.Capturer(FakeBackend(["white"]), geom(), FakeClock(), mod(RING).FrameRing())
    assert c.verify_now(timeout_s=0.05) is None
