"""The vault list, and the blackout that uses it.

Two things are being held here: that the list exists at all and matches real executable
names the way a path is actually written, and that the blackout blacks out exactly the
rectangle it is given and nothing else. Neither is a claim that the screen is safe - a
vault app that is not on the list, or a window the platform cannot see, still goes
through, and the capture path is where that has to be said out loud.
"""

from __future__ import annotations

from PIL import Image

from drishti.capture import vault


def test_the_list_is_not_empty_and_every_entry_names_something() -> None:
    assert vault.VAULTS, "the vault list is empty, which is what it was before this change"
    for entry in vault.VAULTS:
        assert entry.bundle_ids or entry.executables, f"{entry.name} names nothing to match"
    assert vault.bundle_ids(), "no macOS bundle ids"
    assert vault.executable_names(), "no Windows executables"


def test_an_executable_name_matches_whatever_its_case() -> None:
    assert vault.is_vault_app("1Password.exe")
    assert vault.is_vault_app("1PASSWORD.EXE")
    assert vault.is_vault_app("bitwarden.exe")


def test_a_full_path_matches_on_its_last_component() -> None:
    assert vault.is_vault_app("C:\\Program Files\\1Password\\1Password.exe")
    # The macOS half is matched by bundle identifier, not by binary name: the executable
    # list is the Windows half of the same line.
    assert "com.bitwarden.desktop" in vault.bundle_ids()
    assert not vault.is_vault_app("/Applications/Bitwarden.app/Contents/MacOS/Bitwarden")


def test_a_folder_named_after_a_vault_app_is_not_a_vault_window() -> None:
    # The parent's rule: match the executable, never a substring of a path.
    assert not vault.is_vault_app("C:\\Users\\me\\Bitwarden\\notes.txt")
    assert not vault.is_vault_app("C:\\vaults\\keepass\\backup.zip")
    assert not vault.is_vault_app("bitwarden-notes.txt")
    assert not vault.is_vault_app("not1Password.exe")
    assert not vault.is_vault_app("")


def test_a_blackout_changes_the_rectangle_and_nothing_else() -> None:
    frame = Image.new("RGB", (100, 100), (255, 255, 255))
    out = vault.black_out(frame, [(10, 10, 50, 50)])
    assert out.size == frame.size
    assert out.getpixel((30, 30)) == (0, 0, 0), "inside the window"
    assert out.getpixel((5, 5)) == (255, 255, 255), "outside the window"
    assert out.getpixel((60, 60)) == (255, 255, 255), "outside the window"
    # The input is not modified: a caller that keeps the original still has it.
    assert frame.getpixel((30, 30)) == (255, 255, 255)
    # Exactly the rectangle: 40 columns by 40 rows.
    black = sum(1 for x in range(100) for y in range(100) if out.getpixel((x, y)) == (0, 0, 0))
    assert black == 40 * 40


def test_a_rectangle_partly_off_the_frame_blacks_the_part_that_is_on_it() -> None:
    frame = Image.new("RGB", (20, 20), (255, 255, 255))
    out = vault.black_out(frame, [(-10, -10, 5, 5)])
    assert out.getpixel((0, 0)) == (0, 0, 0)
    assert out.getpixel((6, 6)) == (255, 255, 255)


def test_a_rectangle_entirely_off_the_frame_changes_nothing() -> None:
    frame = Image.new("RGB", (20, 20), (255, 255, 255))
    out = vault.black_out(frame, [(30, 30, 40, 40)])
    assert out.tobytes() == frame.tobytes()


def test_no_rectangles_is_the_same_frame() -> None:
    frame = Image.new("RGB", (20, 20), (255, 255, 255))
    assert vault.black_out(frame, []).tobytes() == frame.tobytes()


def test_a_reversed_rectangle_is_still_a_rectangle() -> None:
    frame = Image.new("RGB", (20, 20), (255, 255, 255))
    out = vault.black_out(frame, [(10, 10, 4, 4)])
    assert out.getpixel((7, 7)) == (0, 0, 0)


def test_an_explicit_exclusion_joins_the_vault_list() -> None:
    # Asking to exclude one more application must not stop password managers being
    # excluded, which is what "joins" means here.
    combined = vault.default_excludes(["com.example.thing"])
    assert "com.example.thing" in combined
    assert set(vault.bundle_ids()) <= set(combined)
    assert vault.default_excludes(None) == sorted(set(vault.bundle_ids()))


