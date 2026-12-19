"""Non-overridable target restrictions. Observations can only add a refusal."""

from __future__ import annotations

import os
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from .commands import Command, NAME_KEYS
from .committing import security_dialog
from .gate_rules import KNOWN_SCRIPTS
from .words import as_words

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
    r"(?<!\w)(?:pin|otp|cvv|cvc)(?!\w)|two[ _-]?factor|(?:security|verification)[ _-]?code|"
    r"(?:card|debit|credit)[ _-]?(?:number|no\.?|num|details|holder|expiry|exp|cvv|cvc|code|pin)|"
    r"(?<!\w)ssn(?!\w)|social[ _-]?security|పాస్‌వర్డ్|పాస్వర్డ్|पासवर्ड|"
    # The credential words in the two languages the product is spoken in, so a
    # field named in Telugu or Hindi is refused like the English one.
    r"पिन|ओटीपी|सीवीवी|पासकोड|पिनकोड|పిన్|ఓటీపీ|సీవీవీ|పాస్‌కోడ్|పాస్కోడ్|పిన్‌కోడ్|పిన్కోడ్|"
    r"कार्ड[ _-]?(?:नंबर|नम्बर|संख्या)|కార్డ్[ _-]?(?:నంబర్|సంఖ్య)"
    # The password words of the other languages this gate already reads, so a field
    # named in one of them is refused like the English one instead of being typed
    # into. Every one is already in the tree, which is why it is here rather than
    # written from memory: the Latin and Cyrillic ones in `gate_rules` (passwort,
    # kennwort, wachtwoord, hasło, heslo, jelszó, salasana, lösenord, contraseña,
    # clave, senha, mot de passe, parola, пароль, пин), and the rest in the risk list's
    # own credential words (`decide/local.py`, RISKY_I18N_PLAIN: 密码/密碼, パスワード,
    # 暗証, 비밀번호, 암호, كلمة المرور, كلمة السر).
    r"|(?<!\w)(?:passwort|kennwort|wachtwoord|hasło|hasl|heslo|jelsz[oó]|salasana|l[oö]senord|"
    r"contrase[nñ]a|contrasena|clave|senha|mot de passe|mdp|parola)(?!\w)"
    r"|(?<!\w)парол(?:ь|я|ю|ем|и)?(?!\w)|(?<!\w)пин(?!\w)"
    r"|كلمة المرور|كلمة السر|密码|密碼|パスワード|暗証|비밀번호|암호"
    # Urdu. The Arabic words above are Arabic, not Urdu: an Urdu app labels a password
    # box پاس ورڈ, and an Urdu field was ordinary until these were here. From three
    # Urdu dictionaries' entry for "password" (Cambridge English-Urdu, the Urdu
    # Dictionary, UrduPure), each of which gives پاس ورڈ and خفیہ لفظ. The unspaced
    # spelling is here too because a label is often written without the space, and
    # the folding below does not drop one: پاس ورڈ and پاسورڈ are two strings, so
    # each needs its own entry. رمز is not repeated here - it is Arabic for code or
    # symbol, it is already in the list above, and it never meant password.
    r"|پاس ورڈ|پاسورڈ|خفیہ لفظ"
)
_TEXT_FIELDS = frozenset({"axtextfield", "axtextarea", "axsearchfield", "axcombobox", "edit", "field", "textfield",
                         "text field", "entry", "textbox", "text box", "combobox", "input"})
# Files whose name alone marks them, anywhere on disk: a project-local config is still
# Drishti's own configuration. The name lock is a spelling lock, kept because it is the
# only one that works for a path that does not exist yet.
_PRIVATE_NAMES = frozenset({"drishti.toml", "vendored.toml", "update_keys.json"})
# How many entries inside the private roots are compared by identity. A private root is
# a small configuration directory; the bound keeps a pathological one from turning a
# file check into a directory crawl.
_PRIVATE_SCAN = 2048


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


def _own_names(row: dict[str, Any]) -> list[str]:
    """The field's own names: what it is called, not the dialog it sits in.

    A dialog's text can be a whole sentence in a language we do not read; reading that
    as the field's name would make every field in the dialog unnameable. These are the
    names an app gives the control itself.
    """
    names = []
    for key in NAME_KEYS:
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            names.append(value.strip())
    return names


def _script(char: str) -> str | None:
    """The script this letter is written in, or None when no list covers it."""
    return next((name for name in KNOWN_SCRIPTS if unicodedata.name(char, "").startswith(name)), None)


def _unreadable(names: list[str]) -> bool:
    """Whether a name carries a letter in a script this build has no words for.

    A name made of digits and punctuation is not unreadable, it is unnamed: there is
    nothing to read either way, and the platform's own password flag is what decides it.
    """
    for name in names:
        for char in name:
            if char.isalpha() and _script(char) is None:
                return True
    return False


CREDENTIAL_NAMED = "named"
CREDENTIAL_UNREADABLE = "unreadable"


