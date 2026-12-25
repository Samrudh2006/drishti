"""The data folder is private, whoever opens it.

Every store under ~/.drishti - notes, journal, tasks, automations, lessons, the handoff
state - creates its folder with mode 0700, and `mkdir(mode=...)` only applies at
creation. A folder made under a looser umask before this rule existed stays readable, and
nothing noticed: the only place that checked was the control socket's own path.

The rule is the one the socket path already used, applied in one place and called by every
store: if the folder belongs to us and others can read it but not write it, nothing can
have been planted there, so tightening it is safe and is what we do; if it belongs to
somebody else, or others can write to it, we refuse with a sentence that names the path
rather than running with a readable notes store.

Refusing rather than quietly chmod-ing something we were not asked to touch is the
deliberate half: a folder others can write to may already hold something that was put
there, and changing its mode would hide that rather than report it.

Windows has no POSIX mode, so the same rule is kept in Windows' own vocabulary: the
folder's DACL may grant only the person running it, and the machine's own accounts
(SYSTEM and Administrators) so the tools that are meant to see everything still can.
An inherited DACL is not that - it is whatever the profile directory happened to hand
down - so the folder is checked on every start and tightened when it is not private,
and the control folder (which holds the port and the token the client drives the brain
with) is created through this same function rather than by a plain mkdir.
"""

from __future__ import annotations

import os
from pathlib import Path

__all__ = ["PRIVATE", "ensure_private"]

# What a data folder must be: owner only.
PRIVATE = 0o700


# The accounts a private folder may still grant on Windows: the machine's own, which
# are meant to see everything, and the person running the program (added by name of
# their SID, which is read at run time).
WINDOWS_MACHINE_SIDS = ("S-1-5-18", "S-1-5-32-544")  # SYSTEM, Administrators

# Any of these in the DACL means the folder is not private: everyone, the built-in
# users group, authenticated users, anonymous, and the interactive logon group.
WINDOWS_NOT_PRIVATE_SIDS = ("S-1-1-0", "S-1-5-32-545", "S-1-5-11", "S-1-5-7", "S-1-5-4")


def _windows_dacl(path: Path) -> tuple[list[str], bool]:
    """The SIDs in `path`'s DACL and whether the DACL is protected from inheritance.

    Raises OSError when Windows will not say, which the caller treats as "not private":
    a check that cannot answer must not open the door.
    """
    import ctypes
    from ctypes import wintypes

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)  # type: ignore[attr-defined]

    class AceHeader(ctypes.Structure):
        _fields_ = [("AceType", ctypes.c_ubyte), ("AceFlags", ctypes.c_ubyte), ("AceSize", wintypes.WORD)]

    class AllowedAce(ctypes.Structure):
        _fields_ = [("Header", AceHeader), ("Mask", wintypes.DWORD), ("SidStart", wintypes.DWORD)]

    dacl = ctypes.c_void_p()
    sd = ctypes.c_void_p()
    info = wintypes.DWORD(0x00000004)  # DACL_SECURITY_INFORMATION
    code = advapi32.GetNamedSecurityInfoW(
        ctypes.c_wchar_p(str(path)),
        1,  # SE_FILE_OBJECT
        info,
        None,
        None,
        ctypes.byref(dacl),
        None,
        ctypes.byref(sd),
    )
    if code != 0:
        raise OSError(f"GetNamedSecurityInfoW failed for {path} (code {code})")
    try:
        control = wintypes.WORD(0)
        revision = wintypes.DWORD(0)
        if not advapi32.GetSecurityDescriptorControl(sd, ctypes.byref(control), ctypes.byref(revision)):
            raise OSError(f"GetSecurityDescriptorControl failed for {path}")
        protected = bool(control.value & 0x1000)  # SE_DACL_PROTECTED
        sids: list[str] = []
        if not dacl.value:
            # No DACL at all is everyone, full control.
            return [], protected
        count = wintypes.DWORD(0)
        advapi32.GetAclInformation(dacl, ctypes.byref(count), ctypes.sizeof(count), 2)  # AclSizeInformation
        for index in range(count.value):
            ace = ctypes.c_void_p()
            if not advapi32.GetAce(dacl, wintypes.DWORD(index), ctypes.byref(ace)):
                raise OSError(f"GetAce failed for {path} at {index}")
            allowed = ctypes.cast(ace, ctypes.POINTER(AllowedAce)).contents
            if allowed.Header.AceType not in (0, 1):  # ACCESS_ALLOWED, ACCESS_DENIED
                continue
            sid_ptr = ctypes.cast(ctypes.byref(allowed, AllowedAce.SidStart.offset), ctypes.c_void_p)
            as_text = ctypes.c_wchar_p()
            if not advapi32.ConvertSidToStringSidW(sid_ptr, ctypes.byref(as_text)):
                raise OSError(f"ConvertSidToStringSidW failed for {path}")
            try:
                sids.append(as_text.value or "")
            finally:
                ctypes.windll.kernel32.LocalFree(as_text)  # type: ignore[attr-defined]
        return sids, protected
    finally:
        ctypes.windll.kernel32.LocalFree(sd)  # type: ignore[attr-defined]