def test_a_vault_window_is_a_rectangle_and_an_unreadable_window_is_a_problem() -> None:
    seen = [
        vault.SeenWindow((10, 20, 100, 200), "C:\\Program Files\\1Password\\1Password.exe"),
        vault.SeenWindow((300, 20, 100, 200), "notepad.exe"),
        vault.SeenWindow((0, 0, 50, 50), ""),
    ]
    rects, problems = vault.vault_rects(seen)
    assert rects == [(10, 20, 100, 200)]
    assert len(problems) == 1 and "no readable executable" in problems[0]


def test_screen_rectangles_become_picture_rectangles_at_the_frame_scale() -> None:
    # A 3840-wide display captured into a 1280-wide frame: everything is a third.
    got = vault.picture_rects([(300, 60, 300, 120)], (0.0, 0.0), 1280, 3840)
    assert got == [(100, 20, 200, 60)]


def test_a_display_that_starts_left_of_the_origin_maps_its_windows_correctly() -> None:
    got = vault.picture_rects([(-1920 + 100, 50, 200, 100)], (-1920.0, 0.0), 1920, 1920)
    assert got == [(100, 50, 300, 150)]


def test_a_window_on_another_display_lands_outside_the_frame_and_is_ignored() -> None:
    rects = vault.picture_rects([(5000, 50, 200, 100)], (0.0, 0.0), 1280, 3840)
    frame = Image.new("RGB", (1280, 720), (255, 255, 255))
    out = vault.black_out(frame, rects)
    assert out.tobytes() == frame.tobytes()


def test_a_zero_width_display_maps_to_nothing_rather_than_dividing_by_zero() -> None:
    assert vault.picture_rects([(0, 0, 10, 10)], (0.0, 0.0), 1280, 0) == []


# --- the capture path uses it -------------------------------------------------


class _Backend:
    name = "still"

    def grab(self, display: object, max_edge: int) -> Image.Image:  # pragma: no cover - not called
        return Image.new("RGB", (64, 48), (30, 60, 90))


class _Clock:
    def now(self) -> float:
        return 1.0


def _capturer() -> object:
    from drishti.capture.capturer import Capturer
    from drishti.engine.types import DisplayGeometry

    display = DisplayGeometry(display_id=1, x=0.0, y=0.0, width_pt=64.0, height_pt=48.0, scale=1.0, is_main=True)
    return Capturer(_Backend(), display, _Clock(), fps=50.0)


def test_the_capture_path_blacks_out_a_vault_window(monkeypatch) -> None:
    from drishti.capture import vault_windows

    monkeypatch.setattr(
        vault_windows, "seen_windows", lambda: ([vault.SeenWindow((8, 8, 16, 16), "1Password.exe")], [])
    )
    capturer = _capturer()
    out = capturer._black_out_vaults(Image.new("RGB", (64, 48), (30, 60, 90)))
    assert out.getpixel((12, 12)) == (0, 0, 0)
    assert out.getpixel((1, 1)) == (30, 60, 90)
    assert capturer.vault_note == []


def test_a_window_whose_process_could_not_be_read_is_said_out_loud(monkeypatch) -> None:
    from drishti.capture import vault_windows

    monkeypatch.setattr(vault_windows, "seen_windows", lambda: ([vault.SeenWindow((8, 8, 16, 16), "")], []))
    capturer = _capturer()
    out = capturer._black_out_vaults(Image.new("RGB", (64, 48), (30, 60, 90)))
    assert out.tobytes() == Image.new("RGB", (64, 48), (30, 60, 90)).tobytes(), "nothing to black out"
    assert any("no readable executable" in note for note in capturer.vault_note)


def test_an_enumeration_that_fails_is_a_note_and_not_silence(monkeypatch) -> None:
    from drishti.capture import vault_windows

    def boom() -> object:
        raise RuntimeError("the enumeration itself failed")

    monkeypatch.setattr(vault_windows, "seen_windows", boom)
    capturer = _capturer()
    capturer._black_out_vaults(Image.new("RGB", (64, 48), (30, 60, 90)))
    assert capturer.vault_note and "could not look for password manager windows" in capturer.vault_note[0]


# -- the one function every grab that leaves the machine must come through ---------


class _Display:
    """What the blackout needs from a display: where it starts and how wide it is."""

    x = 0
    y = 0
    width_pt = 1000.0


