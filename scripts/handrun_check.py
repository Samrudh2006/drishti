"""What has to be true before a person can say a sentence and watch it click.

Run this before the hand-run, on the machine that will do the hand-run, and again
on a Linux box in CI. It answers three questions and no more:

* Is the configuration complete - the keys the configured model and the configured
  speech recogniser need, the data directory, the engine switches.
* Are the pieces that only exist on Windows present on this machine - the
  accessibility tree, the keyboard hook, screen capture, the pill, the client
  binary - or is this box simply not the one that can answer.
* Which of those two lists is which, in one line, so nobody has to guess whether
  a green run here means the product works.

A check that cannot be made on this machine is reported as ASSUMED, never as
passing. That is the whole point: on Linux the Windows half is assumed, and the
line at the end says so.
"""

from __future__ import annotations

import os
import shutil
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

PROVED = "proved"
ASSUMED = "assumed"
MISSING = "missing"


@dataclass(frozen=True)
class Check:
    name: str
    state: str
    detail: str

    def line(self) -> str:
        mark = {PROVED: "ok  ", ASSUMED: "?   ", MISSING: "MISS"}[self.state]
        return f"{mark} {self.name}: {self.detail}"


def config_checks(env: dict[str, str] | None = None) -> list[Check]:
    """The settings the hand-run needs, from the same config the product reads."""
    from drishti.config import Config, split_spec

    environ = dict(os.environ if env is None else env)
    config = Config()
    found: list[Check] = []

    provider = split_spec(config.provider)[0]
    key_envs = (config.key_envs.get(provider) or []) + list(config.key_envs.get("openrouter", []))
    if any(environ.get(name) for name in key_envs):
        found.append(Check("model key", PROVED, f"set for {provider}"))
    else:
        found.append(Check("model key", MISSING, f"none of {', '.join(key_envs) or 'the vendor env vars'} is set"))

    stt_vendor = split_spec(config.stt)[0]
    stt_envs = config.key_envs.get(stt_vendor) or []
    if not stt_envs or any(environ.get(name) for name in stt_envs):
        found.append(Check("speech key", PROVED, f"{stt_vendor} needs no key, or has one"))
    else:
        found.append(Check("speech key", MISSING, f"none of {', '.join(stt_envs)} is set; voice cannot run without it"))

    data_dir = Path(config.data_dir)
    parent = data_dir if data_dir.exists() else data_dir.parent
    if parent.exists() and os.access(parent, os.W_OK):
        found.append(Check("data directory", PROVED, str(data_dir)))
    else:
        found.append(Check("data directory", MISSING, f"{data_dir} is not writable"))

    engine = environ.get("DRISHTI_ENGINE", "")
    found.append(
        Check(
            "engine switch",
            PROVED,
            f"DRISHTI_ENGINE={engine}" if engine else "DRISHTI_ENGINE unset: our engine runs",
        )
    )
    return found


def piece_checks() -> list[Check]:
    """The pieces the live loop needs, as the product's own readiness reports them."""
    from drishti import readiness

    found: list[Check] = []
    for piece in readiness.pieces():
        state = PROVED if piece.ok else (MISSING if sys.platform == "win32" else ASSUMED)
        detail = piece.detail if piece.ok or sys.platform == "win32" else "only a Windows machine can answer this"
        found.append(Check(piece.name, state, detail))
    return found


def display_checks() -> list[Check]:
    """The screen the run happens on: one display, a scaling the product can map."""
    found: list[Check] = []
    if sys.platform != "win32":
        found.append(Check("display scaling", ASSUMED, "only a Windows machine can answer this"))
        return found
    try:
        import ctypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)  # type: ignore[attr-defined]
        width = int(user32.GetSystemMetrics(0))
        height = int(user32.GetSystemMetrics(1))
        monitors = int(user32.GetSystemMetrics(80))  # SM_CMONITORS
    except Exception as exc:  # a machine that cannot answer is not a passing machine
        found.append(Check("display scaling", MISSING, f"could not read the display: {type(exc).__name__}: {exc}"))
        return found
    if monitors > 1:
        found.append(Check("display scaling", MISSING, f"{monitors} monitors: the first hand-run expects one"))
    elif width < 1024 or height < 600:
        found.append(Check("display scaling", MISSING, f"{width}x{height} is too small for the loop to see a window"))
    else:
        found.append(Check("display scaling", PROVED, f"{width}x{height}, {monitors} monitor"))
    return found


def client_checks() -> list[Check]:
    """The shipped Windows client, and the interpreter it talks to."""
    found: list[Check] = []
    binary = shutil.which("drishti-client")
    if binary:
        found.append(Check("client binary", PROVED, binary))
    else:
        found.append(
            Check(
                "client binary",
                MISSING if sys.platform == "win32" else ASSUMED,
                "drishti-client is not on PATH; install.bat installs it",
            )
        )
    return found


def run(env: dict[str, str] | None = None) -> tuple[list[Check], str]:
    """Every check, and the one line that says what a green run here means."""
    checks = config_checks(env) + piece_checks() + display_checks() + client_checks()
    missing = [check for check in checks if check.state == MISSING]
    assumed = [check for check in checks if check.state == ASSUMED]
    if missing:
        verdict = f"{len(missing)} thing(s) missing before a hand-run: {', '.join(c.name for c in missing)}"
    elif assumed:
        verdict = (
            f"the configuration is complete; {len(assumed)} piece(s) are assumed until a Windows machine runs this: "
            + ", ".join(check.name for check in assumed)
        )
    else:
        verdict = "every piece this hand-run needs is present on this machine"
    return checks, verdict


def exit_code(checks: Sequence[Check], *, ci: bool) -> int:
    """1 when something is missing that this machine cannot hand-run without.

    CI is not the machine the hand-run happens on, and no runner is ever ready for a
    hand-run: it has no keys, no microphone, no recogniser and no client binary on
    PATH, because the job that builds one is a different job. So `--ci` reports and
    does not fail. The list is the point of the check; the exit code is not.

    It used to forgive a missing key and nothing else, which made the six jobs that
    run this in windows-engine red on every single run since they were added, for a
    reason no change to the product could ever fix. A job that can never be green
    teaches everyone to read past red, and reading past red is what hid forty-four
    Windows failures the same day this was changed.
    """
    if ci:
        return 0
    return 1 if any(check.state == MISSING for check in checks) else 0


def main(argv: list[str] | None = None) -> int:
    """Print the checks. `--ci` reports and never fails; the default fails.

    No runner is ready for a hand-run - no keys, no microphone, no recogniser, no
    client binary - so a runner's exit code carries no information. On the machine a
    person runs this on, everything missing is fatal, which is the default.
    """
    import argparse

    parser = argparse.ArgumentParser(description="is this machine ready for the hand-run?")
    parser.add_argument(
        "--ci", action="store_true", help="report every check and exit 0: a runner is never ready for a hand-run"
    )
    args = parser.parse_args(argv)
    checks, verdict = run()
    for check in checks:
        print(check.line())
    print()
    print(verdict)
    return exit_code(checks, ci=args.ci)


if __name__ == "__main__":
    raise SystemExit(main())
