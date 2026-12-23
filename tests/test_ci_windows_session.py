"""The CI session script's failure path, tested on any machine.

The script itself only runs on Windows. What went wrong the first time it ran
for real was not the desktop, it was the waiting: a fixed sleep and a brain
whose output nobody kept. These tests pin the two mechanisms that replaced it,
so a runner that fails again says why.
"""

from __future__ import annotations

import importlib.util
import socket
import pathlib
from pathlib import Path
import sys
import time
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load() -> ModuleType:
    path = ROOT / "scripts" / "ci" / "windows_engine_session.py"
    spec = importlib.util.spec_from_file_location("windows_engine_session", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_child_output_lands_in_the_log(tmp_path: Path) -> None:
    ci = load()
    log = tmp_path / "brain.log"
    proc, handle = ci.spawn(
        [
            sys.executable,
            "-c",
            "import sys; print('bound port 8765'); print('bad', file=sys.stderr); raise SystemExit(3)",
        ],
        log,
    )
    proc.wait(timeout=60)
    handle.close()
    text = log.read_text(encoding="utf-8", errors="replace")
    assert "bound port 8765" in text
    assert "bad" in text
    assert proc.returncode == 3


def test_a_dead_child_fails_the_wait_without_using_the_whole_timeout(tmp_path: Path) -> None:
    ci = load()
    log = tmp_path / "brain.log"
    proc, handle = ci.spawn([sys.executable, "-c", "raise SystemExit(1)"], log)
    try:
        started = time.monotonic()
        assert ci.wait_for_port(a_port_nothing_listens_on(), proc, seconds=30.0) is None
        assert time.monotonic() - started < 10.0  # the exit ends the wait, not the clock
    finally:
        proc.wait(timeout=60)
        handle.close()


def test_a_listening_port_passes_the_wait(tmp_path: Path) -> None:
    ci = load()
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    port = listener.getsockname()[1]
    log = tmp_path / "brain.log"
    proc, handle = ci.spawn([sys.executable, "-c", "import time; time.sleep(30)"], log)
    try:
        assert ci.wait_for_port(port, proc, seconds=10.0) == "127.0.0.1"
    finally:
        listener.close()
        proc.terminate()
        proc.wait(timeout=60)
        handle.close()


def a_port_nothing_listens_on() -> int:
    """A port proven closed just now, rather than one assumed closed.

    This test named 59998 and assumed nothing was there. On a shared runner another
    process was listening on it and the wait "passed" - linux (3.11) job 156451556267,
    head e1b0820b, "assert '127.0.0.1' is None". Binding a port and letting it go gives a
    port that was free a moment ago; the window between the two is small, and it is the
    honest version of what this test needs.
    """
    probe = socket.socket()
    try:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])
    finally:
        probe.close()


def test_a_port_nothing_listens_on_never_passes(tmp_path: Path) -> None:
    ci = load()
    log = tmp_path / "brain.log"
    proc, handle = ci.spawn([sys.executable, "-c", "import time; time.sleep(30)"], log)
    try:
        assert ci.wait_for_port(a_port_nothing_listens_on(), proc, seconds=1.5) is None
    finally:
        proc.terminate()
        proc.wait(timeout=60)
        handle.close()


def test_the_script_refuses_to_pretend_on_another_platform() -> None:
    ci = load()
    if sys.platform == "win32":  # pragma: no cover - the runner is Windows
        pytest.skip("this check is for the other platforms")
    assert ci.main([]) == 2


def test_the_brain_is_started_with_our_engine(tmp_path: Path) -> None:
    """`spawn` is what start_brain calls, so the env it sets is the env the brain gets."""
    ci = load()
    log = tmp_path / "brain.log"
    proc, handle = ci.spawn(
        [sys.executable, "-c", "import os; print('engine=' + os.environ.get('DRISHTI_ENGINE', ''))"],
        log,
        {"DRISHTI_ENGINE": "ours"},
    )
    proc.wait(timeout=60)
    handle.close()
    assert "engine=ours" in log.read_text(encoding="utf-8", errors="replace")


