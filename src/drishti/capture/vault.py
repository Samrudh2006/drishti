"""The applications whose windows are never photographed, and the blackout itself.

A password manager on screen is the one window a screenshot tool must not carry: the
vault is open, the passwords are legible, and the frame goes to a model. This module
holds the list in one place so both platforms read the same names - macOS matches a
bundle identifier, Windows matches an executable name - and the pure function that
blacks a rectangle out of a frame, so the mechanism can be tested anywhere.

What this does NOT claim: that every vault application is on the list, or that a window
it names was seen. A vault app that is missing from `VAULTS`, or a window the platform
cannot enumerate, goes through. The capture path that uses this is responsible for
saying so when it cannot answer, rather than treating silence as safety.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from PIL import Image, ImageDraw


@dataclass(frozen=True)
class Vault:
    """One password manager: its name, its macOS bundle ids, its Windows executables."""

    name: str
    bundle_ids: tuple[str, ...] = ()
    executables: tuple[str, ...] = ()


# One line per application, both platforms in the same line, so adding a vault app is one
# edit rather than two that can drift apart.
VAULTS: tuple[Vault, ...] = (
    Vault("1Password", ("com.1password.1password", "com.agilebits.onepassword7"), ("1Password.exe",)),
    Vault("Bitwarden", ("com.bitwarden.desktop",), ("Bitwarden.exe",)),
    Vault("KeePassXC", ("org.keepassxc.keepassxc",), ("KeePassXC.exe",)),
    Vault("KeePass", (), ("KeePass.exe",)),
    Vault("LastPass", ("com.lastpass.lastpass",), ("LastPass.exe",)),
    Vault("Dashlane", ("com.dashlane.dashlane",), ("Dashlane.exe",)),
    Vault("Keeper", ("com.keepersecurity.keeper",), ("Keeper.exe",)),
    Vault("NordPass", ("com.nordpass.NordPass",), ("NordPass.exe",)),
    Vault("Proton Pass", ("me.proton.pass",), ("Proton Pass.exe",)),
    Vault("Enpass", ("in.sinew.Enpass-Desktop",), ("Enpass.exe",)),
    # The Windows credential UI, which shows the same class of thing.
    Vault("Windows Credential Manager", (), ("CredentialUIBroker.exe",)),
)


def bundle_ids() -> list[str]:
    """Every macOS bundle identifier on the list, for a capture filter that takes them."""
    return [bundle for vault in VAULTS for bundle in vault.bundle_ids]


def black_out_frame(img: Any, display: Any) -> tuple[Any, list[str]]:
    """The frame with any vault window blacked out, and what could not be answered.

    One function for every path that turns a screen into pixels somebody else sees,
    because the rule is about the picture, not about who took it. `Capturer` uses it,
    and so does any plain grab that hands a frame to a model: the client's screen
    sender and the answer to "what is on my screen". A path that grabs and does not
    come through here is a path a password manager's window can leave by.

    Off Windows there are no window rectangles to read (`vault_windows.seen_windows`
    returns nothing), so this is a no-op there and the macOS exclusion list does the
    work instead. The second half of the return is the note: a window whose process
    could not be read is said out loud rather than skipped quietly.
    """
    from drishti.capture import vault_windows

    try:
        seen, problems = vault_windows.seen_windows()
        rects, unreadable = vault_rects(seen)
    except Exception as exc:  # noqa: BLE001 - the note is the point
        return img, [f"could not look for password manager windows: {exc}"]
    note = [*problems, *unreadable]
    if not rects:
        return img, note
    picture = picture_rects(rects, (display.x, display.y), img.width, display.width_pt)
    return black_out(img, picture), note


def default_excludes(explicit: list[str] | None) -> list[str]:
    """What a capture filter should exclude: the vault apps, plus anything asked for.

    A caller's own list joins this one rather than replacing it. Somebody who asks to
    exclude one more application is not asking to stop excluding password managers.
    """
    return sorted(set(bundle_ids()) | set(explicit or []))


def executable_names() -> frozenset[str]:
    """Every Windows executable name on the list, lower-cased for comparison."""
    return frozenset(name.lower() for vault in VAULTS for name in vault.executables)


_SPLIT = re.compile(r"[\\/]")


def is_vault_app(executable: str) -> bool:
    """Is this executable one of the vault applications?

    The comparison is on the last component of a path, case-insensitively, and never on
    a substring: a folder named after a vault app is not a vault window, and a file
    called `bitwarden-notes.txt` is not Bitwarden.
    """
    leaf = _SPLIT.split(executable.strip())[-1]
    return leaf.lower() in executable_names()


@dataclass(frozen=True)
class SeenWindow:
    """A window as the platform reported it: where it is, and which executable owns it."""

    rect: tuple[int, int, int, int]  # (x, y, width, height) in screen pixels
    executable: str = ""


def vault_rects(windows: list[SeenWindow]) -> tuple[list[tuple[int, int, int, int]], list[str]]:
    """The rectangles of the windows that are vault applications, and what went wrong.

    Returns the rects to black out and one line per window whose executable could not be
    read. The second list is the point of the function: a window we cannot name is a
    window we cannot rule out, and the caller says so rather than treating it as safe.
    """
    rects: list[tuple[int, int, int, int]] = []
    problems: list[str] = []
    for window in windows:
        if not window.executable:
            x, y, width, height = window.rect
            problems.append(f"a window at {x},{y} {width}x{height} has no readable executable")
            continue
        if is_vault_app(window.executable):
            rects.append(window.rect)
    return rects, problems


def picture_rects(
    rects: list[tuple[int, int, int, int]], origin: tuple[float, float], picture_width: int, screen_width: float
) -> list[tuple[int, int, int, int]]:
    """Screen rectangles in the pixels of a downscaled frame.

    `origin` is where the captured display starts in screen coordinates, and the frame
    has been scaled to `picture_width` from `screen_width`. A window that is not on this
    display lands outside the frame, which `black_out` then ignores.
    """
    if screen_width <= 0 or picture_width <= 0:
        return []
    k = picture_width / screen_width
    ox, oy = origin
    out: list[tuple[int, int, int, int]] = []
    for x, y, width, height in rects:
        out.append(
            (
                round((x - ox) * k),
                round((y - oy) * k),
                round((x - ox + width) * k),
                round((y - oy + height) * k),
            )
        )
    return out


def black_out(image: Image.Image, rects: list[tuple[int, int, int, int]]) -> Image.Image:
    """The same frame with every rectangle filled in black.

    Rectangles are (left, top, right, bottom) and are clamped to the image, so a window
    that is partly off-screen blacks out the part that is on it. The input image is not
    modified.
    """
    if not rects:
        return image
    out = image.copy()
    draw = ImageDraw.Draw(out)
    width, height = out.size
    for left, top, right, bottom in rects:
        x0 = max(0, min(left, right, width))
        y0 = max(0, min(top, bottom, height))
        x1 = min(width, max(left, right))
        y1 = min(height, max(top, bottom))
        if x1 <= x0 or y1 <= y0:
            continue
        draw.rectangle([x0, y0, x1 - 1, y1 - 1], fill=(0, 0, 0))
    return out
