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
from typing import Any
from drishti import win_signatures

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

# OWNER RIGHTS: not a person. It grants whatever rights it names to the OWNER of the
# object, whoever that is. A runner image sets it on the temp folder, so a folder this
# program tightened kept it and every store test refused - 194 failures on the shipped
# interpreter, none of them a folder anybody else could write to. It is read here as
# the owner, and it counts only when that owner is already one of the accounts this
# folder may grant: this user, SYSTEM or Administrators. Under any other owner it is a
# stranger holding the rights it names, and the folder is refused.
WINDOWS_OWNER_RIGHTS = "S-1-3-4"

# TrustedInstaller, the account Windows gives the system's own files to. A folder this
# program made is never owned by it, but a folder it is asked to take over might be, and
# refusing those would be the same false refusal in a different costume.
WINDOWS_TRUSTED_INSTALLER = "S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464"


def _windows_api() -> tuple[Any, Any]:
    """advapi32 and kernel32 with every signature this module uses spelled out.

    ctypes assumes `int` for a return value and `int` for an argument when nothing is
    declared, and a Windows HANDLE is pointer-sized: the first version of this code
    passed `GetCurrentProcess()`'s pseudo-handle as a 32-bit int, so `OpenProcessToken`
    failed on every 64-bit runner. Declaring the types is the whole fix.
    """
    import ctypes
    from ctypes import wintypes

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)  # type: ignore[attr-defined]
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]

    # The handles and their widths come from the one table.
    win_signatures.declare(kernel32, "kernel32")
    win_signatures.declare(advapi32, "advapi32")
    kernel32.LocalFree.argtypes = [wintypes.HANDLE]
    kernel32.LocalFree.restype = wintypes.HANDLE

    advapi32.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    advapi32.GetTokenInformation.restype = wintypes.BOOL
    advapi32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_wchar_p)]
    advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL
    advapi32.GetNamedSecurityInfoW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_int,
        wintypes.DWORD,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi32.GetNamedSecurityInfoW.restype = wintypes.DWORD
    advapi32.GetSecurityDescriptorControl.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.WORD),
        ctypes.POINTER(wintypes.DWORD),
    ]
    advapi32.GetSecurityDescriptorControl.restype = wintypes.BOOL
    advapi32.GetAclInformation.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_int]
    advapi32.GetAclInformation.restype = wintypes.BOOL
    advapi32.GetAce.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
    advapi32.GetAce.restype = wintypes.BOOL
    return advapi32, kernel32


def _windows_sid_text(advapi32: Any, kernel32: Any, sid: Any) -> str:
    """A SID as `S-1-5-...`."""
    import ctypes

    as_text = ctypes.c_wchar_p()
    if not advapi32.ConvertSidToStringSidW(sid, ctypes.byref(as_text)):
        raise OSError("ConvertSidToStringSidW failed")
    try:
        return as_text.value or ""
    finally:
        kernel32.LocalFree(ctypes.cast(as_text, ctypes.c_void_p))


