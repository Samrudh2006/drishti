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
