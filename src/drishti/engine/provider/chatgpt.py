"""The ChatGPT plan provider: plan through the user's own Codex CLI.

`chatgpt:` runs the Codex CLI the user already installed and signed in with
(`codex login`), as an app-server over stdio (JSON-RPC, one JSON object per
line). Someone with a ChatGPT plan can then run this product with no API key.

What this adapter does and does not do:

- It finds `codex` in the usual install folders, then in absolute PATH folders
  (never empty, relative or current-folder entries), or takes an absolute
  `codex_bin` / DRISHTI_CODEX_BIN. The file and its folder must be owned by root
  or the user and not writable by anyone else. It never installs or downloads
  it, and every Codex command runs with that one path, a trimmed environment (no
  API keys) and the home folder or an empty one as the working folder.
- It never reads, copies or forwards the user's Codex credentials. It only runs
  the CLI, which signs in by itself; the sign-in state comes from the protocol's
  `account/read` (account type and plan, no token) or from `codex login status`,
  whose output is classified and never printed.
- Codex runs locked down: the shell, apps, plugins, browser, computer use, image
  tools, sub-agents and web search are off, every configured MCP server is
  disabled for this process (the list must be read in full, and the running
  app-server must then report no MCP server on, or the provider stops), the
  sandbox is read-only, approvals are never granted, threads are ephemeral (not
  saved) and the working directory is an empty folder. The model gets exactly one
  tool, `drishti_commands`, which hands command lines back.
- Lines from that tool are yielded as plain text, so they go through the same
  parser, safety gate and mode (dry-run, background, drive) as every other
  provider. If Codex starts any other tool, the turn is interrupted and the step
  fails closed.

Each `stream()` call is one ephemeral thread with one turn: the brain sends a
fresh system prompt and context every turn, so no history is kept in Codex. One
app-server process is shared per event loop and binary.
"""

from __future__ import annotations

import asyncio
import atexit
import ctypes
import json
import os
import re
import subprocess
import sys
from collections import deque
from glob import glob
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Mapping, Sequence

from drishti import __version__
from drishti.engine.keys import platform_now
from drishti.engine.types import Frame, Message, ToolSpec
from drishti.platforms import PLATFORM_NAMES

from .base import ProviderError, StreamTiming
from .errors import AUTH, BROKEN, CONFIG, NO_REPLY, NOT_RUNNING, REQUEST, SERVER, TIMEOUT, own_failure

TOOL_NAME = "drishti_commands"
MAX_LINES_PER_CALL = 24
MAX_LINE_CHARS = 2000

TOOL_DESCRIPTION = (
    "Hand Drishti the next command lines to run on the user's Mac. Each string is one command in the "
    'Drishti grammar from your instructions (for example: press cmd+t, click 412 230, type "hello", '
    'done "summary"). Drishti checks every line with its safety gate before anything happens.'
)
def tool_description(platform: str | None = None) -> str:
    """The tool description for the client's platform.

    On a macOS client this is TOOL_DESCRIPTION byte for byte: that is the wording the
    model has been tuned against, and changing it there would be a change with no
    cause. Anywhere else the app noun and the shortcut it names have to be the ones
    that exist on that machine, or the example teaches a key that is not there.
    """
    name = platform_now() if platform is None else platform
    if name == "macos":
        return TOOL_DESCRIPTION
    noun = PLATFORM_NAMES.get(name, "")
    text = TOOL_DESCRIPTION.replace("the user's Mac", f"the user's {noun} computer")
    return text.replace("press cmd+t", "press ctrl+t")


def tool_spec(platform: str | None = None) -> dict[str, Any]:
    """The tool spec with the description the client's platform can act on."""
    return {**TOOL_SPEC, "description": tool_description(platform)}


TOOL_SPEC: dict[str, Any] = {
    "type": "function",
    "name": TOOL_NAME,
    "description": TOOL_DESCRIPTION,
    "inputSchema": {
        "type": "object",
        "properties": {
            "lines": {
                "type": "array",
                "items": {"type": "string"},
                "minItems": 1,
                "maxItems": MAX_LINES_PER_CALL,
                "description": "Command lines, in order, one command per string.",
            }
        },
        "required": ["lines"],
        "additionalProperties": False,
    },
}

TOOL_PREAMBLE = (
    "You are running inside Drishti through the Codex CLI. You have exactly one tool, "
    f"{TOOL_NAME}. Deliver this turn's command lines by calling {TOOL_NAME} once with all of them, "
    "then end your turn. Do not write the commands as chat text and do not use any other tool.\n\n"
)

# Codex features turned off for this process, where this Codex version has them
# (an unknown `--disable` name makes Codex refuse to start).
DISABLE_FEATURES = (
    "shell_tool",
    "unified_exec",
    "apps",
    "plugins",
    "browser_use",
    "browser_use_external",
    "computer_use",
    "in_app_browser",
    "image_generation",
    "view_image",
    "multi_agent",
    "multi_agent_v2",
    "memories",
    "hooks",
    "goals",
    "sleep_tool",
    "tool_suggest",
    "web_search_request",
    "web_search_cached",
    "standalone_web_search",
    "skill_mcp_dependency_install",
    "request_permissions_tool",
)
# Fail closed: refuse a Codex that cannot turn these off.
REQUIRED_DISABLED = ("shell_tool",)
# Thread items one turn may contain. Anything else means Codex used a tool it
# should not have: the turn is interrupted and the step fails.
ALLOWED_ITEMS = {"userMessage", "agentMessage", "reasoning", "plan", "dynamicToolCall", "contextCompaction"}
_BARE_KEY = re.compile(r"^[A-Za-z0-9_-]+$")
_V1_APPROVALS = {"execCommandApproval", "applyPatchApproval"}
_V2_APPROVALS = {"item/commandExecution/requestApproval", "item/fileChange/requestApproval"}

SIGN_IN_HINT = "Run `codex login` in Terminal and choose Sign in with ChatGPT."
INSTALL_HINT = (
    "Drishti could not find a trusted Codex CLI. Install it yourself (see developers.openai.com/codex), "
    "run `codex login`, or set codex_bin / DRISHTI_CODEX_BIN to its absolute path."
)


