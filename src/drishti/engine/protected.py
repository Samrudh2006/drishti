"""Non-overridable target restrictions. Observations can only add a refusal."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import Any

from .commands import Command, element_names

_TOUCH = frozenset({"click", "double", "drag", "type", "press", "hold", "scroll", "el_press", "el_type", "el_focus"})
_TERMINALS = frozenset({
    "cmd", "command prompt", "conhost", "consolewindowclass", "powershell", "pwsh", "windows terminal", "windowsterminal",
    "wt", "terminal", "com.apple.terminal", "iterm2", "com.googlecode.iterm2", "gnome-terminal", "gnome-terminal-server",
    "konsole", "xterm", "alacritty", "kitty", "wezterm", "hyper", "bash", "zsh", "fish", "sh",
})
_ELEVATION = frozenset({"consent", "credentialuibroker", "logonui", "user account control", "windows security"})
_INSTALL = re.compile(r"(?:^|[-_. ])(?:setup|installer|uninstaller|uninstall)(?:$|[-_. ])|^unins[0-9]*$|^msiexec$|^drishtisetup$")
_CREDENTIAL = re.compile(
    r"pass\s*(?:word|code)|credential|(?:api|secret|private)[ _-]?key|recovery[ _-]?(?:phrase|code)|"
    r"(?<!\w)(?:pin|otp|cvv|cvc)(?!\w)|two[ _-]?factor|(?:security|verification)[ _-]?code|పాస్వర్డ్|पासवर्ड"
)
_TEXT_FIELDS = frozenset({"axtextfield", "axtextarea", "axsearchfield", "axcombobox", "edit", "field", "textfield",
                         "text field", "entry", "textbox", "text box", "combobox", "input"})


def _fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if unicodedata.category(c) != "Cf")


def app_refusal(app: str) -> str:
    leaf = _fold(app.strip().strip('"\'').replace("\\", "/").rsplit("/", 1)[-1])
    name = leaf.removesuffix(".exe").removesuffix(".app")
    if name in _TERMINALS:
        return "Drishti does not act in terminal or shell windows"
    if name in _ELEVATION:
        return "Drishti does not act in admin or elevation prompts"
    if leaf.endswith((".msi", ".msix", ".appinstaller", ".pkg")) or _INSTALL.search(name):
        return "Drishti does not act in installers or uninstallers"
    return ""


def credential_control(row: dict[str, Any]) -> bool:
    role = _fold(str(row.get("role") or ""))
    subrole = _fold(str(row.get("subrole") or ""))
    if row.get("is_password") is True or any(needle in f"{role} {subrole}" for needle in ("password", "securetext")):
        return True
    return role in _TEXT_FIELDS and any(_CREDENTIAL.search(_fold(name)) for name in element_names(row))


def private_file(path: Path, extra_roots: tuple[Path, ...] = ()) -> bool:
    """Check both the path named and its resolved destination (including symlinks)."""
    from drishti.config import config_dir

    try:
        given = path.expanduser()
        resolved = given.resolve()
        roots = (config_dir(), Path.home() / ".drishti", *extra_roots)
        return any(
            ".drishti" in {piece.casefold() for piece in candidate.parts}
            or candidate.name.casefold() in {"drishti.toml", "vendored.toml", "update_keys.json"}
            or any(candidate.is_relative_to(root.expanduser().resolve()) for root in roots)
            for candidate in (given.absolute(), resolved)
        )
    except (OSError, RuntimeError, ValueError):
        return True  # private state cannot be ruled out for an unreadable path


def command_refusal(cmd: Command, app: str, controls: list[dict[str, Any]]) -> str:
    if cmd.verb == "open":
        target = str(cmd.args.get("target") or cmd.args.get("text") or "")
        if "://" in target:
            return ""  # a URL is not an OS process or a local path
        # App names are checked before launch; the native client also checks the
        # actual target process before posting input.
        if reason := app_refusal(target):
            return reason
        if target and private_file(Path(target.replace("\\", "/"))):
            return "Drishti does not open its own configuration or key files"
    if cmd.verb in _TOUCH:
        if reason := app_refusal(app):
            return reason
        if any(credential_control(row) for row in controls):
            return "Drishti does not act on password or credential fields"
    # Let go is deliberately not blocked: the executor must be able to release
    # an already-held key or button even if a protected surface takes focus.
    return ""