def credential_reason(row: dict[str, Any]) -> str:
    """Why this control is a credential field, or "" when it is not one.

    Three answers, and the third is the one this function exists for:

    * the platform says so - `is_password`, or a secure-text role. That is the only
      signal that does not depend on a language.
    * its name carries a credential word in a language the lists hold, read the way a
      person reads it: `cvvInput` is `cvv input`, `otp_code` is `otp code`.
    * its name is written in a script the lists do not cover at all, so no word can be
      looked up in it. A field we cannot name is a field we cannot clear, so it is
      treated as a credential field - and the refusal says which of the two it is,
      because "a password field" and "a field named in a language I do not read" are
      not the same sentence to a person.
    """
    role = _fold(str(row.get("role") or ""))
    subrole = _fold(str(row.get("subrole") or ""))
    if row.get("is_password") is True or any(needle in f"{role} {subrole}" for needle in ("password", "securetext")):
        return CREDENTIAL_NAMED
    if role not in _TEXT_FIELDS:
        return ""
    names = _own_names(row)
    if any(_CREDENTIAL.search(_fold(as_words(name))) for name in names):
        return CREDENTIAL_NAMED
    if _unreadable(names):
        return CREDENTIAL_UNREADABLE
    return ""


def credential_control(row: dict[str, Any]) -> bool:
    """Whether this control is a field whose value must not be typed into or shown."""
    return bool(credential_reason(row))


# ------------------------------------------------------------ filesystem identity
# Whether a path is Drishti's own state is a question about *which file* it is, not
# about how the path is spelled. The same file has one identity and many spellings: a
# long name and its 8.3 alias, a drive letter and the UNC share behind it, a junction
# or symlink and its target, a hard link and the file it links to. A guard that compares
# strings answers a question nobody asked, and answers it wrong for every one of those.

def _part(name: str) -> str:
    """One path component, in the case the platform compares names in."""
    # Windows and a default macOS volume are case-insensitive, so two spellings of one
    # directory are one directory. Linux is case-sensitive, and folding there would make
    # the check stricter than the filesystem: it stays exact.
    return name.casefold() if os.name == "nt" or sys.platform == "darwin" else name


def _same(left: Path, right: Path) -> bool:
    """Whether two paths are the same file, by the OS's own identity."""
    try:
        return os.path.samefile(left, right)
    except (OSError, ValueError):
        return False


def _canonical(path: Path) -> Path:
    """The OS's canonical spelling of a path.

    On Windows this is the final path of an opened handle, so 8.3 names, junctions,
    symlinks, `subst` drives and mapped shares all come back as the one real path. On
    POSIX it is realpath. A path that does not exist is canonicalised as far as it does
    exist, which is the part that can be a link at all.
    """
    try:
        return Path(os.path.realpath(path))
    except (OSError, ValueError):
        return path


def _deepest_existing(path: Path) -> tuple[Path, tuple[str, ...]]:
    """The longest existing prefix of `path`, and the components after it."""
    tail: list[str] = []
    current = path
    while True:
        try:
            if current.exists() or current.is_symlink():
                return current, tuple(reversed(tail))
        except OSError:
            pass
        parent = current.parent
        if parent == current:
            return current, tuple(reversed(tail))
        tail.append(current.name)
        current = parent


def _resolved_form(path: Path) -> Path:
    """`path` with its existing prefix replaced by the OS's canonical spelling."""
    existing, tail = _deepest_existing(path)
    canonical = _canonical(existing)
    return canonical.joinpath(*tail) if tail else canonical


def _inside(child: Path, parent: Path) -> bool:
    """Whether `child` is `parent` or below it, component by component."""
    child_parts = [_part(piece) for piece in child.parts]
    parent_parts = [_part(piece) for piece in parent.parts]
    return len(child_parts) >= len(parent_parts) and child_parts[: len(parent_parts)] == parent_parts


def _roots(extra_roots: tuple[Path, ...]) -> tuple[Path, ...]:
    from drishti.config import config_dir

    return (config_dir(), Path.home() / ".drishti", *extra_roots)


def _private_files(roots: tuple[Path, ...]) -> list[Path]:
    """Files inside the private roots, so a link to one is recognised by identity.

    A hard link has no target to follow: the only way to know it is the same file is to
    compare it with the file. Bounded, and it follows no directory links of its own, so a
    link loop inside the configuration directory cannot hang the check.
    """
    found: list[Path] = []
    budget = _PRIVATE_SCAN
    for root in roots:
        try:
            if not root.is_dir():
                continue
        except OSError:
            continue
        for base, folders, files in os.walk(root, onerror=lambda exc: None):
            for name in files:
                found.append(Path(base) / name)
                budget -= 1
                if budget <= 0:
                    return found
            try:
                depth = len(Path(base).relative_to(root).parts)
            except ValueError:
                depth = 0
            if depth >= 3:
                folders[:] = []
    return found