# ------------------------------------------------------------------ finding the CLI
# Groups whose members can already act as root (macOS): a folder they may write
# to is as trusted as a root-owned one. Homebrew's /opt/homebrew/bin is admin-writable.
_TRUSTED_GIDS = {0, 80}  # wheel, admin
_SYSTEM_PATH = ["/usr/bin", "/bin", "/usr/sbin", "/sbin"]


def _candidate_dirs(home: Path) -> list[str]:
    """Where `codex` usually lives. Searched before PATH, so an earlier PATH
    folder cannot shadow a normal install."""
    dirs = [
        str(home / ".local/bin"),
        "/opt/homebrew/bin",
        "/usr/local/bin",
        str(home / ".npm-global/bin"),
        str(home / ".bun/bin"),
        str(home / ".volta/bin"),
        str(home / ".cargo/bin"),
    ]
    dirs += sorted(glob(str(home / ".nvm/versions/node/*/bin")), reverse=True)
    return dirs


def ownership_issue() -> str | None:
    """A refusal when this platform cannot tell who may replace a program.

    Windows answers it from the file's owner and DACL (`_windows_safe_owner`). A
    POSIX system without uids cannot answer it at all, and then nothing is
    trusted rather than everything."""
    if sys.platform == "win32":
        return None
    if not hasattr(os, "getuid"):
        return (
            "Drishti will not run a Codex CLI here: this platform cannot tell who is allowed "
            "to replace the program. Choose another provider."
        )
    return None


# ------------------------------------------------------------------- Windows trust
# Windows has no uid. What it has is an owner SID and a DACL, so "nobody but me
# can replace this program" is read from those two: the owner must be this user,
# SYSTEM, Administrators or TrustedInstaller, and no access-allowed entry may
# give the right to replace the file to anyone else.
#
# The rights that can replace a file: write data, append data, write extended
# attributes, write attributes, delete, delete child, and the two that rewrite
# the security descriptor itself. Reading a file is not one of them.
_WIN_WRITE_RIGHTS = 0x00000002 | 0x00000004 | 0x00000010 | 0x00000020 | 0x00000040 | 0x00010000
_WIN_WRITE_RIGHTS |= 0x00040000 | 0x00080000 | 0x40000000 | 0x10000000  # WRITE_DAC, WRITE_OWNER, GENERIC_WRITE, GENERIC_ALL
_WIN_RIGHT_NAMES = (
    (0x00000002, "write-data"),
    (0x00000004, "append-data"),
    (0x00000010, "write-ea"),
    (0x00000020, "write-attributes"),
    (0x00000040, "delete-child"),
    (0x00010000, "delete"),
    (0x00040000, "write-dac"),
    (0x00080000, "write-owner"),
    (0x40000000, "generic-write"),
    (0x10000000, "generic-all"),
)
_WIN_ACE_ALLOWED = 0
_WIN_ACE_DENIED = 1
_WIN_ACE_ALLOWED_OBJECT = 4
_WIN_ACE_INHERIT_ONLY = 0x08
_WIN_ACE_CONTAINER_INHERIT = 0x02
_WIN_ACE_OBJECT_INHERIT = 0x01
_WIN_ALLOWED_SIDS = {
    "S-1-5-18",  # SYSTEM
    "S-1-5-32-544",  # Administrators
    "S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464",  # TrustedInstaller
}
# Entries that name the owner rather than a separate trustee. The owner is
# already required to be trusted, so these add nobody new.
_WIN_OWNER_ALIASES = {
    "S-1-3-0",  # CREATOR OWNER
    "S-1-3-4",  # OWNER RIGHTS
}


# WinDLL and get_last_error exist only on Windows; fetched once so the module
# imports, and type-checks, everywhere.
_WIN_DLL: Any = getattr(ctypes, "WinDLL", None)
_last_error: Any = getattr(ctypes, "get_last_error", None)


class _AceHeader(ctypes.Structure):
    _fields_ = [("AceType", ctypes.c_ubyte), ("AceFlags", ctypes.c_ubyte), ("AceSize", ctypes.c_ushort)]


class _AclSize(ctypes.Structure):
    _fields_ = [
        ("AceCount", ctypes.c_uint32),
        ("AclBytesInUse", ctypes.c_uint32),
        ("AclBytesFree", ctypes.c_uint32),
    ]


# Every Win32 function below is declared with its real return and argument
# types, once. ctypes guesses C int for an undeclared return, and a guessed
# HANDLE is silent and fatal: the pseudo-handle GetCurrentProcess() returns is
# -1, arrives as a 32-bit int, and every call after it fails with
# ERROR_INVALID_HANDLE (6). That is what a wrong signature looks like from the
# outside, so no call in this path is left to the guess.
_HANDLE = ctypes.c_void_p
_DWORD = ctypes.c_uint32
_BOOL = ctypes.c_int
_PVOID = ctypes.c_void_p
_PPWSTR = ctypes.POINTER(ctypes.c_wchar_p)
_PHANDLE = ctypes.POINTER(ctypes.c_void_p)
_PDWORD = ctypes.POINTER(ctypes.c_uint32)

_KERNEL32: Any = None
_ADVAPI32: Any = None


def _win_check(ok: Any, what: str) -> None:
    """Raise with the call's own name and GetLastError when Windows says no."""
    if not ok:
        raise OSError(_last_error(), f"{what} failed")


def _kernel32() -> Any:
    global _KERNEL32
    if _KERNEL32 is None:
        k = _WIN_DLL("kernel32", use_last_error=True)
        k.GetCurrentProcess.restype = _HANDLE
        k.GetCurrentProcess.argtypes = []
        k.CloseHandle.restype = _BOOL
        k.CloseHandle.argtypes = [_HANDLE]
        k.LocalFree.restype = _PVOID
        k.LocalFree.argtypes = [_PVOID]
        _KERNEL32 = k
    return _KERNEL32


