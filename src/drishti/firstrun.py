"""Getting a fresh Windows machine from installed to usable.

Every piece the client needs has one of three answers: it is here, we can install
it, or he has to do something by hand. This module says which, in that order, so
the first run is a list of steps rather than a hunt through a README.

The installer is injected, so the decision logic is tested on a machine where
nothing can be installed.
"""

from __future__ import annotations

import shlex
import subprocess
import sys
from dataclasses import dataclass
from typing import Callable

from .readiness import Piece, pieces

Argv = tuple[str, ...]
Installer = Callable[[Argv], tuple[bool, str]]


@dataclass(frozen=True)
class Task:
    """One thing standing between this machine and a working client."""

    name: str
    kind: str  # "install" | "manual"
    command: str
    why: str
    argv: Argv = ()

    def line(self) -> str:
        return f"[{self.kind}] {self.name}: {self.command}" + (f"  ({self.why})" if self.why else "")


# The packages behind the two extras, so an installed copy can be given the one it is
# missing. `pip install -e .[voice]` is right in a checkout and wrong everywhere else:
# an installed copy has no `.` to install from, so the first-run line told a person who
# had installed the tarball to run a command that could only fail.
EXTRA_PACKAGES = {
    "voice": ("sounddevice==0.5.6",),
    "uia": ("uiautomation==2.0.29",),
}


def _installed() -> bool:
    """Whether this package is installed (site-packages) rather than run from a checkout."""
    try:
        import drishti

        return "site-packages" in str(drishti.__file__) or "dist-packages" in str(drishti.__file__)
    except Exception:
        return False


def _pip_argv(extra: str) -> Argv:
    if _installed():
        return (sys.executable, "-m", "pip", "install", *EXTRA_PACKAGES[extra])
    return (sys.executable, "-m", "pip", "install", "-e", f".[{extra}]")


def _pip_extra(name: str, extra: str, why: str) -> Task:
    argv = _pip_argv(extra)
    command = subprocess.list2cmdline(argv) if sys.platform == "win32" else shlex.join(argv)
    return Task(name, "install", command, why, argv)


def tasks(found: list[Piece] | None = None) -> list[Task]:
    """What is missing, and how to get it."""
    gaps = [piece for piece in (found if found is not None else pieces()) if not piece.ok]
    out: list[Task] = []
    for piece in gaps:
        detail = piece.detail
        if "sounddevice" in detail:
            out.append(_pip_extra(piece.name, "voice", "live microphone input"))
        elif "uiautomation" in detail:
            out.append(_pip_extra(piece.name, "uia", "reading native windows"))
        elif "faster-whisper" in detail or "recogniser" in detail:
            out.append(Task(piece.name, "manual", "install faster-whisper, or set a command backend", "speech recognition"))
        elif "apt install" in detail:
            # A system package is not something pip can install, and pretending
            # otherwise sends the person to the wrong tool. The command in the detail
            # is the one that fixes it.
            command = "sudo " + detail[detail.index("apt install") : detail.index(")", detail.index("apt install"))]
            out.append(Task(piece.name, "manual", command, "a package this desktop needs"))
        elif "Windows" in detail:
            out.append(Task(piece.name, "manual", "run this on Windows", "the Windows APIs do not exist here"))
        elif "does not open" in detail:
            # A part of the voice loop this build does not open on this desktop yet.
            # Saying "install this" would be a promise nothing can keep.
            out.append(Task(piece.name, "manual", "nothing to install: this build does not open it here yet", ""))
        else:
            out.append(Task(piece.name, "manual", detail, ""))
    return out


def default_installer(argv: Argv) -> tuple[bool, str]:
    """Run one install command and report what happened."""
    if not isinstance(argv, tuple) or argv not in (_pip_argv("voice"), _pip_argv("uia")):
        return (False, "installer needs one of its built-in argument vectors")
    try:
        finished = subprocess.run(argv, shell=False, capture_output=True, text=True, timeout=900)
    except Exception as exc:
        return (False, f"{type(exc).__name__}: {exc}")
    if finished.returncode != 0:
        tail = (finished.stderr or finished.stdout or "").strip().splitlines()[-1:]
        return (False, tail[0] if tail else f"exit {finished.returncode}")
    return (True, "installed")


def run(*, fix: bool = False, installer: Installer | None = None) -> dict[str, object]:
    """Check every piece, optionally installing the ones we can install."""
    before = pieces()
    todo = tasks(before)
    installed: list[tuple[str, bool, str]] = []
    if fix:
        install = installer or default_installer
        seen: set[str] = set()
        for task in todo:
            if task.kind != "install" or task.command in seen:
                continue
            seen.add(task.command)
            ok, detail = install(task.argv)
            installed.append((task.command, ok, detail))
    after = pieces()
    return {
        "ready": all(piece.ok for piece in after),
        "before": [piece.line() for piece in before],
        "after": [piece.line() for piece in after],
        "tasks": [task.line() for task in todo],
        "installed": installed,
        "remaining": [task.line() for task in tasks(after)],
    }


def report(result: dict[str, object]) -> str:
    """The text a user reads: what is here, what was installed, what is left."""
    lines: list[str] = []
    raw_after = result["after"]
    after: list[str] = [str(line) for line in raw_after] if isinstance(raw_after, list) else []
    lines.extend(after)
    raw_installed = result["installed"]
    installed: list[tuple[str, bool, str]] = list(raw_installed) if isinstance(raw_installed, list) else []
    if installed:
        lines.append("")
        lines.append("installed:")
        for command, ok, detail in installed:
            lines.append(f"  {'ok  ' if ok else 'FAIL'} {command} ({detail})")
    raw_remaining = result["remaining"]
    remaining: list[str] = [str(line) for line in raw_remaining] if isinstance(raw_remaining, list) else []
    if remaining:
        lines.append("")
        lines.append("still needed:")
        lines.extend(f"  {line}" for line in remaining)
    elif result["ready"]:
        lines.append("")
        lines.append("every piece is here: drishti live --listen should start the loop")
    return "\n".join(lines)
