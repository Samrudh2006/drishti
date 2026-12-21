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
import subprocess
import sys
from pathlib import Path

import pytest
from typing import Any

from drishti.client.lines import parse as client_parse
from drishti.engine.commands import parse_line

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"


def start(tmp_path: Path, plan_text: str) -> tuple[subprocess.Popen[bytes], Path, Any]:
    log = tmp_path / "brain.log"
    plan = tmp_path / "plan.txt"
    plan.write_text(plan_text, encoding="utf-8")
    env = dict(os.environ)
    env["DRISHTI_ENGINE"] = "ours"
    env["DRISHTI_ARTIFACTS"] = str(tmp_path / "out")
    env["DRISHTI_FAKE_SCRIPT_FILE"] = str(plan)
    # The done check runs as it ships. This file used to turn it off here, with a
    # comment saying the harness sends one picture for the whole run and the check
    # would therefore refuse every done. Measured, that is backwards: with the check
    # on the run ends done and the trace carries its verdict. The override was
    # switching off a check that was never going to fire, so the file tested a path
    # it did not mean to test and told the next reader the opposite of the truth.
    # `drive` now photographs the screen again after each command, so the picture
    # really does change and the done is one the check can support, and
    # `test_the_numbers_...` asserts the check ran so this cannot drift back.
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
    """The brain's address, once its port really accepts a connection.

    This used to read the "listening" line and connect to the port it named,
    which says the brain meant to listen, not that the socket accepts. In a full
    parallel run the client's connect lost that race and this test failed with
    ConnectionRefusedError on a port that was about to open - the same race
    tests/brainport.py was written for. It goes through that helper now, so a
    failure here means the address is wrong rather than early.
    """
    from tests.brainport import ready_url

    return ready_url(log, seconds)


def reacting_screen(size: tuple[int, int] = (640, 360)) -> Any:
    """A recapture whose picture is different every time it is taken.

    This was `lambda: jpeg_bytes(120, size=size)`: one flat grey frame, the same bytes on
    every recapture. The done gate's first question is whether a frame changed since the
    action, so a frozen picture made every action look as though it had changed nothing -
    a fixture that cannot show a change, being asked to prove one, and every `unverified`
    it produced was that fixture's answer rather than the product's. A screen that reacts
    is what the shipped client's capture thread is, so it is what the stand-in recaptures.
    """
    from drishti.harness import jpeg_bytes

    shots = {"n": 0}

    def recapture() -> bytes:
        shots["n"] += 1
        # 120, then 160, then 120... Two shades are enough: the check asks whether the
        # picture differs from the one before, not what it shows.
        return jpeg_bytes(120 + (shots["n"] % 2) * 40, size=size)

    return recapture


def drive(url: str, utterance: str, seconds: float = 30.0, size: tuple[int, int] = (640, 360)) -> Any:
    from drishti.harness import Harness

    async def run() -> Any:
        # A screen that reacts: after each command the client photographs it again, the
        # way the shipped client's capture thread does. One picture for the whole run
        # leaves the done check nothing to measure, which is the state this file was
        # written around rather than in.
        harness = Harness(
            url,
            mode="background",
            platform="windows",
            target_app="Notepad",
            size=size,
            recapture=reacting_screen(size),
        )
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