def _advapi() -> Any:
    global _ADVAPI32
    if _ADVAPI32 is None:
        a = _WIN_DLL("advapi32", use_last_error=True)
        a.OpenProcessToken.restype = _BOOL
        a.OpenProcessToken.argtypes = [_HANDLE, _DWORD, _PHANDLE]
        a.GetTokenInformation.restype = _BOOL
        a.GetTokenInformation.argtypes = [_HANDLE, ctypes.c_int, _PVOID, _DWORD, _PDWORD]
        a.ConvertSidToStringSidW.restype = _BOOL
        a.ConvertSidToStringSidW.argtypes = [_PVOID, _PPWSTR]
        a.GetNamedSecurityInfoW.restype = _DWORD
        a.GetNamedSecurityInfoW.argtypes = [
            ctypes.c_wchar_p,
            ctypes.c_int,
            _DWORD,
            ctypes.POINTER(_PVOID),
            _PVOID,
            ctypes.POINTER(_PVOID),
            _PVOID,
            ctypes.POINTER(_PVOID),
        ]
        a.GetAclInformation.restype = _BOOL
        a.GetAclInformation.argtypes = [_PVOID, _PVOID, _DWORD, ctypes.c_int]
        a.GetAce.restype = _BOOL
        a.GetAce.argtypes = [_PVOID, _DWORD, ctypes.POINTER(_PVOID)]
        _ADVAPI32 = a
    return _ADVAPI32


def _sid_text(sid: int) -> str:
    """A SID as its string form, so it can be compared without EqualSid."""
    out = ctypes.c_wchar_p()
    _win_check(_advapi().ConvertSidToStringSidW(_PVOID(sid), ctypes.byref(out)), "ConvertSidToStringSidW")
    try:
        return out.value or ""
    finally:
        _kernel32().LocalFree(out)


def _this_user_sid() -> str:
    """The SID of the account this process runs as."""
    advapi, kernel32 = _advapi(), _kernel32()
    token = _HANDLE()
    _win_check(advapi.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)), "OpenProcessToken")
    try:
        size = _DWORD(0)
        # The size probe is supposed to fail with ERROR_INSUFFICIENT_BUFFER.
        advapi.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))
        buf = ctypes.create_string_buffer(size.value)
        _win_check(advapi.GetTokenInformation(token, 1, buf, size, ctypes.byref(size)), "GetTokenInformation")
        return _sid_text(ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0] or 0)
    finally:
        kernel32.CloseHandle(token)


def rights_text(mask: int) -> str:
    """The rights in a mask that can replace a file, by name, or "none"."""
    names = [name for bit, name in _WIN_RIGHT_NAMES if mask & bit]
    return "|".join(names) or "none"


def judge_acl(
    owner: str, entries: Sequence[tuple[int, int, int, str]], allowed: set[str], *, is_dir: bool = False
) -> tuple[bool, list[str]]:
    """The trust decision for one object, apart from the Win32 calls that read it.

    `entries` are (ace type, ace flags, access mask, trustee SID) in the order the
    DACL holds them. Returns (trusted, one line per thing it looked at), so a
    refusal says which entry did it and a person can check the reasoning against
    `icacls` instead of guessing.
    """
    lines: list[str] = []
    if owner not in allowed:
        lines.append(f"owner {owner} is not this user, SYSTEM, Administrators or TrustedInstaller")
        return False, lines
    lines.append(f"owner {owner}: trusted")
    for index, (ace_type, ace_flags, mask, trustee) in enumerate(entries):
        where = f"entry {index}: type {ace_type}, flags 0x{ace_flags:02x}, mask 0x{mask:08x} ({rights_text(mask)}), trustee {trustee}"
        if ace_type == _WIN_ACE_DENIED:
            lines.append(f"{where}: a denial, which grants nothing")
            continue
        if ace_flags & _WIN_ACE_INHERIT_ONLY:
            lines.append(f"{where}: inherited for children only, so it does not apply here")
            continue
        container_only = ace_flags & _WIN_ACE_CONTAINER_INHERIT and not ace_flags & _WIN_ACE_OBJECT_INHERIT
        object_only = ace_flags & _WIN_ACE_OBJECT_INHERIT and not ace_flags & _WIN_ACE_CONTAINER_INHERIT
        if (container_only and not is_dir) or (object_only and is_dir):
            lines.append(f"{where}: inherited for the other kind of object, so it does not apply here")
            continue
        if ace_type == _WIN_ACE_ALLOWED_OBJECT:
            lines.append(f"{where}: an object entry this check cannot read")
            return False, lines
        if ace_type != _WIN_ACE_ALLOWED:
            lines.append(f"{where}: not an access-allowed entry")
            continue
        if not mask & _WIN_WRITE_RIGHTS:
            lines.append(f"{where}: no right that can replace the file")
            continue
        if trustee in allowed or trustee in _WIN_OWNER_ALIASES:
            lines.append(f"{where}: the owner or an administrator may replace it, which is fine")
            continue
        lines.append(f"{where}: may replace the file")
        return False, lines
    lines.append("trusted: nobody outside that set may replace it")
    return True, lines


# The last refusal this process made, so a caller can say why instead of only no.
_LAST_REFUSAL = ""


def last_refusal() -> str:
    """The account of the last Windows trust refusal, or "" when there was none."""
    return _LAST_REFUSAL