def test_no_wait_names_a_port_it_did_not_prove_closed() -> None:
    """The class, not the call: 59998 then 59999, both assumed closed and both wrong.

    A fixed port in this file is a claim about every other process on the machine. The
    two that were here went red on a shared runner a night apart (linux (3.11) job
    156451556267 at head e1b0820b for 59998), so the rule is read from the source
    rather than trusted to the next person's memory.
    """
    import re

    source = pathlib.Path(__file__).read_text(encoding="utf-8")
    literal = re.findall(r"wait_for_port\(\s*\d", source)
    assert not literal, (
        f"{len(literal)} wait_for_port call(s) name a port number instead of "
        "a_port_nothing_listens_on(); a fixed port is a claim about every other process "
        "on the machine"
    )


def test_the_wait_is_used_instead_of_a_sleep() -> None:
    source = (ROOT / "scripts" / "ci" / "windows_engine_session.py").read_text(encoding="utf-8")
    assert "time.sleep(6)" not in source
    assert "wait_for_port(" in source
    assert "brain output" in source  # the log is printed on failure


def test_the_whole_brain_log_reaches_the_report(tmp_path: Path) -> None:
    """A window around the fault hides the cause, so the report carries every line.

    The report used to print the last sixty lines of the brain's log. Sixty shows a
    stack and not what the product said before it, and the night this lane was
    diagnosed, every "the line never appeared" conclusion was drawn from that window -
    including one that said a run never reached a code path it did reach.
    """
    ci = load()
    log = tmp_path / "brain.log"
    body = [f"line {number}: the product said this" for number in range(1, 201)]
    log.write_text("\n".join(body) + "\n", encoding="utf-8")
    printed = ci.brain_log_lines(log)
    assert printed[0].endswith("(200 lines, all of them) ---"), printed[0]
    assert printed[1:] == body, "the report dropped lines from the brain's own log"
    assert ci.brain_log_lines(tmp_path / "never-written.log")[-1] == "(the brain wrote nothing to its own log)"


def test_the_websocket_url_comes_from_the_brain_not_from_here(tmp_path: Path) -> None:
    """The server closes any path but its own with a policy violation."""
    ci = load()
    log = tmp_path / "brain.log"
    log.write_text(
        "Drishti brain listening on ws://127.0.0.1:8765/v1/session\n"
        "start the client with: drishti-client --url ws://127.0.0.1:8765/v1/session\n",
        encoding="utf-8",
    )
    assert ci.brain_url(log, "127.0.0.1", 8765) == "ws://127.0.0.1:8765/v1/session"
    assert ci.brain_url(log, "::1", 9000) == "ws://[::1]:9000/v1/session"
    with pytest.raises(RuntimeError, match="never said where"):
        ci.brain_url(tmp_path / "empty.log", "127.0.0.1", 8765, seconds=0.2)


def test_the_result_fields_are_read_not_called() -> None:
    """`done_titles` and `states` are properties; calling them raised TypeError on a runner."""
    from drishti.harness import HarnessResult

    assert isinstance(HarnessResult.__dict__["done_titles"], property)
    assert isinstance(HarnessResult.__dict__["states"], property)
    source = (ROOT / "scripts" / "ci" / "windows_engine_session.py").read_text(encoding="utf-8")
    assert "done_titles()" not in source
    assert "states()" not in source


def test_a_frame_is_saved_as_png_and_a_blank_one_is_called_blank(tmp_path: Path) -> None:
    """Frames go on a page as evidence, so a blank capture must be reported, not shipped."""
    from io import BytesIO

    from PIL import Image

    ci = load()

    def jpeg(colour: tuple[int, int, int] | None) -> bytes:
        buffer = BytesIO()
        image = Image.new("RGB", (64, 48), colour or (0, 0, 0))
        if colour is not None:
            image.putpixel((10, 10), (255, 0, 0))
        image.save(buffer, format="JPEG", quality=90)
        return buffer.getvalue()

    desk = tmp_path / "frame-01.png"
    assert ci.save_frame(jpeg((90, 120, 150)), desk) is True
    with Image.open(desk) as saved:
        assert saved.format == "PNG"
        assert saved.size == (64, 48)

    black = tmp_path / "frame-02.png"
    assert ci.save_frame(jpeg(None), black) is False
    assert black.exists()  # still written, so the report can point at it


def test_the_run_fails_when_there_is_no_window_to_photograph() -> None:
    """A green run has to mean a window opened and was cropped, not just that it exited."""
    source = (ROOT / "scripts" / "ci" / "windows_engine_session.py").read_text(encoding="utf-8")
    assert "no window was opened, so there is nothing to photograph" in source
    assert "no crop of the window was made" in source


