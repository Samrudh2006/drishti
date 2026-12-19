"""`--check-instruction` takes the picture it is given, instead of dropping it.

The argument used to be read by a normal run and dropped by a check, so a check on a
box with no capture sent no frames and the brain answered "no frames captured" - which
reads exactly like a broken capture. Both entry points build the same `Client`, and the
proof that they do is the plan: the picture here is 320x200, and the scripted demo model
writes its click at the centre of the picture it is handed when its canned point does
not fit. 640,360 does not fit in 320x200, so a plan that says 160,100 was made from
this file and from nothing else.

No display is needed: the picture is the screen.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
WIDTH, HEIGHT = 320, 200
CENTRE = (WIDTH // 2, HEIGHT // 2)


def _env(home: Path) -> dict[str, str]:
    env = dict(os.environ)
    env["DRISHTI_ENGINE"] = "ours"
    env["DRISHTI_HOME"] = str(home)
    env["DRISHTI_DATA_DIR"] = str(home / "data")
    # A person answers the screen question once; there is nobody here to answer it.
    env["DRISHTI_CONSENT"] = "yes"
    path = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(SRC) + (os.pathsep + path if path else "")
    (home / "data").mkdir(parents=True, exist_ok=True)
    return env


def test_a_check_plans_from_the_picture_it_was_given(tmp_path: Path) -> None:
    from PIL import Image

    from tests.brainport import ready_url

    picture = tmp_path / "screen.png"
    Image.new("RGB", (WIDTH, HEIGHT), (210, 210, 210)).save(picture)

    env = _env(tmp_path / "home")
    log = tmp_path / "brain.log"
    with log.open("wb") as handle:
        brain = subprocess.Popen(  # noqa: S603 - a fixed argv
            [sys.executable, "-m", "drishti", "serve", "--port", "0", "--provider", "demo:demo"],
            cwd=str(ROOT),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=handle,
            stderr=subprocess.STDOUT,
        )
        try:
            url = ready_url(log, 45.0)
            assert url is not None, log.read_text(encoding="utf-8", errors="replace")[-1500:]
            done = subprocess.run(  # noqa: S603 - a fixed argv
                [
                    sys.executable,
                    "-m",
                    "drishti.client",
                    "--url",
                    url,
                    "--mode",
                    "dry-run",
                    "--check-instruction",
                    "click the middle of the screen",
                    "--frames",
                    str(picture),
                ],
                cwd=str(ROOT),
                env=env,
                capture_output=True,
                text=True,
                timeout=120,
            )
        finally:
            brain.terminate()
            try:
                brain.wait(timeout=20)
            except subprocess.TimeoutExpired:
                brain.kill()

    brain_said = log.read_text(encoding="utf-8", errors="replace")
    assert "transcript:" in done.stdout, done.stdout[-2000:]
    assert f"line handed to the sink: verb=move line='move {CENTRE[0]} {CENTRE[1]}'" in brain_said, (
        f"the plan does not name the centre of the {WIDTH}x{HEIGHT} picture, so the check did not send it"
        f"\n{brain_said[-3000:]}"
    )