def _acl_verdict(name: str) -> tuple[bool, str]:
    """Ask Windows about one path: (trusted, the account of what was read)."""
    advapi, kernel32 = _advapi(), _kernel32()
    owner = ctypes.c_void_p()
    dacl = ctypes.c_void_p()
    descriptor = ctypes.c_void_p()
    rc = advapi.GetNamedSecurityInfoW(
        ctypes.c_wchar_p(name),
        1,  # SE_FILE_OBJECT
        0x00000001 | 0x00000004,  # OWNER | DACL
        ctypes.byref(owner),
        None,
        ctypes.byref(dacl),
        None,
        ctypes.byref(descriptor),
    )
    if rc != 0:
        raise OSError(rc, f"GetNamedSecurityInfoW failed for {name}")
    try:
        allowed = _WIN_ALLOWED_SIDS | {_this_user_sid()}
        if not owner.value:
            return False, f"{name}: the owner could not be read"
        entries: list[tuple[int, int, int, str]] = []
        if not dacl.value:
            return False, f"{name}: a NULL DACL grants everyone everything"
        size = _AclSize()
        _win_check(advapi.GetAclInformation(dacl, ctypes.byref(size), ctypes.sizeof(size), 2), "GetAclInformation")
        for index in range(size.AceCount):
            ace = ctypes.c_void_p()
            _win_check(advapi.GetAce(dacl, index, ctypes.byref(ace)), "GetAce")
            header = ctypes.cast(ace, ctypes.POINTER(_AceHeader)).contents
            base = int(ace.value or 0)
            mask = ctypes.c_uint32.from_address(base + 4).value if header.AceType != _WIN_ACE_ALLOWED_OBJECT else 0
            trustee = "" if header.AceType == _WIN_ACE_ALLOWED_OBJECT else _sid_text(base + 8)
            entries.append((header.AceType, header.AceFlags, mask, trustee))
        trusted, lines = judge_acl(_sid_text(owner.value), entries, allowed, is_dir=os.path.isdir(name))
        return trusted, f"{name}: " + "\n  ".join(lines)
    finally:
        if descriptor.value:
            kernel32.LocalFree(descriptor)


def acl_report(path: str | Path) -> str:
    """Why this path is or is not trusted, as the check saw it.

    A refusal on a machine that is not Windows is reported as the refusal it is;
    nothing here raises, so a failing test prints the account instead of a
    traceback.
    """
    try:
        return _acl_verdict(str(path))[1]
    except Exception as exc:  # noqa: BLE001 - the report is what a person reads
        return f"{path}: the check could not be made ({type(exc).__name__}: {exc})"


def _acl_trusted(name: str) -> bool:
    """True when only this user, SYSTEM, Administrators or TrustedInstaller may
    replace `name`. Raises OSError when the question cannot be answered."""
    trusted, report = _acl_verdict(name)
    if not trusted:
        global _LAST_REFUSAL
        _LAST_REFUSAL = report
    return trusted


def _windows_safe_owner(path: Path) -> bool:
    try:
        return _acl_trusted(str(path))
    except Exception as exc:  # noqa: BLE001 - a question we could not answer is a no
        global _LAST_REFUSAL
        _LAST_REFUSAL = f"{path}: the check could not be made ({type(exc).__name__}: {exc})"
        return False


def _safe_owner(path: Path) -> bool:
    """Whether only root, an admin or this user can replace `path`.

    POSIX reads uid, gid and the mode bits; Windows reads the owner and the DACL.
    """
    if sys.platform == "win32":
        return _windows_safe_owner(path)
    if ownership_issue():
        return False
    try:
        st = path.stat()
    except OSError:
        return False
    if st.st_uid not in (0, os.getuid()) or st.st_mode & 0o002:
        return False
    return not (st.st_mode & 0o020) or st.st_gid in _TRUSTED_GIDS


def trusted_executable(path: str | Path) -> str | None:
    """`path` itself (absolute, unresolved) when it is an executable file nobody
    but root, an admin or this user can replace: the file, its folder, and the
    file and folder a symlink points to. Otherwise None."""
    p = Path(path)
    if not p.is_absolute():
        return None
    try:
        real = p.resolve(strict=True)
    except (OSError, RuntimeError):
        return None
    if not real.is_file() or not os.access(real, os.X_OK):
        return None
    if all(_safe_owner(x) for x in {p.parent, real, real.parent}):
        return str(p)
    return None


def _path_dirs(env: Mapping[str, str]) -> list[str]:
    """PATH folders that may be searched: absolute only, never empty, relative
    or the current folder."""
    try:
        cwd = os.path.realpath(os.getcwd())
    except OSError:
        cwd = None
    out = []
    for entry in env.get("PATH", "").split(os.pathsep):
        if not entry or not os.path.isabs(entry) or os.path.realpath(entry) == cwd:
            continue
        out.append(entry)
    return out


def find_codex(config: Any = None, env: Mapping[str, str] | None = None, home: Path | None = None) -> str | None:
    """The absolute path to the user's Codex CLI, or None. It looks; it never installs.

    An explicit `codex_bin` / DRISHTI_CODEX_BIN must be an absolute path to a
    trusted executable, and nothing else is tried. Otherwise the usual install
    folders come first, then absolute PATH folders (empty, relative and
    current-folder entries are skipped). Every candidate must pass
    `trusted_executable`, and callers keep the answer and use it for every Codex
    command they run."""
    if ownership_issue():
        return None
    source: Mapping[str, str] = os.environ if env is None else env
    explicit = (getattr(config, "codex_bin", "") or source.get("DRISHTI_CODEX_BIN") or "").strip()
    if explicit:
        p = os.path.expanduser(explicit)
        return trusted_executable(p) if os.path.isabs(p) else None
    seen: set[str] = set()
    for folder in [*_candidate_dirs(home or Path.home()), *_path_dirs(source)]:
        if folder in seen or not _safe_owner(Path(folder)):
            continue
        seen.add(folder)
        found = trusted_executable(os.path.join(folder, "codex"))
        if found:
            return found
    return None


# What the Codex CLI gets to run with: enough to start and reach the network,
# never this brain's API keys or anything else.
_ENV_KEEP = {
    "HOME",
    "USER",
    "LOGNAME",
    "SHELL",
    "TMPDIR",
    "LANG",
    "TERM",
    "CODEX_HOME",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "HTTPS_PROXY",
    "HTTP_PROXY",
    "NO_PROXY",
    "ALL_PROXY",
    "https_proxy",
    "http_proxy",
    "no_proxy",
    "all_proxy",
    "__CF_USER_TEXT_ENCODING",
}


