"""Where a click actually lands, measured through the real path.

A model writes `click 122 82` after looking at a frame. This file follows those
two numbers from the frame the model was shown, through the parser, the engine
and the wire, to the line the client is handed, and asserts the numbers that
arrive are the numbers the model wrote. The fixture in the benchmark hit-tests
the same numbers, so a number that changes here is a click that lands somewhere
else on a real screen.
"""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from drishti.client.lines import parse as client_parse
from drishti.engine.commands import parse_line

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
LISTENING = re.compile(r"ws://127\.0\.0\.1:(\d+)/v1/session")


def start(tmp_path: Path, plan_text: str) -> tuple[subprocess.Popen[bytes], Path, Any]:
    log = tmp_path / "brain.log"
    plan = tmp_path / "plan.txt"
    plan.write_text(plan_text, encoding="utf-8")
    env = dict(os.environ)
    env["DRISHTI_ENGINE"] = "ours"
    env["DRISHTI_ARTIFACTS"] = str(tmp_path / "out")
    env["DRISHTI_FAKE_SCRIPT_FILE"] = str(plan)
    path = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(SRC) + (os.pathsep + path if path else "")
    handle = log.open("wb")
    proc = subprocess.Popen(
        [sys.executable, "-m", "drishti", "serve", "--port", "0", "--provider", "fake:"],
        cwd=str(ROOT),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=handle,
        stderr=subprocess.STDOUT,
    )
    return proc, log, handle


def url_from(log: Path, seconds: float = 45.0) -> str | None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
        found = LISTENING.search(text)
        if found:
            return f"ws://127.0.0.1:{found.group(1)}/v1/session"
        time.sleep(0.1)
    return None


def drive(url: str, utterance: str, seconds: float = 30.0, size: tuple[int, int] = (640, 360)) -> Any:
    from drishti.harness import Harness

    async def run() -> Any:
        harness = Harness(url, mode="background", platform="windows", target_app="Notepad", size=size)
        await harness.open()
        try:
            await harness.frame()
            await harness.say(utterance)
            await harness.pump(
                seconds=seconds,
                stop_when=lambda r: bool(r.tasks) and r.tasks[-1].get("state") in ("done", "stopped", "failed"),
            )
        finally:
            await harness.close()
        return harness.result

    return asyncio.run(run())


def lines_sent(result: Any) -> list[str]:
    return [str(command.get("line", "")) for command in result.commands]


def run_plan(tmp_path: Path, plan_text: str, utterance: str, size: tuple[int, int] = (640, 360)) -> Any:
    proc, log, handle = start(tmp_path, plan_text)
    try:
        url = url_from(log)
        assert url is not None, log.read_text(encoding="utf-8", errors="replace")[-2000:]
        return drive(url, utterance, size=size)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
        handle.close()


def test_the_numbers_a_model_writes_are_the_numbers_the_client_is_given(tmp_path: Path) -> None:
    """Frame 640x360, the model says 122 82, the client is handed 122 82."""
    result = run_plan(tmp_path, 'click 122 82\ndone "clicked the switch"\n', "turn the switch on")
    sent = lines_sent(result)
    assert sent == ["click 122 82"], sent
    assert [str(t.get("state")) for t in result.tasks][-1] == "done", result.tasks


def test_a_named_control_does_not_change_where_the_click_lands(tmp_path: Path) -> None:
    """`click 607 578 "Cancel"` is accepted and lands at 607 578."""
    # A dialog-sized screen: 607 578 is inside it, which is where the model saw Cancel.
    result = run_plan(
        tmp_path, 'click 607 578 "Cancel"\ndone "cancelled"\n', "cancel the dialog", size=(1280, 720)
    )
    sent = lines_sent(result)
    assert sent == ['click 607 578 "Cancel"'], sent
    # What the client makes of that line is what it posts: the label changes nothing.
    line = client_parse(sent[0])
    assert (line.args["x"], line.args["y"]) == (607, 578), line.args


def test_the_parser_keeps_the_numbers_a_label_sits_beside() -> None:
    for raw in ('click 607 578 "Cancel"', 'click 607 578 "Save As"', "click 607 578"):
        parsed = parse_line(raw)
        assert getattr(parsed, "args", {}).get("x") == 607, (raw, parsed)
        assert parsed.args["y"] == 578, (raw, parsed)
        assert parsed.args["button"] == "left", (raw, parsed)


def test_an_unquoted_unknown_option_is_still_refused() -> None:
    """A label is a hint; a word we do not know is a mistake the model should fix."""
    parsed = parse_line("click 607 578 sideways")
    assert not hasattr(parsed, "args"), parsed
    assert "unknown click option" in str(getattr(parsed, "reason", parsed))


def test_a_downscaled_frame_is_not_converted_back_before_the_click() -> None:
    """A known gap, pinned with numbers rather than fixed.

    The frame the model is shown is capped at max_edge (1280), so a 1920x1080 screen
    reaches the model as 1280x720 and every coordinate it writes is in that smaller
    space. The click path hands those numbers to Windows as screen pixels, with no
    conversion anywhere between, so a click aimed at the centre of the frame lands at
    the centre of a 1280x720 box inside a 1920x1080 screen: 320 px left and 180 px
    high of where the model meant.

    This is not the aiming miss that was measured on the fixture (the fixture frame is
    640x360, under the cap, so no downscale happens there). It is the same class of
    error waiting on any real screen wider or taller than 1280, which is why it is
    written down here instead of being fixed in a hurry.
    """
    from PIL import Image

    from drishti.act.windows import normalize_absolute
    from vendored.capture.gate import downscale

    frame = downscale(Image.new("RGB", (1920, 1080)), 1280)
    assert frame.size == (1280, 720)

    # The centre of the frame, and where that point is on the real screen.
    frame_point = (frame.width // 2, frame.height // 2)
    screen_point = (frame_point[0] * 1920 // frame.width, frame_point[1] * 1080 // frame.height)
    assert frame_point == (640, 360)
    assert screen_point == (960, 540)

    # What the executor does with the model's numbers: it treats them as screen pixels.
    landed = normalize_absolute(*frame_point, 0, 0, 1920, 1080)
    meant = normalize_absolute(*screen_point, 0, 0, 1920, 1080)
    assert landed != meant, "if these ever match, the click path started scaling"