def _windows_user_sid() -> str:
    """The SID of the person running this program."""
    import ctypes
    from ctypes import wintypes

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)  # type: ignore[attr-defined]
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):  # TOKEN_QUERY
        raise OSError("OpenProcessToken failed")
    try:
        size = wintypes.DWORD(0)
        advapi32.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))  # TokenUser
        buffer = ctypes.create_string_buffer(size.value)
        if not advapi32.GetTokenInformation(token, 1, buffer, size, ctypes.byref(size)):
            raise OSError("GetTokenInformation failed")
        sid = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_void_p))[0]
        as_text = ctypes.c_wchar_p()
        if not advapi32.ConvertSidToStringSidW(sid, ctypes.byref(as_text)):
            raise OSError("ConvertSidToStringSidW failed")
        try:
            return as_text.value or ""
        finally:
            kernel32.LocalFree(as_text)
    finally:
        kernel32.CloseHandle(token)


def _windows_is_private(directory: Path) -> bool:
    """Does the folder's DACL grant only the person running it and the machine?"""
    try:
        sids, protected = _windows_dacl(directory)
        allowed = {_windows_user_sid(), *WINDOWS_MACHINE_SIDS}
    except OSError:
        return False
    if not protected:
        # An inherited grant is not one this program made, and it can change under it.
        return False
    if not sids:
        return False
    return all(sid in allowed for sid in sids) and not any(sid in WINDOWS_NOT_PRIVATE_SIDS for sid in sids)


def _windows_tighten(directory: Path) -> None:
    """Replace the folder's DACL with one that grants only the person and the machine."""
    import subprocess

    grants = ["*" + _windows_user_sid(), *(f"*{sid}" for sid in WINDOWS_MACHINE_SIDS)]
    command = ["icacls", str(directory), "/inheritance:r"]
    command += ["/grant:r", *(f"{grant}:(OI)(CI)F" for grant in grants)]
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise OSError(f"icacls could not tighten {directory}: {done.stderr.strip() or done.stdout.strip()}")


def ensure_private(directory: Path) -> None:
    """Make `directory` owner-only, or refuse with the path in the sentence.

    Raises PermissionError when the folder is not ours or others can write to it, because
    then it is not a folder this program may quietly take over.
    """
    directory.mkdir(mode=PRIVATE, parents=True, exist_ok=True)
    if os.name == "nt":
        # Windows has no POSIX mode to check: the DACL is the rule, and it is checked on
        # every call so a folder made earlier under an inherited DACL is tightened the
        # first time this program runs against it.
        if _windows_is_private(directory):
            return
        try:
            _windows_tighten(directory)
        except OSError as exc:
            raise PermissionError(f"{directory} must be private, and it could not be made so: {exc}") from exc
        if not _windows_is_private(directory):
            raise PermissionError(
                f"{directory} must be private, and it is not: only this account may read it. "
                "Move the data, or set the folder's permissions by hand."
            )
        return
    info = directory.stat()
    others = info.st_mode & 0o077
    if not others:
        return
    if info.st_uid == os.getuid() and not info.st_mode & 0o022:
        # Made earlier under the default umask: others could read it but never write to
        # it, so nothing can have been planted and tightening is safe.
        directory.chmod(PRIVATE)
        return
    raise PermissionError(f"{directory} must be private (0700), and it is not: change its mode, or move the data")