def child_env(codex: str, env: Mapping[str, str] | None = None, home: Path | None = None) -> dict[str, str]:
    """A trimmed environment for Codex. PATH holds only trusted folders: where
    `codex` was found, where it really lives (an npm install runs
    `#!/usr/bin/env node`), the usual install folders and the system ones."""
    source: Mapping[str, str] = os.environ if env is None else env
    out = {k: v for k, v in source.items() if k in _ENV_KEEP or k.startswith("LC_")}
    folders = [
        os.path.dirname(codex),
        os.path.dirname(os.path.realpath(codex)),
        *_candidate_dirs(home or Path.home()),
        *_SYSTEM_PATH,
    ]
    path: list[str] = []
    for f in folders:
        if f not in path and os.path.isdir(f) and _safe_owner(Path(f)):
            path.append(f)
    out["PATH"] = os.pathsep.join(path)
    return out


def _run(argv: list[str], timeout: float = 15) -> subprocess.CompletedProcess[str] | None:
    """One Codex CLI command: trimmed environment, home folder as the working
    folder (so no project config from wherever the brain was started)."""
    try:
        return subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
            stdin=subprocess.DEVNULL,
            env=child_env(argv[0]),
            cwd=str(Path.home()),
        )
    except (OSError, subprocess.SubprocessError):
        return None


def login_status(codex: str, run: Callable[..., Any] = _run) -> str:
    """ "chatgpt", "api-key", "signed-out" or "unknown". Runs `codex login status`
    and classifies its words; the output itself is never returned or printed."""
    r = run([codex, "login", "status"])
    if r is None:
        return "unknown"
    text = f"{r.stdout or ''}\n{r.stderr or ''}".lower()
    if r.returncode != 0 or "not logged in" in text:
        return "signed-out"
    if "chatgpt" in text:
        return "chatgpt"
    if "api key" in text:
        return "api-key"
    return "unknown"


def available_features(codex: str, run: Callable[..., Any] = _run) -> set[str]:
    r = run([codex, "features", "list"])
    if r is None or r.returncode != 0:
        return set()
    return {line.split()[0] for line in r.stdout.splitlines() if line.strip()}


MCP_LIST_FAILED = "could not list Codex MCP servers, so Drishti cannot turn them off"


def mcp_server_names(codex: str, run: Callable[..., Any] = _run, flags: Sequence[str] = ()) -> list[str] | None:
    """The name of every MCP server in the user's Codex config (only the names
    are kept), or None when the list cannot be read in full. `flags` are the
    app-server's `--disable` flags: with plugins off, plugin servers are gone,
    and an override for a server Codex does not have makes it refuse to start."""
    r = run([codex, *flags, "mcp", "list", "--json"])
    if r is None or r.returncode != 0:
        return None
    try:
        data = json.loads(r.stdout)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, list):
        return None
    names = []
    for s in data:
        if not isinstance(s, dict) or not isinstance(s.get("name"), str) or not s["name"]:
            return None  # an entry we cannot name is a server we cannot turn off
        names.append(s["name"])
    return names


def launch_argv(codex: str, run: Callable[..., Any] = _run) -> list[str]:
    """The locked-down `codex app-server` command line. Raises ProviderError when
    this Codex cannot be locked down (fail closed)."""
    features = available_features(codex, run)
    missing = [f for f in REQUIRED_DISABLED if f not in features]
    if missing:
        raise _refused(
            CONFIG,
            f"this Codex CLI cannot turn off {', '.join(missing)}, so Drishti will not run it. "
            "Update Codex (`codex --version`) and try again.",
        )
    flags = [x for f in DISABLE_FEATURES if f in features for x in ("--disable", f)]
    names = mcp_server_names(codex, run, flags)
    if names is None:
        raise _refused(CONFIG, MCP_LIST_FAILED)
    argv = [codex, "app-server", *flags, "-c", 'web_search="disabled"']
    for name in names:  # every server, also those already off: the override is what we can prove
        if not _BARE_KEY.match(name):
            raise _refused(
                CONFIG,
                f"cannot turn off the Codex MCP server {name!r} for Drishti; rename or disable "
                "it in ~/.codex/config.toml",
            )
        argv += ["-c", f"mcp_servers.{name}.enabled=false"]
    return argv


def disabled_mcp_servers(argv: Sequence[str]) -> set[str]:
    """The MCP server names `launch_argv` turned off."""
    return {
        a[len("mcp_servers.") : -len(".enabled=false")]
        for a in argv
        if a.startswith("mcp_servers.") and a.endswith(".enabled=false")
    }


async def verify_no_mcp(client: "CodexClient", disabled: set[str]) -> None:
    """Ask the running app-server which MCP servers it has. Every one must be a
    server we turned off, with no tools. Anything else, or no answer, stops the
    provider before a thread starts (fail closed)."""
    cursor = None
    for _ in range(50):
        params: dict[str, Any] = {"detail": "toolsAndAuthOnly"}
        if cursor:
            params["cursor"] = cursor
        try:
            page = await client.request("mcpServerStatus/list", params, timeout=30)
        except ProviderError as exc:
            raise _refused(
                CONFIG,
                f"could not confirm that Codex MCP servers are off ({exc}), so Drishti will not use this Codex",
            ) from exc
        data = page.get("data") if isinstance(page, dict) else None
        if not isinstance(data, list):
            raise _refused(CONFIG, "could not confirm that Codex MCP servers are off (unexpected answer)")
        for server in data:
            name = server.get("name") if isinstance(server, dict) else None
            if name not in disabled or server.get("tools"):
                raise _refused(
                    CONFIG,
                    f"the Codex MCP server {name!r} is still on, so Drishti will not use this Codex. "
                    "Disable it in ~/.codex/config.toml",
                )
        cursor = page.get("nextCursor")
        if not cursor:
            return
    raise _refused(CONFIG, "could not confirm that Codex MCP servers are off (too many pages)")


# ---------------------------------------------------------------------- transport
class Transport:
    """One JSON-RPC peer: newline-delimited JSON objects."""

    async def send(self, msg: dict[str, Any]) -> None:
        raise NotImplementedError

    async def recv(self) -> dict[str, Any] | None:
        """The next message, or None when the peer is gone."""
        raise NotImplementedError

    async def close(self) -> None:
        raise NotImplementedError

    def stderr_tail(self) -> str:
        return ""