def test_a_history_whose_tasks_end_done_passes() -> None:
    """Active then done is a finished task; the history is not a set of states."""
    ci = load()
    history = [
        ("open Notepad", "active"),
        ("open Notepad", "done"),
        ("type hello", "active"),
        ("type hello", "done"),
    ]
    assert ci.unfinished(history) == {}


def test_a_history_with_a_task_ending_stopped_fails() -> None:
    ci = load()
    history = [
        ("open Notepad", "active"),
        ("open Notepad", "done"),
        ("type hello", "active"),
        ("type hello", "stopped"),
    ]
    assert ci.unfinished(history) == {"type hello": "stopped"}


def test_the_failure_scenario_checks_the_reason_not_just_the_outcome() -> None:
    """A failure frame only counts when the failure is the one the scenario asked for."""
    source = (ROOT / "scripts" / "ci" / "windows_engine_session.py").read_text(encoding="utf-8")
    assert "failed without naming the missing app" in source
    assert "nosuchapp" in source


def test_the_recording_is_encoded_to_a_muted_clip(tmp_path: Path) -> None:
    """The clip is a recording of real frames, encoded; no audio track at all."""
    import shutil

    from PIL import Image

    ci = load()
    frames = tmp_path / "recording"
    frames.mkdir()
    for index in range(8):
        Image.new("RGB", (320, 200), (index * 20 % 255, 40, 90)).save(frames / f"rec-{index + 1:04d}.png", "PNG")

    if not shutil.which("ffmpeg"):
        result = ci.encode_video(frames, tmp_path / "run.mp4")
        assert result["video"] is False and "ffmpeg" in str(result["reason"])
        return

    result = ci.encode_video(frames, tmp_path / "run.mp4")
    assert result["video"] is True, result
    assert (tmp_path / "run.mp4").stat().st_size > 0
    assert result["frames"] == 8


def test_a_recording_with_no_frames_says_so(tmp_path: Path) -> None:
    ci = load()
    result = ci.encode_video(tmp_path / "empty", tmp_path / "run.mp4")
    assert result["video"] is False
    assert "no frames" in str(result["reason"])


def test_the_recording_is_cropped_to_the_window(tmp_path: Path) -> None:
    from PIL import Image

    ci = load()
    frames = tmp_path / "recording"
    frames.mkdir()
    for index in range(3):
        Image.new("RGB", (400, 300), (10, 10, 10)).save(frames / f"rec-{index + 1:04d}.png", "PNG")
    out = tmp_path / "cropped"
    assert ci.crop_recording(frames, (100, 50, 300, 250), out) == 3
    with Image.open(out / "rec-0001.png") as image:
        assert image.size == (200, 200)
    with Image.open(frames / "rec-0001.png") as original:
        assert original.size == (400, 300), "the recording itself is left untouched"


def test_the_typing_into_scenario_runs_the_phrase_that_used_to_misroute() -> None:
    """ "type hello into Notepad" is one instruction, and it belongs on the screen.

    It was the phrase that went to the artifact lane because it sounded like a
    document, and it is the one the hero frame has to show: the text in the box the
    instruction named, typed by the product, on a real window.
    """
    source = (Path(__file__).resolve().parents[1] / "scripts/ci/windows_engine_session.py").read_text(encoding="utf-8")
    assert '"typing-into"' in source
    assert '"type hello into Notepad",' in source
    assert 'type "hello"' in source
    # It is in the workflow's matrix now that the per-frame state leak is fixed: the
    # frames job used to share one LivePill across scenarios, so the pill's ticks
    # carried another scenario's lines and a hero frame could show the wrong task.
    # The assertion below is the reverse of what it was, and it moves in the same
    # commit as the matrix line so the two can never disagree.
    workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/windows-engine.yml").read_text(
        encoding="utf-8"
    )
    assert "typing-into" in workflow, "the scenario must run once its leak is fixed"


