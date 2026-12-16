"""Every module imports, and every subcommand starts.

Two dead packages reached main tonight the same way: an import pointing at a vendored
module that had already been ported out (`vendored.mcp` asked for `..server`, and
`vendored.live.resolve` asked `..providers.base` for `Message`). Nothing imported them,
so nothing failed, and the suite stayed green while `drishti mcp` and every path into
live mode raised ImportError on the first use.

This walks the trees instead of trusting that something happens to import each file.
"""

from __future__ import annotations

import importlib
import os
import pkgutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"


def modules_under(package_dir: Path, package: str) -> list[str]:
    """Every importable module in a source tree, by its dotted name."""
    found: list[str] = []
    for module in pkgutil.walk_packages([str(package_dir)], prefix=f"{package}."):
        found.append(module.name)
    return found


def test_every_module_under_src_imports() -> None:
    names: list[str] = []
    for tree in ("drishti", "vendored"):
        base = SRC / tree
        if base.exists():
            names.extend(modules_under(base, tree))
    assert names, "no modules found: the walk is looking in the wrong place"

    # Modules that can only work on Windows are named here, with the reason, so a
    # genuine ImportError on this platform is never excused by a platform accident.
    # The list stays short on purpose: it is asserted below, and a guard that only
    # works on the platform it was written on gets ignored within a week.
    windows_only = {"drishti.capture.displays_win"}

    broken: list[str] = []
    skipped: list[str] = []
    for name in sorted(names):
        try:
            importlib.import_module(name)
        except Exception as exc:
            if name in windows_only and sys.platform != "win32":
                skipped.append(f"{name}: needs Windows ({type(exc).__name__})")
                continue
            broken.append(f"{name}: {type(exc).__name__}: {exc}")
    assert len(windows_only) <= 3, f"the Windows-only allowance is growing: {sorted(windows_only)}"
    assert not broken, "modules that do not import:\n" + "\n".join(broken)
    print(f"{len(names)} modules imported, {len(skipped)} skipped as Windows-only")


def cli_env() -> dict[str, str]:
    """A clean environment, except where a stripped one breaks Windows.

    On POSIX the point is that PATH and HOME are ours and nothing leaks in from an
    installed package. On Windows a subprocess with no SystemRoot, SystemDrive,
    WINDIR or System32 on PATH cannot load the Winsock provider, and
    `python -m drishti --help` dies with "WinError 10106, the requested service
    provider could not be loaded" before it imports anything of ours.
    """
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC)
    env["PYTHONHASHSEED"] = "0"
    if os.name == "nt":
        return env
    env["PATH"] = "/usr/bin:/bin"
    env["HOME"] = "/tmp"
    return env


def run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "drishti", *args],
        capture_output=True,
        text=True,
        cwd=str(ROOT),
        timeout=120,
        env=cli_env(),
    )


def subcommands() -> list[str]:
    listing = run_cli("--help")
    assert listing.returncode == 0, listing.stderr
    # The usage line wraps the choices in braces: read them from there.
    line = next(line for line in listing.stdout.splitlines() if "{" in line)
    inside = line[line.index("{") + 1 : line.index("}")]
    return [name.strip() for name in inside.split(",") if name.strip()]


def test_every_subcommand_starts_and_prints_its_help() -> None:
    names = subcommands()
    assert len(names) > 10, names
    broken: list[str] = []
    for name in names:
        result = run_cli(name, "--help")
        if result.returncode != 0:
            broken.append(f"{name}: exit {result.returncode}: {(result.stderr or result.stdout)[-300:]}")
    assert not broken, "subcommands that cannot start:\n" + "\n".join(broken)