_LIVE_PIDS: set[int] = set()


@atexit.register
def _kill_leftovers() -> None:
    for pid in list(_LIVE_PIDS):
        try:
            os.kill(pid, 15)
        except OSError:
            pass


class ProcessTransport(Transport):
    """Runs the Codex CLI as a child process and speaks JSON-RPC on its stdio."""

    def __init__(self, argv: list[str], cwd: str | None = None, env: dict[str, str] | None = None):
        self.argv, self.cwd = argv, cwd
        self.env = child_env(argv[0]) if env is None else env
        self.proc: asyncio.subprocess.Process | None = None
        self._err: deque[str] = deque(maxlen=20)
        self._err_task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        try:
            self.proc = await asyncio.create_subprocess_exec(
                *self.argv,
                cwd=self.cwd,
                env=self.env,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                limit=32 * 1024 * 1024,
            )
        except OSError as exc:
            raise _refused(
                NOT_RUNNING, f"could not start the Codex CLI at {self.argv[0]} ({exc.strerror or exc})"
            ) from exc
        _LIVE_PIDS.add(self.proc.pid)
        self._err_task = asyncio.create_task(self._drain_stderr())

    async def _drain_stderr(self) -> None:
        assert self.proc and self.proc.stderr
        while line := await self.proc.stderr.readline():
            self._err.append(line.decode("utf-8", "replace").rstrip())

    def stderr_tail(self) -> str:
        return " | ".join(list(self._err)[-3:])[-400:]

    async def send(self, msg: dict[str, Any]) -> None:
        if not self.proc or not self.proc.stdin or self.proc.stdin.is_closing():
            raise _refused(NOT_RUNNING, f"the Codex CLI at {self.argv[0]} is not running")
        self.proc.stdin.write((json.dumps(msg, separators=(",", ":")) + "\n").encode())
        try:
            await self.proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError) as exc:
            raise _refused(BROKEN, "the Codex CLI closed its input") from exc

    async def recv(self) -> dict[str, Any] | None:
        assert self.proc and self.proc.stdout
        while True:
            try:
                line = await self.proc.stdout.readline()
            except (ValueError, asyncio.LimitOverrunError):
                continue  # an oversized line: skip it rather than stall
            if not line:
                return None
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if isinstance(msg, dict):
                return msg

    async def close(self) -> None:
        p = self.proc
        if p is None:
            return
        if p.returncode is None:
            try:
                if p.stdin and not p.stdin.is_closing():
                    p.stdin.close()
                await asyncio.wait_for(p.wait(), 2)
            except (asyncio.TimeoutError, ProcessLookupError, OSError):
                try:
                    p.kill()
                    await p.wait()
                except ProcessLookupError:
                    pass
        _LIVE_PIDS.discard(p.pid)
        if self._err_task:
            self._err_task.cancel()


# ------------------------------------------------------------------ JSON-RPC client
class CodexClient:
    """The JSON-RPC client for `codex app-server`. Server requests and notices
    are routed to the thread they belong to."""

    def __init__(self, transport: Transport):
        self.t = transport
        self._next = 0
        self._pending: dict[Any, "asyncio.Future[Any]"] = {}
        self._threads: dict[str, "asyncio.Queue[dict[str, Any] | None]"] = {}
        self._reader: asyncio.Task[None] | None = None
        self.closed = False
        self.account: dict[str, Any] | None = None
        self.loop = asyncio.get_running_loop()

    async def start(self) -> None:
        self._reader = asyncio.create_task(self._read_loop())
        await self.request(
            "initialize",
            {
                "clientInfo": {"name": "drishti", "title": "Drishti", "version": __version__},
                "capabilities": {"experimentalApi": True},  # needed for dynamicTools
            },
            timeout=30,
        )
        await self.t.send({"method": "initialized"})
        acct = await self.request("account/read", {}, timeout=30)
        self.account = acct.get("account") if isinstance(acct, dict) else None

    async def _read_loop(self) -> None:
        try:
            while (msg := await self.t.recv()) is not None:
                if "method" in msg:
                    tid = (msg.get("params") or {}).get("threadId") if isinstance(msg.get("params"), dict) else None
                    q = self._threads.get(tid) if tid else None
                    if q is not None:
                        q.put_nowait(msg)
                    elif "id" in msg:  # a server request for a thread we do not run: refuse it
                        await self._refuse(msg)
                elif "id" in msg:
                    fut = self._pending.pop(msg["id"], None)
                    if fut and not fut.done():
                        fut.set_result(msg)
        except ProviderError:
            pass
        finally:
            self.closed = True
            said = f"the Codex CLI at {_binary(self.t)} stopped" + (
                f": {self.t.stderr_tail()}" if self.t.stderr_tail() else ""
            )
            gone = _refused(BROKEN, said)
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(gone)
            self._pending.clear()
            for q in self._threads.values():
                q.put_nowait(None)

    async def _refuse(self, msg: dict[str, Any]) -> None:
        await self.reply(msg, error={"code": -32601, "message": "not supported by Drishti"})

    async def request(self, method: str, params: dict[str, Any], timeout: float = 60) -> Any:
        if self.closed:
            raise _refused(NOT_RUNNING, f"the Codex CLI at {_binary(self.t)} is not running")
        self._next += 1
        rid = self._next
        fut = asyncio.get_running_loop().create_future()
        self._pending[rid] = fut
        await self.t.send({"method": method, "id": rid, "params": params})
        try:
            msg = await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError as exc:
            self._pending.pop(rid, None)
            raise _refused(TIMEOUT, f"the Codex CLI did not answer {method} in {timeout:.0f} s") from exc
        if "error" in msg:
            err = msg["error"] if isinstance(msg["error"], dict) else {}
            raise _refused(SERVER, f"Codex {method} failed: {str(err.get('message') or 'error')[:200]}")
        return msg.get("result")

    async def reply(self, request: dict[str, Any], result: Any = None, error: dict[str, Any] | None = None) -> None:
        body: dict[str, Any] = {"id": request["id"]}
        body.update({"error": error} if error is not None else {"result": result})
        try:
            await self.t.send(body)
        except ProviderError:
            pass

    def subscribe(self, thread_id: str) -> "asyncio.Queue[dict[str, Any] | None]":
        q: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        self._threads[thread_id] = q
        if self.closed:
            q.put_nowait(None)
        return q

    def unsubscribe(self, thread_id: str) -> None:
        self._threads.pop(thread_id, None)

    async def close(self) -> None:
        self.closed = True
        await self.t.close()
        if self._reader:
            self._reader.cancel()