def private_file(path: Path, extra_roots: tuple[Path, ...] = ()) -> bool:
    """Whether `path` is Drishti's own configuration, keys or data.

    Three locks, and the last two do not read the spelling:

    1. The name: a `.drishti` component, one of the private file names, or a path inside
       a private root as spelled. Cheap, and the only lock that can answer for a path
       that does not exist and has no existing parent inside a private root.
    2. Identity: the path, or its deepest existing parent, is the same file as a private
       root or as a file inside one. A hard link, an 8.3 alias, a junction, a symlink, a
       `subst` drive or a mapped share all stat to the same object, so this is the lock
       that answers "which file", not "which words".
    3. Canonical containment: the existing prefix of the path is re-spelled by the OS
       and compared with the re-spelled root. This covers a path that does not exist yet
       under a directory that is a link, and a spelling difference in a component above
       the last one that exists.

    An unreadable path is treated as private, because private state cannot be ruled out.
    This is a check at one moment: it does not make the write that follows atomic, and a
    local process that swaps the path between the check and the write is outside the
    boundary the threat model draws.
    """
    try:
        given = path.expanduser()
        if not given.is_absolute():
            given = Path.cwd() / given
        roots = _roots(extra_roots)
        # 1. The name.
        for candidate in (given, _canonical(given)):
            if ".drishti" in {_part(piece) for piece in candidate.parts}:
                return True
            if _part(candidate.name) in _PRIVATE_NAMES:
                return True
        existing, _ = _deepest_existing(given)
        # 2. Identity.
        for root in roots:
            if _same(given, root) or _same(existing, root):
                return True
        if existing.exists():
            for known in _private_files(roots):
                if _same(existing, known):
                    return True
        # 3. Canonical containment.
        resolved = _resolved_form(given)
        for root in roots:
            if _inside(resolved, _resolved_form(root)):
                return True
        return False
    except (OSError, RuntimeError, ValueError):
        return True  # private state cannot be ruled out for an unreadable path


# Names that are ours whatever the directory: opening one of these is opening our own
# state, and a bare name is enough to say so.
_PRIVATE_NAMES = frozenset({"drishti.toml", "vendored.toml", "update_keys.json", ".drishti"})


def path_shaped(target: str) -> bool:
    """Whether a target can name a file, rather than an application.

    "Notepad" is an application name: Windows resolves it through PATH and App Paths,
    and it never means a file in the current directory. Treating it as a path made
    `open Notepad` resolve against whatever directory the client happened to start
    in, so a client launched from inside its own state folder refused every `open`
    with "Drishti does not open its own configuration or key files" - a sentence
    about a file the person never mentioned, blocking the most ordinary action there
    is. A separator, a drive letter, a leading tilde or a leading dot is what makes a
    target a path.
    """
    text = target.strip().strip("\"'")
    if not text:
        return False
    if text.startswith(("~", ".", "/", "\\")):
        return True
    if len(text) > 1 and text[1] == ":" and text[0].isalpha():
        return True
    return "/" in text or "\\" in text


def private_name(target: str) -> bool:
    """Whether a bare name is one of our own files."""
    leaf = _fold(target.strip().strip("\"'")).replace("\\", "/").rsplit("/", 1)[-1]
    return leaf in _PRIVATE_NAMES


def _file_url_path(target: str) -> Path | None:
    """The local path a `file:` URL names, or None when it names none."""
    try:
        parsed = urlparse(target)
    except ValueError:
        return None
    if parsed.scheme.casefold() != "file":
        return None
    raw = unquote(parsed.path or "")
    if parsed.netloc and parsed.netloc.casefold() != "localhost":
        return Path(f"//{parsed.netloc}{raw}")  # a UNC share written as a URL
    if re.match(r"^/[A-Za-z]:", raw):
        raw = raw[1:]  # file:///C:/... names C:\...
    return Path(raw) if raw else None


def _open_refusal(target: str) -> str:
    """A URL is not a local path, but a `file:` URL is one, and is read as one."""
    if target.casefold().startswith("file:"):
        local = _file_url_path(target)
        if local is not None and private_file(local):
            return "Drishti does not open its own configuration or key files"
    if "://" in target:
        return ""  # a URL is not an OS process or a local path
    # App names are checked before launch; the native client also checks the
    # actual target process before posting input.
    if reason := app_refusal(target):
        return reason
    for spelling in {target, target.replace("\\", "/")}:
        if spelling and (path_shaped(spelling) or private_name(spelling)) and private_file(Path(spelling)):
            return "Drishti does not open its own configuration or key files"
    return ""


def command_refusal(cmd: Command, app: str, controls: list[dict[str, Any]]) -> str:
    if cmd.verb == "open":
        target = str(cmd.args.get("target") or cmd.args.get("text") or "")
        if reason := _open_refusal(target):
            return reason
    if cmd.verb in _TOUCH:
        if reason := app_refusal(app):
            return reason
        reasons = {credential_reason(row) for row in controls}
        if CREDENTIAL_NAMED in reasons:
            return "Drishti does not act on password or credential fields"
        if CREDENTIAL_UNREADABLE in reasons:
            return (
                "That field is named in a script Drishti does not read, so it cannot tell a "
                "password box from an ordinary one. It does not act on a field it cannot name."
            )
        if reason := security_dialog(controls):
            return reason
    # Let go is deliberately not blocked: the executor must be able to release
    # an already-held key or button even if a protected surface takes focus.
    return ""