def _session_module():
    import importlib.util

    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location(
        "windows_engine_session_check", root / "scripts/ci/windows_engine_session.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_a_frame_that_carried_out_another_tasks_line_fails_and_names_it() -> None:
    """The leak: one feed built once, so a frame shows ticks from the frame before it."""
    module = _session_module()
    own = module.check_frame("typing-into", {"commands": ['open "Notepad"', 'type "hello"']})
    assert own == [], own
    foreign = module.check_frame("typing-into", {"commands": ['open "Notepad"', 'type "the draft"']})
    assert len(foreign) == 1 and 'type "the draft"' in foreign[0], foreign
    assert "typing-into" in foreign[0], "the failure has to name the frame"


def test_a_line_the_brain_resolved_is_still_the_frames_own_line() -> None:
    """`open "Notepad"` reaches the client as `open "notepad.exe"`, and that is not a leak.

    The brain resolves a name to a program before the client carries the line out, so a
    check that compares the two as written calls the frame's own line foreign. That is
    how `typing` and `drafting` went red on frames with nothing wrong in them. The
    resolution is allowed; another task's line is still foreign.
    """
    module = _session_module()
    resolved = module.check_frame("typing", {"commands": ['open "notepad.exe"', 'type "hello"']})
    assert resolved == [], resolved
    other = module.check_frame("typing", {"commands": ['open "calc.exe"']})
    assert len(other) == 1 and "calc.exe" in other[0], other
    # A different verb on the same target is a different line.
    wrong_verb = module.check_frame("typing", {"commands": ['close "notepad.exe"']})
    assert len(wrong_verb) == 1, wrong_verb


def test_a_tick_from_another_task_fails_and_names_the_frame_and_the_tick() -> None:
    module = _session_module()
    assert module.check_frame("typing-into", {"ticks": ["open Notepad", "type hello"]}) == []
    problems = module.check_frame("typing-into", {"ticks": ["open Notepad", "write the release notes"]})
    assert len(problems) == 1
    assert "write the release notes" in problems[0] and "typing-into" in problems[0], problems


def test_the_frame_report_says_what_it_proves_and_what_it_does_not() -> None:
    """The sentence that goes on the page next to the picture."""
    module = _session_module()
    text = module.frame_report("typing-into")
    assert "type hello into Notepad" in text
    assert "real Windows desktop" in text
    assert "does not prove" in text and "client binary is not in this path" in text, text


def test_a_refused_line_or_a_reported_error_fails_the_frame_and_says_why() -> None:
    """An empty window has a reason, and the frame report has to carry it."""
    module = _session_module()
    refused = module.check_frame(
        "typing-into",
        {"commands": ['type "hello"'], "steps": [{"line": 'type "hello"', "ok": False, "error": "stale_target"}]},
    )
    assert len(refused) == 1 and "stale_target" in refused[0] and "typing-into" in refused[0], refused
    errored = module.check_frame(
        "typing-into", {"commands": [], "errors": [{"code": "instant", "message": "did not run"}]}
    )
    assert len(errored) == 1 and "did not run" in errored[0], errored
    clean = module.check_frame(
        "typing-into",
        {"commands": ['type "hello"'], "steps": [{"line": 'type "hello"', "ok": True, "did": "typed"}]},
    )
    assert clean == [], clean


def test_the_frame_answers_the_plan_it_is_shown_and_records_that_it_did() -> None:
    """The gate asks before it types, and the frame has to answer, not stand mute."""
    import asyncio

    module = _session_module()

    class Result:
        def __init__(self) -> None:
            self.tasks: list[dict] = []
            self.plans: list[dict] = []

    class FakeHarness:
        def __init__(self) -> None:
            self.result = Result()
            self.approved = 0

        async def pump(self, seconds: float = 0.0, stop_when=None) -> None:  # noqa: ANN001
            if not self.result.plans:
                # The brain shows the plan before it acts, and waits.
                self.result.tasks.append({"state": "active"})
                self.result.plans.append({"steps": ["open Notepad"]})
            return None

        async def approve_plan(self, approved: bool = True) -> None:
            self.approved += 1
            self.result.tasks.append({"state": "done"})

    seen: dict[str, object] = {}
    harness = FakeHarness()
    asyncio.run(
        module.pump_and_answer(harness, seen, 2.0, lambda res: bool(res.tasks) and res.tasks[-1]["state"] == "done")
    )
    assert harness.approved == 1, "the frame never answered the plan"
    assert seen["plans_answered"] == 1


def test_waiting_for_a_go_is_named_in_those_words() -> None:
    module = _session_module()
    problems = module.check_frame(
        "typing-into", {"errors": [{"code": "task", "message": "Task stopped: plan shown, waiting for a go"}]}
    )
    assert len(problems) == 1 and "waiting for a go" in problems[0], problems


def test_the_failure_frame_passes_only_on_the_refusal_it_exists_to_show() -> None:
    module = load()
    steps = [
        {
            "line": 'open "nosuchapp.exe"',
            "ok": False,
            "error": "WindowsRefused: nosuchapp.exe is not on this machine, and no Edge was found",
        }
    ]
    errors = [
        {
            "code": "instant",
            "message": "open nosuchapp.exe did not run: WindowsRefused: nosuchapp.exe is not on this machine",
        }
    ]
    assert module.check_frame("failure", {"commands": ['open "nosuchapp.exe"'], "steps": steps, "errors": errors}) == []


def test_the_failure_frame_is_red_when_the_wanted_refusal_does_not_happen() -> None:
    module = load()
    problems = module.check_frame("failure", {"commands": ['open "nosuchapp.exe"'], "steps": [], "errors": []})
    assert any("did not get the refusal" in p for p in problems)


def test_the_failure_frame_is_red_on_a_different_refusal() -> None:
    module = load()
    steps = [{"line": 'open "nosuchapp.exe"', "ok": False, "error": "plan_not_approved: the plan is waiting for a go"}]
    errors = [{"code": "error", "message": "Task failed"}]
    problems = module.check_frame("failure", {"commands": ['open "nosuchapp.exe"'], "steps": steps, "errors": errors})
    assert any("did not get the refusal" in p for p in problems)
    assert any("did not report the refusal" in p or "reported an error" in p for p in problems)


def test_a_refusal_in_another_frame_is_still_red() -> None:
    module = load()
    steps = [
        {"line": 'open "nosuchapp.exe"', "ok": False, "error": "WindowsRefused: nosuchapp.exe is not on this machine"}
    ]
    problems = module.check_frame("typing-into", {"steps": steps})
    assert any("had a line refused" in p for p in problems)


def test_the_page_assertion_fails_on_a_window_that_never_showed_the_page() -> None:
    """The assertion this replaces passed on "a Chrome window appeared".

    Run 131 reported searching as done on exactly that: a window titled
    "Untitled - Google Chrome" and no page. These cases pin that the new
    assertion can fail, which is the only thing that makes it worth having.
    """
    ci = load()
    wanted = "Example Domain"
    # What a browser shows before the page has answered: the tab has no title.
    assert ci.page_title_ok("Untitled - Google Chrome", wanted) is False
    assert ci.page_title_ok("", wanted) is False
    # A page that answered carries its own title in the window's title bar.
    assert ci.page_title_ok("Example Domain", wanted) is True
    assert ci.page_title_ok("Example Domain - Google Chrome", wanted) is True
    # Case does not decide it, and a title that merely contains the words does not
    # count: whole words only.
    assert ci.page_title_ok("example domain - Google Chrome", wanted) is True
    assert ci.page_title_ok("Example Domains - Google Chrome", wanted) is False
    assert ci.page_title_ok("Example - Google Chrome", wanted) is False
    # No page asked for means nothing to prove, not a pass by accident.
    assert ci.page_title_ok("anything", "") is False


def test_the_searching_scenario_is_asserted_on_the_page_and_not_the_window() -> None:
    ci = load()
    assert ci.SCENARIOS["searching"]["page"] == "Example Domain"
    assert ci.SCENARIOS["searching"]["window"] is True
    # The scenarios that assert on a window's text keep doing that, and they do
    # not acquire a page check they cannot satisfy.
    assert "page" not in ci.SCENARIOS["typing"]
    assert "page" not in ci.SCENARIOS["drafting"]


def test_the_failure_frame_accepts_the_honest_refusal_while_the_deep_list_reads() -> None:
    """On a cold machine the brain refuses first, and says why. That is not a weaker answer.

    Measured on windows-latest (run 50674257739): the client refusal only happens when the
    install-tree walk has finished, and on a runner it does not. The frame accepts the
    brain's own sentence - the name, the code, and "the deeper list is still being read" -
    and nothing else: a refusal that does not name the app, or one that blames a limit of
    the lookup without saying what it is still reading, still fails.
    """
    module = _session_module()
    honest = {
        "steps": [],
        "errors": [
            {
                "code": "instant",
                "message": (
                    "I could not find anything called nosuchapp.exe among the apps here, and the"
                    " deeper list is still being read. Ask me again in a moment and I will look further."
                ),
            }
        ],
    }
    assert module.check_frame("failure", honest) == [], module.check_frame("failure", honest)
    vague = {"steps": [], "errors": [{"code": "instant", "message": "I could not look for that everywhere."}]}
    assert module.check_frame("failure", vague) != [], "a refusal that names nothing passed"


def _a_waiting_stand_in(monkeypatch: Any, *, recapture: Any) -> Any:
    """A harness that never settles, so the wait runs to its deadline."""
    import asyncio
    from types import SimpleNamespace

    ci = load()
    # The script's own knob, not the clock: `time.monotonic` is what asyncio itself runs
    # on, so a fake clock there changes the loop as well as the code under test.
    monkeypatch.setattr(ci, "FRAME_EVERY_S", 0.2)
    sent: list[bytes] = []
    said: list[Any] = []

    class FakeHarness:
        size = (960, 600)

        def __init__(self) -> None:
            self.recapture = recapture
            self.said = said
            self.result = SimpleNamespace(
                plans=[], tasks=[], said=[], errors=[], commands=[], labels=[], other=[], steps=[], done_titles=[], states=[]
            )

        async def pump(self, *, seconds: float, stop_when: Any = None) -> Any:
            await asyncio.sleep(0.05)
            return self.result

        async def frame(self, jpeg: bytes, changed_rect: Any = None, unchanged: Any = None) -> int:
            sent.append(jpeg)
            said.append(unchanged)
            return len(sent)

        async def approve_plan(self, *, approved: bool = True) -> None:
            return None

    return ci, FakeHarness(), sent, said


def test_the_stand_in_keeps_the_screen_fresh_while_it_waits(monkeypatch: Any) -> None:
    """A frame after each line is not continuous capture, and a stale frame is refused.

    Run 50691555938, our-engine (typing-into) job 156419785718: the engine refused the
    type line with "the frame this line was read from is 2.9 s old, so the target may
    have moved". That refusal is right on a client that has sent nothing since the line,
    and the shipped client sends frames continuously - so the stand-in does too now.
    """
    import asyncio

    ci, harness, sent, said = _a_waiting_stand_in(monkeypatch, recapture=lambda: b"jpeg")
    seen: dict[str, Any] = {}
    asyncio.run(ci.pump_and_answer(harness, seen, 1.0, lambda result: False))
    assert len(sent) >= 2, f"the stand-in sent {len(sent)} frame(s) in a second of waiting"
    assert seen["frames"] == len(sent), seen
    # The same pixels twice is the client's answer that the screen held still. The first
    # frame has nothing to compare against, so it says "changed" rather than guessing -
    # and the rest, being the same bytes, say the screen held still.
    assert said[0] is False, said
    assert all(flag is True for flag in said[1:]), said


def test_a_stand_in_that_cannot_photograph_sends_nothing(monkeypatch: Any) -> None:
    """No recapture is the older behaviour, and it stays a supported one."""
    import asyncio

    ci, harness, sent, _said = _a_waiting_stand_in(monkeypatch, recapture=None)
    seen: dict[str, Any] = {}
    asyncio.run(ci.pump_and_answer(harness, seen, 1.0, lambda result: False))
    assert sent == [], sent
    assert "frames" not in seen, seen


def test_frames_keep_flowing_while_pump_is_busy(monkeypatch: Any) -> None:
    """A slow pump() (e.g. launching Notepad) must not starve frame freshness."""
    import asyncio

    ci, harness, sent, _said = _a_waiting_stand_in(monkeypatch, recapture=lambda: b"jpeg")

    async def slow_pump(*, seconds: float, stop_when: Any = None) -> Any:
        await asyncio.sleep(0.6)
        return harness.result

    harness.pump = slow_pump
    seen: dict[str, Any] = {}
    asyncio.run(ci.pump_and_answer(harness, seen, 0.7, lambda result: False))
    assert len(sent) >= 3, f"expected >= 3 frames during a 0.6s pump, got {len(sent)}"