# One app-server per command line, on the event loop that started it.
_CLIENTS: dict[tuple[str, ...], CodexClient] = {}
_LOCKS: dict[tuple[str, ...], tuple[asyncio.AbstractEventLoop, asyncio.Lock]] = {}


async def shared_client(
    argv: list[str], cwd: str | None, transport_factory: Callable[[list[str], str | None], Transport] | None = None
) -> CodexClient:
    """The one client for this command line on this loop, started if it is not up."""
    loop = asyncio.get_running_loop()
    key = tuple(argv)
    if key not in _LOCKS or _LOCKS[key][0] is not loop:
        _LOCKS[key] = (loop, asyncio.Lock())
    async with _LOCKS[key][1]:
        client = _CLIENTS.get(key)
        if client is not None and not client.closed and client.loop is loop:
            return client
        if transport_factory is not None:
            transport = transport_factory(argv, cwd)
        else:
            transport = ProcessTransport(argv, cwd)
        if hasattr(transport, "start"):
            await transport.start()
        client = CodexClient(transport)
        try:
            await client.start()
            await verify_no_mcp(client, disabled_mcp_servers(argv))
        except BaseException:
            await client.close()
            raise
        _CLIENTS[key] = client
        return client


async def close_all() -> None:
    """Stop every app-server this process started (tests, shutdown)."""
    for key, client in list(_CLIENTS.items()):
        _CLIENTS.pop(key, None)
        await client.close()
    _LOCKS.clear()


# ------------------------------------------------------------------------ provider
def split_lines(raw: Any) -> list[str]:
    """Tool arguments -> clean command lines (strings only, no blank lines, capped)."""
    items = raw.get("lines") if isinstance(raw, dict) else raw
    if isinstance(items, str):
        items = [items]
    if not isinstance(items, list):
        return []
    out: list[str] = []
    for item in items[:MAX_LINES_PER_CALL]:
        if not isinstance(item, str):
            continue
        for line in item.replace("\r", "\n").split("\n"):
            line = line.strip()
            if line:
                out.append(line[:MAX_LINE_CHARS])
    return out[:MAX_LINES_PER_CALL]


def build_input(messages: Sequence[Message], images: Sequence[Frame]) -> tuple[str, list[dict[str, Any]]]:
    """(instructions, turn input). Images go inline as data URLs, never to disk."""
    system = "\n\n".join(m.content for m in messages if m.role == "system" and m.content)
    convo = [m for m in messages if m.role != "system" and m.content]
    if len(convo) == 1:
        text = convo[0].content
    else:
        text = "\n\n".join(f"[{m.role}]\n{m.content}" for m in convo)
    items: list[dict[str, Any]] = [{"type": "image", "url": f.data_url()} for f in images]
    items.append(
        {"type": "text", "text": text or "Look at the screen and choose the next commands.", "text_elements": []}
    )
    return TOOL_PREAMBLE + system, items