def _windows_dacl(path: Path) -> tuple[list[str], bool, str]:
    """The SIDs in `path`'s DACL and whether the DACL is protected from inheritance.

    Raises OSError when Windows will not say, which the caller treats as "not private":
    a check that cannot answer must not open the door.
    """
    import ctypes
    from ctypes import wintypes

    class AceHeader(ctypes.Structure):
        _fields_ = [("AceType", ctypes.c_ubyte), ("AceFlags", ctypes.c_ubyte), ("AceSize", wintypes.WORD)]

    class AclSizeInformation(ctypes.Structure):
        # GetAclInformation(AclSizeInformation) fills THREE dwords. A four-byte buffer
        # made the call fail outright, which read as "the DACL could not be read" on
        # every folder.
        _fields_ = [
            ("AceCount", wintypes.DWORD),
            ("AclBytesInUse", wintypes.DWORD),
            ("AclBytesFree", wintypes.DWORD),
        ]

    advapi32, kernel32 = _windows_api()
    owner = ctypes.c_void_p()
    dacl = ctypes.c_void_p()
    sd = ctypes.c_void_p()
    code = advapi32.GetNamedSecurityInfoW(
        str(path),
        1,  # SE_FILE_OBJECT
        0x00000001 | 0x00000004,  # OWNER | DACL
        ctypes.byref(owner),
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
        owner_sid = ""
        if owner.value:
            owner_sid = _windows_sid_text(advapi32, kernel32, owner)
        if not dacl.value:
            # No DACL at all is everyone, full control.
            return [], protected, owner_sid
        size_information = AclSizeInformation()
        if not advapi32.GetAclInformation(
            dacl,
            ctypes.byref(size_information),
            ctypes.sizeof(size_information),
            2,  # AclSizeInformation
        ):
            raise OSError(f"GetAclInformation failed for {path}")
        sids: list[str] = []
        for index in range(size_information.AceCount):
            ace = ctypes.c_void_p()
            if not advapi32.GetAce(dacl, index, ctypes.byref(ace)):
                raise OSError(f"GetAce failed for {path} at {index}")
            header = ctypes.cast(ace, ctypes.POINTER(AceHeader)).contents
            if header.AceType not in (0, 1):  # ACCESS_ALLOWED, ACCESS_DENIED
                continue
            # The SID starts 8 bytes into an ACCESS_ALLOWED_ACE: a 4-byte header and a
            # 4-byte mask. Read it from the ACE's own memory. The first version cast the
            # ACE to a struct and took `.contents`, which COPIES the declared fields and
            # nothing after them - so the SID was read out of a copy that did not hold
            # it, and every SID came back as nonsense.
            address = ace.value
            if address is None:  # c_void_p is None for NULL, which GetAce cannot return
                raise OSError(f"GetAce handed back no pointer for {path} at {index}")
            sid_ptr = ctypes.c_void_p(address + 8)
            sids.append(_windows_sid_text(advapi32, kernel32, sid_ptr))
        return sids, protected, owner_sid
    finally:
        kernel32.LocalFree(sd)


def _windows_user_sid() -> str:
    """The SID of the person running this program."""
    import ctypes
    from ctypes import wintypes

    advapi32, kernel32 = _windows_api()
    token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):  # TOKEN_QUERY
        code = ctypes.get_last_error()  # type: ignore[attr-defined]
        raise OSError(f"OpenProcessToken failed (code {code})")
    try:
        size = wintypes.DWORD(0)
        advapi32.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))  # TokenUser
        if not size.value:
            raise OSError("GetTokenInformation reported no size for the token's user")
        buffer = ctypes.create_string_buffer(size.value)
        if not advapi32.GetTokenInformation(token, 1, buffer, size, ctypes.byref(size)):
            code = ctypes.get_last_error()  # type: ignore[attr-defined]
            raise OSError(f"GetTokenInformation failed (code {code})")
        sid = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_void_p))[0]
        return _windows_sid_text(advapi32, kernel32, sid)
    finally:
        kernel32.CloseHandle(token)


def _windows_is_private(directory: Path) -> bool:
    """Does the folder's DACL grant only the person running it and the machine?"""
    try:
        sids, protected, owner = _windows_dacl(directory)
        mine = _windows_user_sid()
        allowed = {mine, *WINDOWS_MACHINE_SIDS, WINDOWS_TRUSTED_INSTALLER}
    except OSError:
        return False
    if not protected:
        # An inherited grant is not one this program made, and it can change under it.
        return False
    if not sids:
        return False
    # The owner is part of "private", not beside it. A folder owned by somebody else is
    # theirs to re-ACL whenever they like, whatever its DACL says today, so the token in
    # it is not ours to trust. This is the same rule engine/provider/chatgpt.py's
    # judge_acl already applies to the credential store.
    if owner not in allowed:
        return False
    # OWNER RIGHTS is the owner. That grants nothing new when the owner is already an
    # account this folder may grant (this user, SYSTEM, Administrators - the runner's
    # temp folders are owned by Administrators); under any other owner it is a stranger.
    owner_rights_is_allowed = WINDOWS_OWNER_RIGHTS in sids and owner in allowed
    permitted = allowed | ({WINDOWS_OWNER_RIGHTS} if owner_rights_is_allowed else set())
    return all(sid in permitted for sid in sids) and not any(sid in WINDOWS_NOT_PRIVATE_SIDS for sid in sids)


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
            try:
                held, protected, owner = _windows_dacl(directory)
                detail = (
                    f"its DACL holds {sorted(held)}, owned by {owner or 'nobody readable'}, "
                    f"inheritance {'off' if protected else 'on'}"
                )
            except OSError as exc:
                detail = f"its DACL could not be read: {exc}"
            if owner and owner not in {_windows_user_sid(), *WINDOWS_MACHINE_SIDS, WINDOWS_TRUSTED_INSTALLER}:
                raise PermissionError(
                    f"{directory} must be private, and it is not: it belongs to {owner}, who can "
                    f"change its permissions at any time ({detail}). Take ownership of the folder, "
                    f"or move the data."
                )
            raise PermissionError(
                f"{directory} must be private, and it is not: only this account may read it "
                f"({detail}). Move the data, or set the folder's permissions by hand."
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