def test_a_vault_window_is_blacked_out_in_a_frame_that_leaves_the_machine(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """`vault.black_out_frame` is the rule, and every grab path calls it."""
    from drishti.capture import vault_windows

    monkeypatch.setattr(
        vault_windows, "seen_windows", lambda: ([vault.SeenWindow((100, 100, 200, 100), "Bitwarden.exe")], [])
    )
    image = Image.new("RGB", (1000, 800), (255, 255, 255))
    out, note = vault.black_out_frame(image, _Display())
    assert note == []
    assert out.getpixel((150, 150)) == (0, 0, 0), "the vault window is still readable"
    assert out.getpixel((900, 700)) == (255, 255, 255), "the rest of the frame was blacked out too"


def test_a_window_whose_process_cannot_be_read_is_said_out_loud(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from drishti.capture import vault_windows

    monkeypatch.setattr(vault_windows, "seen_windows", lambda: ([], ["window 42: AccessDenied"]))
    image = Image.new("RGB", (100, 100), (10, 20, 30))
    out, note = vault.black_out_frame(image, _Display())
    assert out is image
    assert note == ["window 42: AccessDenied"], note


def test_the_client_grabber_blacks_out_before_it_encodes(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """The Python client's screen sender is a grab that leaves the machine."""
    from drishti.client import app as client_app
    from drishti.capture import backends, vault, vault_windows

    monkeypatch.setattr(
        vault_windows, "seen_windows", lambda: ([vault.SeenWindow((0, 0, 400, 400), "KeePassXC.exe")], [])
    )

    class _Backend:
        name = "fake"

        def grab(self, display: object, max_edge: int) -> Image.Image:
            return Image.new("RGB", (400, 400), (255, 255, 255))

    monkeypatch.setattr(backends, "make_backend", lambda *a, **k: _Backend())
    monkeypatch.setattr("drishti.capture.displays.pick_display", lambda n: _Display())

    # The packaged Windows client captures in Rust, so this Python grabber is the
    # one an off-Windows install uses. What it does with the pixels is the same
    # on every platform, so the assertion runs wherever the test does.
    monkeypatch.setattr(client_app.sys, "platform", "linux")
    client = client_app.Client.__new__(client_app.Client)
    client.capture_display = 0
    client._capture = None
    grab = client._screen_grabber()
    assert grab is not None
    jpeg, width, height = grab()
    assert (width, height) == (400, 400)
    picture = Image.open(__import__("io").BytesIO(jpeg))
    assert picture.getpixel((50, 50))[0] < 20, "the vault window reached the encoder"


def test_the_answer_to_what_is_on_my_screen_blacks_out_the_vault(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """`screenanswer.current_frame` is the other grab that goes straight to a model."""
    from drishti.capture import backends, vault, vault_windows
    from drishti import screenanswer

    monkeypatch.setattr(
        vault_windows, "seen_windows", lambda: ([vault.SeenWindow((0, 0, 400, 400), "1Password.exe")], [])
    )

    class _Backend:
        name = "fake"

        def grab(self, display: object, max_edge: int) -> Image.Image:
            return Image.new("RGB", (400, 400), (255, 255, 255))

    monkeypatch.setattr(backends, "make_backend", lambda *a, **k: _Backend())
    monkeypatch.setattr("drishti.capture.displays.pick_display", lambda n: _Display())

    frame = screenanswer.current_frame()
    assert frame is not None
    picture = Image.open(__import__("io").BytesIO(frame.jpeg))
    assert picture.getpixel((50, 50))[0] < 20, "the vault window reached the model"


def test_the_vision_screen_source_blacks_out_the_vault(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """`vision.ScreenSource` is documented as the frame the model is handed."""
    from drishti.capture import vault, vault_windows
    from drishti.vision import ScreenSource

    monkeypatch.setattr(
        vault_windows, "seen_windows", lambda: ([vault.SeenWindow((0, 0, 400, 400), "LastPass.exe")], [])
    )

    class _Backend:
        def grab(self, display: object, max_edge: int) -> Image.Image:
            return Image.new("RGB", (400, 400), (255, 255, 255))

    source = ScreenSource(backend=_Backend(), display=_Display())
    image = source.grab()
    assert image.getpixel((50, 50))[0] < 20, "the vault window reached the model"