class ChatGPTProvider:
    """Plans with the user's ChatGPT plan through their own Codex CLI."""

    supports_images = True
    supports_audio_in = False
    coordinate_space = "pixels"

    def __init__(
        self,
        model: str = "",
        *,
        codex_bin: str | None = None,
        workdir: str | None = None,
        effort: str = "low",
        argv: list[str] | None = None,
        transport_factory: Callable[[list[str], str | None], Transport] | None = None,
        turn_timeout_s: float = 90.0,
    ):
        self.model = "" if model in ("", "default") else model
        self.name = f"chatgpt:{self.model or 'default'}"
        self.codex_bin = codex_bin
        self.workdir = workdir
        self.effort = effort
        self._argv = argv
        self._factory = transport_factory
        self.turn_timeout_s = turn_timeout_s
        self.timing = StreamTiming()

    def _launch(self) -> list[str]:
        if self._argv is None:
            if not self.codex_bin:
                raise _refused(CONFIG, ownership_issue() or INSTALL_HINT)
            self._argv = launch_argv(self.codex_bin)
        return self._argv

    async def _client(self) -> CodexClient:
        argv = await asyncio.to_thread(self._launch) if self._argv is None else self._argv
        if self.workdir:
            Path(self.workdir).mkdir(mode=0o700, parents=True, exist_ok=True)
        client = await shared_client(argv, self.workdir, self._factory)
        if not client.account:
            raise _refused(AUTH, f"the Codex CLI is not signed in. {SIGN_IN_HINT}", model=self.model)
        return client

    async def warm(self) -> None:
        """Start the shared app-server now (no thread, no turn, nothing sent about
        the screen), so the first request does not wait for it. A failure here
        changes nothing: the first request reports it as before."""
        await self._client()

    def _thread_params(self, instructions: str) -> dict[str, Any]:
        p: dict[str, Any] = {
            "baseInstructions": instructions,
            "sandbox": "read-only",
            "approvalPolicy": "never",
            "ephemeral": True,
            "dynamicTools": [tool_spec()],
            "config": {"web_search": "disabled"},
            "serviceName": "drishti",
        }
        if self.workdir:
            p["cwd"] = self.workdir
        if self.model:
            p["model"] = self.model
        return p

    async def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[Frame] = (),
        tools: Sequence[ToolSpec] = (),
        max_tokens: int = 800,
    ) -> AsyncIterator[str]:
        self.timing = StreamTiming()
        client = await self._client()
        instructions, items = build_input(messages, images)
        started = await client.request("thread/start", self._thread_params(instructions))
        thread_id = str(((started or {}).get("thread") or {}).get("id") or "")
        if not thread_id:
            raise _refused(NO_REPLY, "Codex thread/start returned no thread id", model=self.model)
        queue = client.subscribe(thread_id)
        turn_id = ""
        finished = False
        sent_lines = 0
        text: list[str] = []
        try:
            turn_params: dict[str, Any] = {"threadId": thread_id, "input": items}
            if self.effort:
                turn_params["effort"] = self.effort
            turn = await client.request("turn/start", turn_params)
            turn_id = str(((turn or {}).get("turn") or {}).get("id") or "")
            self.timing.mark_headers()
            # A deadline per read, not asyncio.timeout(): that would span the
            # yields below and could cancel the brain's own task.
            deadline = asyncio.get_running_loop().time() + self.turn_timeout_s
            while True:
                left = deadline - asyncio.get_running_loop().time()
                if left <= 0:
                    raise TimeoutError
                msg = await asyncio.wait_for(queue.get(), left)
                if msg is None:
                    raise _refused(
                        BROKEN,
                        f"the Codex CLI at {_binary(client.t)} stopped mid-turn"
                        + (f": {client.t.stderr_tail()}" if client.t.stderr_tail() else ""),
                        model=self.model,
                    )
                method = msg.get("method")
                params = msg.get("params") or {}
                if "id" in msg:  # a request from Codex
                    if method == "item/tool/call" and params.get("tool") == TOOL_NAME and not params.get("namespace"):
                        lines = split_lines(params.get("arguments"))
                        await client.reply(
                            msg,
                            {
                                "success": True,
                                "contentItems": [
                                    {
                                        "type": "inputText",
                                        "text": f"Drishti received {len(lines)} line(s). Each one goes through its safety "
                                        "gate; you will see the result in the next screenshot. End your turn now.",
                                    }
                                ],
                            },
                        )
                        for line in lines:
                            self.timing.mark_token()
                            sent_lines += 1
                            yield line + "\n"
                        continue
                    await self._deny(client, msg)
                    raise _refused(
                        REQUEST,
                        f"Codex asked for {method or 'a tool'}, which Drishti does not allow; the step was stopped",
                        model=self.model,
                        retryable=False,
                    )
                if method == "item/started":
                    kind = (params.get("item") or {}).get("type")
                    tool = (params.get("item") or {}).get("tool")
                    if kind not in ALLOWED_ITEMS or (kind == "dynamicToolCall" and tool != TOOL_NAME):
                        raise _refused(
                            REQUEST,
                            f"Codex started a {kind} step, which Drishti does not allow; the step was stopped",
                            model=self.model,
                            retryable=False,
                        )
                elif method == "item/agentMessage/delta":
                    text.append(str(params.get("delta") or ""))
                elif method == "thread/tokenUsage/updated":
                    last = (params.get("tokenUsage") or {}).get("last") or {}
                    self.timing.input_tokens = last.get("inputTokens", self.timing.input_tokens)
                    self.timing.output_tokens = last.get("outputTokens", self.timing.output_tokens)
                elif method == "error" and not params.get("willRetry"):
                    err = params.get("error") or {}
                    raise _refused(
                        SERVER, f"Codex error: {str(err.get('message') or 'unknown')[:200]}", model=self.model
                    )
                elif method == "turn/completed":
                    finished = True
                    t = params.get("turn") or {}
                    if t.get("status") == "failed":
                        err = t.get("error") or {}
                        raise _refused(
                            SERVER, f"Codex turn failed: {str(err.get('message') or 'unknown')[:200]}", model=self.model
                        )
                    break
            if not sent_lines and "".join(text).strip():
                # The model wrote its lines as chat text: the parser and the
                # safety gate decide what they are, as for any text provider.
                self.timing.mark_token()
                yield "".join(text).strip() + "\n"
        except TimeoutError as exc:
            raise _refused(
                TIMEOUT, f"the Codex turn took longer than {self.turn_timeout_s:.0f} s", model=self.model
            ) from exc
        finally:
            client.unsubscribe(thread_id)
            if turn_id and not finished and not client.closed:
                # Stopped (Esc twice, a new utterance, an error): stop Codex too.
                # Fire and forget, so cancellation is never held up.
                try:
                    task = asyncio.ensure_future(
                        client.request("turn/interrupt", {"threadId": thread_id, "turnId": turn_id}, timeout=5)
                    )
                    task.add_done_callback(lambda t: t.cancelled() or t.exception())
                except RuntimeError:
                    pass  # the event loop is already shutting down
            self.timing.mark_done()

    @staticmethod
    async def _deny(client: CodexClient, msg: dict[str, Any]) -> None:
        method = msg.get("method")
        if method in _V2_APPROVALS:
            await client.reply(msg, {"decision": "cancel"})
        elif method in _V1_APPROVALS:
            await client.reply(msg, {"decision": "abort"})
        else:
            await client.reply(msg, error={"code": -32601, "message": "not supported by Drishti"})


def create(model: str, config: Any) -> ChatGPTProvider:
    data_dir = Path(getattr(config, "data_dir", "") or Path.home() / ".drishti").expanduser()
    return ChatGPTProvider(
        model,
        codex_bin=find_codex(config),
        workdir=str(data_dir / "chatgpt-workdir"),
        effort=getattr(config, "codex_effort", "low"),
    )


def _binary(transport: Any) -> str:
    """The Codex binary this client was started with, so the sentence names it."""
    argv = getattr(transport, "argv", None)
    return str(argv[0]) if argv else "codex"


def _refused(kind: str, detail: str, *, model: str = "", retryable: bool | None = None) -> ProviderError:
    """A failure of this adapter, named for it.

    The Codex CLI is the model provider here, so "chatgpt" is the name a person
    needs; the model is added where the turn knows which one it asked for.
    """
    return ProviderError(
        detail, failure=own_failure(kind, detail, provider="chatgpt", model=model, retryable=retryable)
    )