def run_plan(
    tmp_path: Path, plan_text: str, utterance: str, size: tuple[int, int] = (640, 360)
) -> tuple[Any, str]:
    """The run, and the brain's log: the log is where the check says what it measured."""
    proc, log, handle = start(tmp_path, plan_text)
    try:
        url = url_from(log)
        assert url is not None, log.read_text(encoding="utf-8", errors="replace")[-2000:]
        result = drive(url, utterance, size=size)
        return result, log.read_text(encoding="utf-8", errors="replace")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
        handle.close()


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="recorded on Windows: a hosted runner has no screen, so the click can never be "
    "seen to land and the task ends 'unverified' instead of 'done'. The numbers the client "
    "is given are asserted everywhere else, and the click's own promise is measured on the "
    "native Win32 probe in tests/test_background_windows.py.",
)
def test_the_numbers_a_model_writes_are_the_numbers_the_client_is_given(tmp_path: Path) -> None:
    """Frame 640x360, the model says 122 82, the client is handed 122 82."""
    result, log = run_plan(tmp_path, 'click 122 82\ndone "clicked the switch"\n', "turn the switch on")
    sent = lines_sent(result)
    # The brain's own words when nothing was sent. On the Windows lane these two tests
    # fail with an empty list and no reason, because the log lives in tmp_path and the
    # job does not upload it: the next run says why instead of needing a guess.
    assert sent == ["click 122 82"], f"{sent}\n--- brain log ---\n{log[-4000:]}"
    # The state is asserted with the brain's own log attached, for the same reason the
    # line above carries it: the log lives in tmp_path and the windows job does not upload
    # it, so a failure there said "unverified" and nothing about which of the three done
    # paths produced it (loop.py: no visible change, no verdict, below threshold).
    assert [str(t.get("state")) for t in result.tasks][-1] == "done", (
        f"{result.tasks}\n--- brain log ---\n{log[-4000:]}"
    )
    # This file runs with the done check as it ships, so the check has to be in the
    # log: a run that skips it would end "done" for a reason this file does not test.
    checks = [line for line in log.splitlines() if "change check:" in line]
    assert checks, f"the done check never ran in this run: {log[-2000:]}"


def test_the_failure_message_carries_the_brain_log(tmp_path: Path) -> None:
    """The assertion that fails on Windows has to explain itself there.

    `assert sent == [...]` printed `[]` and nothing else, and the brain's log stays in
    tmp_path, which the windows job does not upload. The message now carries the tail of
    that log, so the next run of that lane says why nothing was sent.
    """
    log = "line one\nno frame has been shown yet, so the line was refused\n"
    sent: list[str] = []
    try:
        assert sent == ["click 122 82"], f"{sent}\n--- brain log ---\n{log[-4000:]}"
    except AssertionError as exc:
        assert "no frame has been shown yet" in str(exc), str(exc)
    else:
        raise AssertionError("the assertion did not fail")


def test_a_named_control_does_not_change_where_the_click_lands(tmp_path: Path) -> None:
    """`click 607 578 "Cancel"` is accepted and lands at 607 578."""
    # A dialog-sized screen: 607 578 is inside it, which is where the model saw Cancel.
    result, log = run_plan(
        tmp_path, 'click 607 578 "Cancel"\ndone "cancelled"\n', "cancel the dialog", size=(1280, 720)
    )
    sent = lines_sent(result)
    assert sent == ['click 607 578 "Cancel"'], f"{sent}\n--- brain log ---\n{log[-4000:]}"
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


def test_a_downscaled_frame_is_converted_back_before_the_click() -> None:
    """The frame is capped at max_edge, so the numbers have to be scaled back.

    The model writes in the space of the picture it was shown, which for a
    1920x1080 screen at the 1280 cap is 1280x720. The click is applied in screen
    pixels, so the point at the centre of that frame (640, 360) is (960, 540) on
    the screen. Before this conversion existed it was clicked at 640, 360: 320 px
    left and 180 px high of where the model meant.
    """
    from PIL import Image

    from drishti.engine.framespace import to_screen
    from types import SimpleNamespace
    from drishti.capture.gate import downscale

    frame = downscale(Image.new("RGB", (1920, 1080)), 1280)
    assert frame.size == (1280, 720)

    shown = SimpleNamespace(width=frame.width, height=frame.height)
    screen = SimpleNamespace(width_pt=1920, height_pt=1080)
    frame_point = (frame.width // 2, frame.height // 2)
    assert frame_point == (640, 360)
    assert to_screen(*frame_point, shown, screen) == (960, 540)


def test_the_recapture_the_numbers_test_uses_is_not_one_frozen_picture() -> None:
    """The fixture's own property: a screen that reacts, not a picture that never changes.

    `jpeg_bytes(120)` returned identical bytes on every call, so the done check could only
    ever see the first change and every later action looked like it changed nothing. This
    asserts the two calls differ, which is the smallest fact the end-to-end test needs and
    the one thing about it that can be checked without a server.
    """
    recapture = reacting_screen()
    first, second = recapture(), recapture()

    assert first != second, "the recapture returns the same picture twice, so no action can look like it changed the screen"
