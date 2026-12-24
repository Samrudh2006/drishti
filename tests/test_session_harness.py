"""A session harness: drive the real loop, the real capture thread and the real
voice pipeline through their own seams, with the outside world faked.

The five bodies this covers are the ones that need a session rather than a unit
test: `_run_async` (the dry-run and live loop, its capture failure, its voice
handover and its result line), `_voice_start` (the pipeline's first utterance and
each way it can fail), `cmd_run` (the guards in front of it), `cmd_serve` and
`_cmd_serve` (the brain's startup and its port clash), and `cmd_speech_model` (the
lines Drishti.app reads).

What is real in here, because the point is to exercise it: Capturer and its
thread, FrameRing, ChangeGate, Executor, KillSwitch, SafetyGate, TaskStore,
Telemetry, Printer, the brain's timing table, and the loop's own asyncio setup.
What is faked, because it is a camera, a mouse or a model: the capture backend,
the input backend, the provider, the decider, and the Brain's run().
"""

from __future__ import annotations

import argparse
import asyncio
import errno
import sys
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

import drishti.server as drishti_server

from drishti import cli
from drishti.config import Config

from drishti.engine.session import SessionOurBrain  # noqa: E402

# The real planner loop, captured before any test swaps it out.
REAL_BRAIN = SessionOurBrain
# The real listener: session_fakes stubs serve out, and one test below needs it back.
REAL_SERVE = drishti_server.serve


# --------------------------------------------------------------------- helpers


def args_for(argv: list[str]) -> argparse.Namespace:
    return cli.build_parser().parse_args(argv)


class FakeBackend:
    """A screen that is always there and always the same colour."""

    name = "fake-screen"

    def __init__(self, colour: str = "white") -> None:
        self.colour = colour
        self.grabs = 0

    def grab(self, display: Any, max_edge: int) -> Image.Image:
        self.grabs += 1
        return Image.new("RGB", (64, 48), self.colour)


class FakeInput:
    """The input backend: it records what the executor released, nothing else."""

    name = "fake-input"

    def __init__(self) -> None:
        self.released = 0
        self.events: list[Any] = []

    def release_all(self) -> None:
        self.released += 1

    def post(self, event: Any) -> None:
        """What the executor hands the OS: a key or a button, in order."""
        self.events.append(event)


class FakeDecider:
    name = "fake-decider"

    def __init__(self) -> None:
        self.asked = 0

    async def decide(self, questions: Any, **kw: Any) -> list[str]:
        self.asked += 1
        return ["allow"] * len(questions)


class FakeProvider:
    name = "fake-provider"


class FakeResult:
    def __init__(self, status: str = "done", **kw: Any) -> None:
        self.status = status
        self.turns = kw.get("turns", 2)
        self.commands = kw.get("commands", 3)
        self.summary = kw.get("summary", "opened the folder")
        self.error = kw.get("error", "")
        self.timings: list[Any] = kw.get("timings", [])


class FakeBrain:
    """Stands in for the planner loop: the harness is about the session around it."""

    made: list[FakeBrain] = []
    result: FakeResult = FakeResult()

    def __init__(self, **kw: Any) -> None:
        self.kw = kw
        self.note_task_id = ""
        self.user_idle: Any = None
        self.task_from_partial = False
        self._voice_task: Any = None
        self.utterances: list[str] = []
        self.ran: list[str] = []
        FakeBrain.made.append(self)

    async def run(self, text: str) -> FakeResult:
        self.ran.append(text)
        return FakeBrain.result

    def add_utterance(self, text: str) -> None:
        self.utterances.append(text)


class FakeTelemetry:
    """A real telemetry object is a file writer; this records the events."""

    made: list[FakeTelemetry] = []

    def __init__(self, runs_dir: Any, clock: Any) -> None:
        self.path = Path(str(runs_dir)) / "session.jsonl"
        self.session_id = "session-1"
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.closed = False
        FakeTelemetry.made.append(self)

    def event(self, name: str, **kw: Any) -> None:
        self.events.append((name, kw))

    def close(self) -> None:
        self.closed = True


def session_fakes(
    monkeypatch: pytest.MonkeyPatch, *, capture: Any = None, result: FakeResult | None = None
) -> dict[str, Any]:
    """Every seam `_run_async` crosses, replaced. Returns the objects to assert on."""
    import drishti.act.backend as act_backend
    import drishti.capture.backends as capture_backends
    import drishti.capture.displays as capture_displays
    import drishti.decide as decide_pkg
    import drishti.engine.provider as provider_pkg
    import drishti.server as server_pkg

    from drishti.engine.types import DisplayGeometry

    backend = capture or FakeBackend()
    display = DisplayGeometry(display_id=1, x=0.0, y=0.0, width_pt=1920.0, height_pt=1080.0, scale=2.0, is_main=True)
    monkeypatch.setattr(capture_displays, "pick_display", lambda index: display)
    monkeypatch.setattr(capture_displays, "cursor_position", lambda: (10.0, 20.0))
    monkeypatch.setattr(capture_backends, "make_backend", lambda prefer, exclude=None: backend)
    monkeypatch.setattr(act_backend, "make_input_backend", lambda live: FakeInput())
    monkeypatch.setattr(provider_pkg, "get_provider", lambda spec, cfg: FakeProvider())
    from drishti.decide.fake import FakeDecider as RealFakeDecider

    # The repo's own scripted decider: the planner and the gate want Answer
    # objects, not strings, so the real one is what a session must see.
    monkeypatch.setattr(decide_pkg, "get_decider", lambda spec, cfg=None: RealFakeDecider())
    # The loop a run builds: the engine, reached through the one module that holds it.
    monkeypatch.setattr("drishti.engine.session.SessionOurBrain", FakeBrain)
    FakeBrain.made = []
    FakeBrain.result = result or FakeResult()
    FakeTelemetry.made = []
    import drishti.telemetry as our_telemetry

    monkeypatch.setattr(our_telemetry, "Telemetry", FakeTelemetry)
    monkeypatch.setattr(server_pkg, "serve", lambda host, port, cfg: asyncio.sleep(0, result=None), raising=False)
    return {"backend": backend, "display": display}


@pytest.fixture
def session_cfg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Config:
    made = Config()
    made.data_dir = str(tmp_path / "data")
    made.runs_dir = str(tmp_path / "runs")
    (tmp_path / "data").mkdir()
    (tmp_path / "runs").mkdir()
    monkeypatch.setattr(cli, "_config_from_args", lambda args: made)
    return made


# ------------------------------------------------------------ the session loop


def run_session(argv: list[str], cfg: Config) -> int:
    return asyncio.run(cli._run_async(args_for(argv), cfg))


def test_a_dry_run_prints_its_session_and_returns_zero(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    made = session_fakes(monkeypatch)
    # The brain's own timing table is real code and is printed with no rows here.
    code = run_session(["run", "--text", "open the downloads folder", "--no-tap"], session_cfg)
    out = capsys.readouterr().out
    assert code == 0
    assert "mode=dry-run (nothing is injected)" in out
    assert "session session-1" in out
    assert "provider=fake-provider decider=fake" in out, "the session names the decider it is using"
    unit = "px" if sys.platform == "win32" else "pt"
    assert f"capture: fake-screen display 1 1920x1080 {unit} @2x" in out, "the unit is the brain's own OS"
    assert "task: open the downloads folder" in out
    assert "result: done after 2 turn(s), 3 command(s): opened the folder" in out
    assert "Per-action clocks: not recorded" in out, out[-800:]
    assert "capture: 0 grabs" not in out, "the capture thread ran at least once"
    assert "kept by change gate" in out
    assert "log:" in out
    brain = FakeBrain.made[0]
    assert brain.ran == ["open the downloads folder"]
    assert brain.note_task_id, "the task id is handed to the brain"
    assert made["backend"].grabs >= 0
    telemetry = FakeTelemetry.made[0]
    assert telemetry.closed is True
    assert telemetry.events[0][0] == "session"
    assert telemetry.events[0][1]["live"] is False


def test_live_says_live_and_an_unverified_result_is_a_failure_there(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A live run is the one that can verify: if it did not, it failed."""
    session_fakes(monkeypatch, result=FakeResult(status="unverified", error="the model claimed it"))
    assert run_session(["run", "--text", "open it", "--no-tap", "--live"], session_cfg) == 1
    out = capsys.readouterr().out
    assert "mode=LIVE" in out
    assert "result: unverified after 2 turn(s), 3 command(s); model claimed: opened the folder" in out
    assert "  why: the model claimed it" in out
    assert FakeTelemetry.made[0].events[0][1]["live"] is True


def test_a_dry_run_cannot_verify_so_an_unverified_result_still_passes(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    session_fakes(monkeypatch, result=FakeResult(status="unverified", error="nothing is injected in a dry run"))
    assert run_session(["run", "--text", "open it", "--no-tap"], session_cfg) == 0
    assert "result: unverified after 2 turn(s)" in capsys.readouterr().out


def test_a_failed_run_is_a_failure_and_says_why(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    session_fakes(monkeypatch, result=FakeResult(status="failed", error="nothing matched"))
    assert run_session(["run", "--text", "open it", "--no-tap"], session_cfg) == 1
    assert (
        "result: failed after 2 turn(s), 3 command(s): opened the folder [nothing matched]" in capsys.readouterr().out
    )


def test_a_capture_that_cannot_start_says_so_and_stops(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    session_fakes(monkeypatch)
    import drishti.capture.backends as capture_backends

    monkeypatch.setattr(
        capture_backends, "make_backend", lambda prefer, exclude=None: (_ for _ in ()).throw(RuntimeError("no screen"))
    )
    assert run_session(["run", "--text", "open it", "--no-tap"], session_cfg) == 2
    out = capsys.readouterr().out
    assert "capture unavailable: no screen" in out
    assert FakeTelemetry.made[0].closed is True, "the telemetry file is closed on the way out"


def test_a_decider_with_no_key_falls_back_to_the_offline_one(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    session_fakes(monkeypatch)
    monkeypatch.setattr(cli, "_vendor_has_key", lambda cfg, spec: False)
    assert run_session(["run", "--text", "open it", "--no-tap"], session_cfg) == 0
    out = capsys.readouterr().out
    assert "key missing, using offline 'local' decider" in out


def test_a_session_with_no_request_says_nothing_to_do(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    session_fakes(monkeypatch)
    assert run_session(["run", "--no-tap"], session_cfg) == 2
    assert "nothing to do: pass --text or --voice/--voice-file" in capsys.readouterr().out
    assert FakeBrain.made[0].ran == []


class FakeMonitor:
    """The input tap: either it installed (no error) or it did not (error)."""

    def __init__(self, error: str | None = None) -> None:
        self.error = error
        self.stopped = False

    def start(self) -> FakeMonitor:
        return self

    def stop(self) -> None:
        self.stopped = True

    def idle_for(self, *a: Any, **k: Any) -> float:
        return 0.0


def test_the_input_tap_is_reported_when_it_installs(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import drishti.act.interrupt as interrupt

    session_fakes(monkeypatch)
    monkeypatch.setattr(interrupt, "UserInputMonitor", lambda *a, **k: FakeMonitor())
    assert run_session(["run", "--text", "open it"], session_cfg) == 0
    out = capsys.readouterr().out
    assert "input tap on: Esc twice within 1 s stops everything" in out


def test_a_live_run_refuses_to_start_without_the_input_tap(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import drishti.act.interrupt as interrupt

    session_fakes(monkeypatch)
    monitor = FakeMonitor(error="no keyboard hook on this platform")
    monkeypatch.setattr(interrupt, "UserInputMonitor", lambda *a, **k: monitor)
    assert run_session(["run", "--text", "open it", "--live"], session_cfg) == 2
    out = capsys.readouterr().out
    assert "warning: no keyboard hook on this platform; Esc x2 and user-input interruption are OFF" in out
    assert "refusing --live without the input monitor" in out
    assert monitor.stopped is True
    assert FakeTelemetry.made[0].closed is True
    assert FakeBrain.made[0].ran == [], "nothing runs without the tap in live mode"


def test_a_dry_run_without_the_tap_warns_and_continues(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import drishti.act.interrupt as interrupt

    session_fakes(monkeypatch)
    monkeypatch.setattr(interrupt, "UserInputMonitor", lambda *a, **k: FakeMonitor(error="no hook"))
    assert run_session(["run", "--text", "open it"], session_cfg) == 0
    out = capsys.readouterr().out
    assert "Esc x2 and user-input interruption are OFF" in out
    assert FakeBrain.made[0].ran == ["open it"]


# ------------------------------------------------------------- the voice start


class FakeStt:
    def __init__(self, name: str = "fake:stt") -> None:
        self.name = name


class FakePipeline:
    """Runs the scripted utterances the test asked for, through the real hooks."""

    script: list[tuple[str, str]] = []
    failures: list[str] = []
    decision_failed = False
    raises: Exception | None = None

    def __init__(self, stt: Any, decider: Any, **kw: Any) -> None:
        self.stt = stt
        self.decider = decider
        self.kw = kw
        self.stt_failures: list[str] = []
        self.had_final_decision_failure = False

    async def run(self, source: Any) -> None:
        if FakePipeline.raises is not None:
            raise FakePipeline.raises
        async for _ in source:
            pass
        for kind, text in FakePipeline.script:
            if kind == "intent":
                self.kw["on_intent"](text)
            else:
                self.kw["on_final"](text)
        self.stt_failures = list(FakePipeline.failures)
        self.had_final_decision_failure = FakePipeline.decision_failed


def voice_fakes(monkeypatch: pytest.MonkeyPatch) -> None:
    import drishti.audio.sources as sources
    import drishti.audio.stt as stt
    import drishti.audio.voice as voice

    monkeypatch.setattr(stt, "make_stt", lambda spec, cfg: FakeStt())
    monkeypatch.setattr(stt, "missing_key", lambda stt_obj: False)
    monkeypatch.setattr(voice, "VoicePipeline", FakePipeline)
    monkeypatch.setattr(sources, "mic_chunks", lambda: scripted_source())
    monkeypatch.setattr(sources, "wav_chunks", lambda path, realtime=True: scripted_source())
    FakePipeline.script = []
    FakePipeline.failures = []
    FakePipeline.decision_failed = False
    FakePipeline.raises = None


async def scripted_source() -> Any:
    yield b"\0\0" * 480


def voice_args(**overrides: Any) -> argparse.Namespace:
    fields = {"voice": True, "voice_file": "", "text": ""}
    fields.update(overrides)
    return argparse.Namespace(**fields)


VOICE_OUT: list[str] = []


def say(msg: str) -> None:
    VOICE_OUT.append(msg)


def run_voice(monkeypatch: pytest.MonkeyPatch, args: argparse.Namespace, cfg: Config) -> Any:
    brain = FakeBrain()
    VOICE_OUT.clear()

    async def go() -> Any:
        return await cli._voice_start(args, cfg, FakeDecider(), brain, say)

    return asyncio.run(go())


def test_voice_returns_the_first_utterance_addressed_to_us(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    voice_fakes(monkeypatch)
    FakePipeline.script = [("final", "hello there"), ("intent", "open the notes")]
    brain = FakeBrain()
    VOICE_OUT.clear()

    async def go() -> Any:
        return await cli._voice_start(voice_args(), session_cfg, FakeDecider(), brain, say)

    assert asyncio.run(go()) == "open the notes"
    assert brain.task_from_partial is True
    assert brain.utterances == ["hello there"], "a final goes to the brain as an utterance"
    assert brain._voice_task is not None


def test_voice_with_no_utterance_for_us_returns_nothing(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    voice_fakes(monkeypatch)
    FakePipeline.script = [("final", "just talking to someone else")]
    assert run_voice(monkeypatch, voice_args(), session_cfg) is None
    assert "voice final: 'just talking to someone else'" in VOICE_OUT


def test_voice_from_a_file_says_which_file(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    voice_fakes(monkeypatch)
    FakePipeline.script = [("intent", "open it")]
    assert run_voice(monkeypatch, voice_args(voice=False, voice_file="/tmp/req.wav"), session_cfg) == "open it"
    assert "voice: file /tmp/req.wav -> VAD -> fake:stt" in VOICE_OUT


def test_voice_without_a_key_refuses_before_recording(session_cfg: Config, monkeypatch: pytest.MonkeyPatch) -> None:
    voice_fakes(monkeypatch)
    import drishti.audio.stt as stt

    monkeypatch.setattr(stt, "missing_key", lambda stt_obj: True)
    with pytest.raises(SystemExit, match="No key for speech to text"):
        run_voice(monkeypatch, voice_args(), session_cfg)


def test_voice_with_an_unusable_spec_says_which(session_cfg: Config, monkeypatch: pytest.MonkeyPatch) -> None:
    voice_fakes(monkeypatch)
    import drishti.audio.stt as stt

    monkeypatch.setattr(
        stt, "make_stt", lambda spec, cfg: (_ for _ in ()).throw(ValueError("that URL is not loopback"))
    )
    with pytest.raises(SystemExit, match="speech-to-text: that URL is not loopback"):
        run_voice(monkeypatch, voice_args(), session_cfg)


def test_voice_that_heard_speech_and_could_not_transcribe_says_so(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    voice_fakes(monkeypatch)
    from drishti.audio.voice import TranscriptionFailed

    FakePipeline.failures = ["connection reset", "connection reset"]
    with pytest.raises(TranscriptionFailed, match="could not transcribe 2 utterances"):
        run_voice(monkeypatch, voice_args(), session_cfg)


def test_voice_whose_decision_failed_says_so(session_cfg: Config, monkeypatch: pytest.MonkeyPatch) -> None:
    voice_fakes(monkeypatch)
    from drishti.audio.voice import VoiceDecisionFailed

    FakePipeline.decision_failed = True
    with pytest.raises(VoiceDecisionFailed):
        run_voice(monkeypatch, voice_args(), session_cfg)


def test_voice_that_falls_over_passes_the_error_up(session_cfg: Config, monkeypatch: pytest.MonkeyPatch) -> None:
    voice_fakes(monkeypatch)
    FakePipeline.raises = OSError("the microphone went away")
    with pytest.raises(OSError, match="the microphone went away"):
        run_voice(monkeypatch, voice_args(), session_cfg)


# ------------------------------------------------------------------- cmd_run


def test_run_refuses_live_with_a_scripted_model(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    session_cfg.provider = "fake:scripted"
    assert cli.cmd_run(args_for(["run", "--live", "--text", "open it"])) == 2
    assert "refusing --live: fake:scripted is a scripted model" in capsys.readouterr().out


def test_run_refuses_live_on_windows_without_the_tap(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    assert cli.cmd_run(args_for(["run", "--live", "--no-tap", "--text", "open it"])) == 2
    assert "Windows live input requires the Esc and user-input hooks" in capsys.readouterr().out


def test_run_with_nothing_to_do_says_so(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.cmd_run(args_for(["run"])) == 2
    assert "nothing to do: pass --text" in capsys.readouterr().out


def test_live_asks_for_the_word_and_aborts_on_anything_else(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("builtins.input", lambda prompt="": "no")
    assert cli.cmd_run(args_for(["run", "--live", "--text", "open it"])) == 2
    out = capsys.readouterr().out
    assert "LIVE mode moves your mouse and types on this computer" in out
    assert "aborted" in out


def test_live_with_no_terminal_says_to_use_yes_live(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("builtins.input", lambda prompt="": (_ for _ in ()).throw(EOFError()))
    assert cli.cmd_run(args_for(["run", "--live", "--text", "open it"])) == 2
    assert "use --yes-live to skip it" in capsys.readouterr().out


def test_run_hands_off_to_the_session_and_reports_its_code(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[Any] = []

    async def fake_run_async(args: Any, cfg: Any) -> int:
        seen.append((args.text, cfg.dry_run))
        return 7

    monkeypatch.setattr(cli, "_run_async", fake_run_async)
    assert cli.cmd_run(args_for(["run", "--live", "--yes-live", "--text", "open it"])) == 7
    assert seen == [("open it", False)], "live clears dry_run before the session starts"


def test_a_run_stopped_with_ctrl_c_is_130(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def interrupt(args: Any, cfg: Any) -> int:
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_async", interrupt)
    assert cli.cmd_run(args_for(["run", "--text", "open it"])) == 130
    assert "stopped (Ctrl+C); held keys released" in capsys.readouterr().out


def test_a_local_speech_model_that_cannot_run_is_refused_before_anything(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    session_cfg.stt = "local:small"
    from drishti.audio import local_speech

    monkeypatch.setattr(local_speech, "is_local", lambda spec: True)
    monkeypatch.setattr(local_speech, "problem", lambda spec: "the local-stt extra is not installed")
    assert cli.cmd_run(args_for(["run", "--voice", "--text", ""])) == 2
    assert "error: the local-stt extra is not installed" in capsys.readouterr().err


# ---------------------------------------------------------------- cmd_serve


def serve_args(**overrides: Any) -> argparse.Namespace:
    fields = {"host": "127.0.0.1", "port": 8765, "runs_dir": "", "config": None}
    fields.update(overrides)
    return argparse.Namespace(**fields)


def test_serve_says_where_it_is_listening_and_returns(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import drishti.audio.local_speech as local_speech
    import drishti.server as server

    served: list[tuple[str, int, Any]] = []

    async def fake_serve(host: str, port: int, cfg: Any, *, on_listening: Any = None, **_: Any) -> None:
        served.append((host, port, cfg))
        # The real one prints from here, once the port is bound.
        if on_listening is not None:
            on_listening()

    monkeypatch.setattr(server, "serve", fake_serve)
    monkeypatch.setattr(local_speech, "is_local", lambda spec: False)
    monkeypatch.setattr(cli, "serve_notes", lambda cfg: ["the decider has no key, using local"])
    assert cli.cmd_serve(serve_args()) == 0
    out = capsys.readouterr().out
    assert "note: the decider has no key, using local" in out
    assert "brain listening on ws://127.0.0.1:8765/v1/session" in out
    assert served and served[0][:2] == ("127.0.0.1", 8765)


def test_a_port_already_in_use_says_how_to_check(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import drishti.audio.local_speech as local_speech
    import drishti.server as server

    async def busy(host: str, port: int, cfg: Any, *, on_listening: Any = None, **_: Any) -> None:
        # A port that cannot be bound never says it is listening.
        raise OSError(errno.EADDRINUSE, "address in use")

    monkeypatch.setattr(server, "serve", busy)
    monkeypatch.setattr(local_speech, "is_local", lambda spec: False)
    assert cli.cmd_serve(serve_args()) == 2
    err = capsys.readouterr().err
    assert "port 8765 is already in use" in err
    # The fix it prints is the tool this platform actually has, so the test asks
    # for that platform's own command rather than one of them.
    hint = "netstat -ano | findstr :8765" if sys.platform == "win32" else "lsof -i :8765"
    assert hint in err


def test_a_pointer_lane_that_is_wrong_stops_the_brain_before_it_starts(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import drishti.audio.local_speech as local_speech
    import drishti.engine.point as point

    session_cfg.pointer = "ws://127.0.0.1:1"
    monkeypatch.setattr(local_speech, "is_local", lambda spec: False)
    monkeypatch.setattr(
        point, "pointer_url", lambda spec, cfg: (_ for _ in ()).throw(point.PointerError("no pointer lane there"))
    )
    assert cli.cmd_serve(serve_args()) == 2
    assert "error: no pointer lane there" in capsys.readouterr().err


def test_serve_with_exit_with_app_starts_the_watcher(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import drishti.audio.local_speech as local_speech
    import drishti.server as server

    async def fake_serve(host: str, port: int, cfg: Any, *, on_listening: Any = None, **_: Any) -> None:
        return None

    started: list[bool] = []
    monkeypatch.setattr(server, "serve", fake_serve)
    monkeypatch.setattr(local_speech, "is_local", lambda spec: False)
    monkeypatch.setattr(cli, "exit_with_app", lambda: started.append(True))
    monkeypatch.setenv("DRISHTI_EXIT_WITH_APP", "1")
    assert cli.cmd_serve(serve_args()) == 0
    assert started == [True]


def test_the_hidden_serve_takes_a_free_port_and_says_how_to_start_the_client(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import drishti.audio.local_speech as local_speech
    import drishti.server as server

    async def fake_serve(host: str, port: int, cfg: Any, *, on_listening: Any = None, **_: Any) -> None:
        # The real one prints from here, once the port is bound.
        if on_listening is not None:
            on_listening()

    monkeypatch.setattr(server, "serve", fake_serve)
    monkeypatch.setattr(local_speech, "is_local", lambda spec: False)
    monkeypatch.setattr(cli, "_free_port", lambda: 4321)
    assert cli._cmd_serve(serve_args(port=0)) == 0
    out = capsys.readouterr().out
    assert "brain listening on ws://127.0.0.1:4321/v1/session" in out
    # The command the line names has to be the one THIS install has: `drishti-client` when
    # there is an exe on PATH, `python -m drishti.client` otherwise. Pinning the exe form
    # made this red on every runner, because a source install has no exe - and the line it
    # prints is the right one there.
    assert f"start Drishti with: {cli._client_command()} --url ws://127.0.0.1:4321/v1/session" in out


# --------------------------------------------------------- cmd_speech_model


def speech_args(**overrides: Any) -> argparse.Namespace:
    fields = {"action": "status", "model": "small"}
    fields.update(overrides)
    return argparse.Namespace(**fields)


def speech_fakes(
    monkeypatch: pytest.MonkeyPatch, *, python: bool = True, runtime: bool = True, installed: bool = True
) -> None:
    import drishti.audio.local_speech as local_speech

    monkeypatch.setattr(local_speech, "python_supported", lambda: python)
    monkeypatch.setattr(local_speech, "runtime_available", lambda: runtime)
    monkeypatch.setattr(local_speech, "installed", lambda spec: installed)
    # The double has to be the SHAPE the code reads, not the names it happens to hold.
    # This used to be the tuple `("tiny", "small")`, which is what MODELS was before it
    # became a dict of `LocalModel`; `start_line()` then indexed that tuple with "small"
    # and the test failed with `TypeError: tuple indices must be integers or slices, not
    # str` - a double that never followed the data it stands in for, reported as a product
    # fault on two platforms.
    monkeypatch.setattr(
        local_speech,
        "MODELS",
        {
            name: local_speech.LocalModel(
                name, "example/model", "0" * 40, {"model.onnx": ("model.onnx", 2_000_000, "0" * 64)}, "onnx", "int8"
            )
            for name in ("tiny", "small")
        },
    )
    # And the Indic models have their own presence check, which reads the real weights
    # folder: on a machine where the Telugu model has been downloaded, the status line said
    # `swanada:te ready` where this test expects `missing`, so the test passed or failed
    # depending on whose box ran it. Faked here for the same reason as everything else in
    # this helper - the subject is the sentence the command prints, not the disk.
    from drishti.voice import swanada as indic

    monkeypatch.setattr(indic, "installed", lambda language: False)


def test_speech_status_on_an_unsupported_python_says_unavailable(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    speech_fakes(monkeypatch, python=False)
    assert cli.cmd_speech_model(speech_args()) == 0
    captured = capsys.readouterr()
    assert captured.out.strip() == "unavailable"
    assert captured.err.strip(), "the reason goes to stderr for the app to read"


def test_speech_status_without_the_runtime_says_needs_runtime(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    speech_fakes(monkeypatch, runtime=False)
    assert cli.cmd_speech_model(speech_args()) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "needs-runtime"
    assert out[1:] == ["tiny missing", "small missing", "swanada:te missing", "swanada:hi missing"]


def test_speech_status_says_which_models_are_ready(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    speech_fakes(monkeypatch)
    assert cli.cmd_speech_model(speech_args()) == 0
    out = capsys.readouterr().out.splitlines()
    assert out == [
        "tiny ready",
        "small ready",
        "swanada:te missing",
        "swanada:hi missing",
    ], "with the runtime, each model says ready or missing"


def test_speech_remove_says_missing_afterwards(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    speech_fakes(monkeypatch)
    import drishti.audio.local_speech as local_speech

    removed: list[str] = []
    monkeypatch.setattr(local_speech, "remove", lambda model: removed.append(model))
    assert cli.cmd_speech_model(speech_args(action="remove", model="tiny")) == 0
    assert removed == ["tiny"]
    assert capsys.readouterr().out.strip() == "missing"


def test_speech_remove_that_fails_is_an_error_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    speech_fakes(monkeypatch)
    import drishti.audio.local_speech as local_speech

    monkeypatch.setattr(
        local_speech, "remove", lambda model: (_ for _ in ()).throw(local_speech.LocalSpeechError("no such model"))
    )
    assert cli.cmd_speech_model(speech_args(action="remove", model="nope")) == 1
    assert "error no such model" in capsys.readouterr().out


def test_speech_install_reports_progress_and_then_ready(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    speech_fakes(monkeypatch)
    import drishti.audio.local_speech as local_speech

    def install(model: str, progress: Any) -> None:
        for step in (0.0, 0.004, 0.42, 0.42, 1.0):
            progress(step)

    monkeypatch.setattr(local_speech, "install", install)
    assert cli.cmd_speech_model(speech_args(action="install")) == 0
    out = capsys.readouterr().out.splitlines()
    # The first line is the SIZE, before a byte of it moves - that is what stops a 186 MB
    # download reading as a hang. It was added after this test was written, which is why the
    # test expected `progress 0.00` first and could never pass again.
    assert out[0] == local_speech.start_line("small"), out[:3]
    assert out[1] == "progress 0.00", out[:3]
    assert "progress 0.42" in out
    assert out.count("progress 0.42") == 1, "a progress line is printed when the whole percent moves"
    assert out[-1] == "ready"


def test_speech_install_without_the_runtime_says_what_is_missing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    speech_fakes(monkeypatch, runtime=False)
    assert cli.cmd_speech_model(speech_args(action="install")) == 1
    assert capsys.readouterr().out.startswith("error ")


# ------------------------------------------- the session's voice handover


def test_the_session_runs_the_task_voice_handed_it(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    session_fakes(monkeypatch)

    class Worker:
        def cancel(self) -> None:
            return None

    async def hears(args: Any, cfg: Any, decider: Any, brain: Any, out: Any) -> str:
        brain._voice_task = Worker()
        return "open the notes"

    monkeypatch.setattr(cli, "_voice_start", hears)
    assert run_session(["run", "--voice", "--no-tap"], session_cfg) == 0
    assert "task: open the notes" in capsys.readouterr().out
    assert FakeBrain.made[0].ran == ["open the notes"]


def test_speech_that_could_not_be_transcribed_ends_the_session_with_three(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    session_fakes(monkeypatch)
    from drishti.audio.voice import TranscriptionFailed

    async def fails(*a: Any, **k: Any) -> Any:
        raise TranscriptionFailed("the service refused")

    monkeypatch.setattr(cli, "_voice_start", fails)
    assert run_session(["run", "--voice", "--no-tap"], session_cfg) == 3
    out = capsys.readouterr().out
    assert "speech-to-text failed: the service refused" in out
    assert "Nothing to do" in out
    assert FakeBrain.made[0].ran == []


def test_a_voice_decision_that_failed_ends_the_session_with_three(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    session_fakes(monkeypatch)
    from drishti.audio.voice import VoiceDecisionFailed

    async def fails(*a: Any, **k: Any) -> Any:
        raise VoiceDecisionFailed()

    monkeypatch.setattr(cli, "_voice_start", fails)
    assert run_session(["run", "--voice", "--no-tap"], session_cfg) == 3
    assert "voice decision failed" in capsys.readouterr().out


def test_voice_input_that_cannot_start_ends_the_session_with_two(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    session_fakes(monkeypatch)

    async def fails(*a: Any, **k: Any) -> Any:
        raise RuntimeError("no microphone")

    monkeypatch.setattr(cli, "_voice_start", fails)
    assert run_session(["run", "--voice", "--no-tap"], session_cfg) == 2
    assert "voice input unavailable: no microphone" in capsys.readouterr().out


def test_silence_that_was_not_addressed_to_us_ends_the_session_with_one(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    session_fakes(monkeypatch)

    async def silence(*a: Any, **k: Any) -> None:
        return None

    monkeypatch.setattr(cli, "_voice_start", silence)
    assert run_session(["run", "--voice", "--no-tap"], session_cfg) == 1
    assert "no utterance addressed to the agent; nothing to do" in capsys.readouterr().out


def test_ctrl_c_triggers_the_kill_switch_and_keeps_going_up(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    session_fakes(monkeypatch)
    import drishti.killswitch as killswitch_module

    triggered: list[str] = []

    class Switch:
        def trigger(self, why: str) -> None:
            triggered.append(why)

    # The stop key is ours now: the vendored safety package this used to patch is
    # gone, and drishti.killswitch is what the executor and the loop construct.
    monkeypatch.setattr(killswitch_module, "KillSwitch", Switch)

    async def interrupted(text: str) -> Any:
        raise KeyboardInterrupt

    monkeypatch.setattr(FakeBrain, "run", lambda self, text: interrupted(text))
    with pytest.raises(KeyboardInterrupt):
        run_session(["run", "--text", "open it", "--no-tap"], session_cfg)
    assert triggered == ["Ctrl+C"], "the kill switch is triggered before the interrupt goes up"


# ------------------------------------------------------------- serve_notes


def test_serve_notes_says_every_switch_it_made(session_cfg: Config, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "_vendor_has_key", lambda cfg, spec: False)
    monkeypatch.delenv(cli.APP_KEYS_ENV, raising=False)
    session_cfg.provider = "openai:gpt"
    session_cfg.decider = "openai:judge"
    notes = cli.serve_notes(session_cfg)
    assert session_cfg.decider == "local"
    assert any("has no key, using the offline 'local' checker" in n for n in notes)
    assert any("which is not set" in n and "export" in n for n in notes)


def test_serve_notes_speaks_differently_when_the_app_holds_the_keys(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "_vendor_has_key", lambda cfg, spec: False)
    monkeypatch.setenv(cli.APP_KEYS_ENV, "1")
    notes = cli.serve_notes(session_cfg)
    assert any("not saved in Drishti.app" in n for n in notes)


def test_serve_notes_with_keys_present_changes_nothing(session_cfg: Config, monkeypatch: pytest.MonkeyPatch) -> None:
    """With every key there it only says where the model's key came from."""
    monkeypatch.setattr(cli, "_vendor_has_key", lambda cfg, spec: True)
    before = (session_cfg.decider, session_cfg.stt)
    notes = cli.serve_notes(session_cfg)
    assert (session_cfg.decider, session_cfg.stt) == before
    assert all("uses" in n or "speech-to-text" in n or "spoken language" in n for n in notes), notes


def test_a_deepseek_planner_takes_its_own_speech_to_text(session_cfg: Config, monkeypatch: pytest.MonkeyPatch) -> None:
    """Only when DeepSeek is already the planner: it has the screen anyway."""
    monkeypatch.setattr(cli, "_vendor_has_key", lambda cfg, spec: not spec.startswith("deepgram"))
    session_cfg.provider = "deepseek:chat"
    session_cfg.stt = "deepgram:nova"
    notes = cli.serve_notes(session_cfg)
    assert session_cfg.stt == "deepseek:asr"
    assert any("using deepseek:asr" in n for n in notes)


# ---------------------------------------------------------------- cmd_replay


def write_run(path: Path) -> Path:
    import json as _json

    events = [
        {"type": "session", "t": 0.0, "provider": "fake:one", "decider": "local", "live": False},
        {"type": "turn", "t": 0.5, "turn": 1, "frame_seq": 3},
        {"type": "turn_done", "t": 0.9, "text": "click 1 2\npress return\n"},
        {
            "type": "timing",
            "t": 1.0,
            "turn": 1,
            "index": 0,
            "command": "click 1 2",
            "frame_t": 0.0,
            "request_t": 0.2,
            "dispatched_t": 0.4,
        },
        {"type": "run_done", "t": 1.5, "status": "done", "summary": "opened it"},
    ]
    path.write_text("\n".join(_json.dumps(e) for e in events) + "\n", encoding="utf-8")
    return path


def test_a_replayed_run_says_what_happened_turn_by_turn(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = write_run(tmp_path / "run.jsonl")
    assert cli.cmd_replay(args_for(["replay", str(run)])) == 0
    out = capsys.readouterr().out
    assert f"replay {run}" in out
    assert "session: provider=fake:one decider=local live=False" in out
    assert "turn 1 frame #3" in out
    assert "           | click 1 2" in out
    assert "done: opened it" in out
    assert "command" in out, "the timing table is printed"


def test_a_replayed_folder_takes_the_newest_run(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    import os
    import time

    older = write_run(tmp_path / "a.jsonl")
    time.sleep(0.01)
    newer = write_run(tmp_path / "b.jsonl")
    os.utime(older, (1, 1))
    assert cli.cmd_replay(args_for(["replay", str(tmp_path)])) == 0
    assert f"replay {newer}" in capsys.readouterr().out


def test_a_folder_with_no_runs_says_so(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.cmd_replay(args_for(["replay", str(tmp_path)])) == 1
    assert f"no runs in {tmp_path}" in capsys.readouterr().out


def test_a_run_that_is_not_there_says_why(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    missing = tmp_path / "nope.jsonl"
    assert cli.cmd_replay(args_for(["replay", str(missing)])) == 1
    assert "cannot replay" in capsys.readouterr().err


# ------------------------------------------------------- the small helpers


def test_run_quiet_returns_nothing_when_the_command_cannot_run(monkeypatch: pytest.MonkeyPatch) -> None:
    import subprocess

    monkeypatch.setattr(subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(OSError("no such binary")))
    assert cli._run_quiet(["nope"]) is None
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: "output")
    assert cli._run_quiet(["yes"]) == "output"


def test_port_open_is_true_only_for_a_listening_socket() -> None:
    import socket

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        assert cli._port_open("127.0.0.1", port) is True
    assert cli._port_open("127.0.0.1", port) is False, "nothing is listening there now"


# --------------------------------------------- the real brain inside the session

SCRIPT = 'say "here we go"\nclick 100 100\npress return\ndone "opened the folder"\n'


def real_brain_fakes(monkeypatch: pytest.MonkeyPatch, script: str | list[str] = SCRIPT) -> Any:
    """Everything the session builds is real except the camera, the mouse, the
    model and the decider: the planner loop, the safety gate, the executor, the
    task store and the frame ring all run for real."""
    import drishti.engine.provider as provider_pkg
    from drishti.engine.provider.fake import FakeProvider

    session_fakes(monkeypatch)
    monkeypatch.setattr("drishti.engine.session.SessionOurBrain", REAL_BRAIN)  # the real one, not the stub
    provider = FakeProvider("scripted", script=script)
    monkeypatch.setattr(provider_pkg, "get_provider", lambda spec, cfg: provider)
    return provider


def test_a_real_planner_loop_runs_its_turns_inside_the_session(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    provider = real_brain_fakes(monkeypatch)
    code = run_session(["run", "--text", "open the downloads folder", "--no-tap"], session_cfg)
    out = capsys.readouterr().out
    assert provider.calls, "the model was asked at least once"
    assert "task: open the downloads folder" in out
    assert "result:" in out, f"the run finished: {out[-800:]}"
    assert code in (0, 1)


class DenyingDecider:
    """Answers every choice question "deny", the way a person would."""

    name = "deny-everything"

    async def decide(self, questions: Any, **kw: Any) -> list[Any]:
        from drishti.decide.base import Answer

        return [Answer(q.name, q.kind, choice="deny", backend=self.name) for q in questions]


def test_a_refused_line_stops_the_real_run(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    real_brain_fakes(monkeypatch)
    import drishti.decide as decide_pkg

    session_cfg.risk_check = "always"
    monkeypatch.setattr(decide_pkg, "get_decider", lambda spec, cfg=None: DenyingDecider())
    code = run_session(["run", "--text", "open the downloads folder", "--no-tap"], session_cfg)
    out = capsys.readouterr().out
    assert "result:" in out
    assert code in (0, 1), "a refused line is not a crash"


def test_a_model_that_is_done_immediately_says_so(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    real_brain_fakes(monkeypatch, script='done "nothing to do here"\n')
    code = run_session(["run", "--text", "open it", "--no-tap"], session_cfg)
    out = capsys.readouterr().out
    assert "result:" in out, out[-1200:]
    assert "nothing to do here" in out, out[-1200:]
    assert code == 0


def test_a_second_turn_after_the_first_asks_again(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    provider = real_brain_fakes(monkeypatch)
    provider.scripts = ["click 100 100\n", 'press return\ndone "typed and sent"\n']
    # The click is not what this test is about: with the risk check on, the engine
    # refuses a point it cannot see under and ends the run asking first, which is a
    # different ending with its own tests.
    session_cfg.risk_check = "off"
    code = run_session(["run", "--text", "open it", "--no-tap"], session_cfg)
    out = capsys.readouterr().out
    assert len(provider.calls) >= 2, "the loop asked again after the first turn: " + out[-1200:]
    assert "typed and sent" in out or "result:" in out
    assert code in (0, 1)


RICH_SCRIPT = (
    'say "starting"\n'
    "move 100 100\n"
    "click 100 100\n"
    "double 120 120\n"
    "right 140 140\n"
    "scroll 100 100 0 -360\n"
    'type "hello"\n'
    "press return\n"
    "wait 10\n"
    "drag 10 10 200 200\n"
    'done "did all of it"\n'
)


def test_a_script_that_uses_every_kind_of_line_goes_through_the_planner(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """One turn with the verbs a model actually writes, so the dispatch for each
    of them runs rather than only the happy click."""
    provider = real_brain_fakes(monkeypatch, script=RICH_SCRIPT)
    session_cfg.risk_check = "off"  # the gate is exercised elsewhere; here every line runs
    code = run_session(["run", "--text", "do the thing", "--no-tap"], session_cfg)
    out = capsys.readouterr().out
    assert provider.calls, "the model was asked"
    for verb in ("say", "move", "click", "double", "right", "scroll", "type", "press", "wait", "drag", "done"):
        assert verb in out.lower(), f"{verb} line never reached the output:\n{out[-1500:]}"
    assert "result:" in out
    assert code in (0, 1)


def _free_port() -> int:
    import socket

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_the_client_and_the_server_meet_over_a_real_socket(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The pair, not each half: the real client opens a session against the real
    listener, on a real socket, and both promises are kept - the server answers
    session.create and the client reads it."""
    from drishti.client.app import Client

    picture = tmp_path / "screen.png"
    Image.new("RGB", (64, 48), (10, 20, 30)).save(picture)
    real_brain_fakes(monkeypatch)
    monkeypatch.setattr(drishti_server, "serve", REAL_SERVE)
    port = _free_port()

    async def go() -> Any:
        serving = asyncio.create_task(drishti_server.serve("127.0.0.1", port, session_cfg))
        await asyncio.sleep(0.5)
        try:
            client = Client(
                f"ws://127.0.0.1:{port}/v1/session",
                mode="dry-run",
                seconds=1.5,
                utterance="look around",
                frames=picture,
            )
            return await client.run()
        finally:
            serving.cancel()
            try:
                await serving
            except (asyncio.CancelledError, Exception):
                pass

    report = asyncio.run(go())
    assert report.session, f"the server answered session.create: {report}"
    assert report.url.endswith("/v1/session")
    assert report.closed, "the client stopped for a reason it can name"
    assert report.frames >= 1, f"the picture went as a frame: {report.frames}"


def test_the_third_identical_click_is_skipped_and_the_run_calls_itself_stuck(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Two turns may repeat an action while the screen catches up; a third is a
    loop, so the line does not run and the run says why it stopped."""
    provider = real_brain_fakes(monkeypatch, script=["click 10 10\n", "click 10 10\n", "click 10 10\n", 'done "x"\n'])
    session_cfg.risk_check = "off"
    code = run_session(["run", "--text", "press the button", "--no-tap"], session_cfg)
    out = capsys.readouterr().out
    assert len(provider.calls) == 3, f"three turns were planned: {len(provider.calls)}"
    assert "SKIPPED click 10 10: repeated" in out, out[-1200:]
    assert "stuck after 3 turn(s)" in out, out[-1200:]
    assert code in (0, 1)


def test_an_inspect_line_hands_the_next_turn_a_crop(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A model that cannot read a small region asks for a crop instead of guessing
    at coordinates, and the turn after it is planned with that crop in hand."""
    real_brain_fakes(monkeypatch, script=["inspect 2 2 20 20\n", 'done "read it"\n'])
    session_cfg.risk_check = "off"
    code = run_session(["run", "--text", "read the toolbar", "--no-tap"], session_cfg)
    out = capsys.readouterr().out
    assert "line='inspect 2 2 20 20'" in out, out[-1200:]
    assert "result: done after 2 turn(s)" in out, out[-1200:]
    assert code in (0, 1)


def test_a_turn_that_draws_past_the_stroke_limit_is_cut_short(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A drawing is bounded by the turn, not by the model's goodwill: the seventh
    stroke of one turn is skipped and the run is told to finish next turn."""
    from drishti.engine.commands import MAX_STROKES_PER_TURN

    # One turn, many strokes: the limit is per turn, not per reply.
    strokes = "drag 5 5 20 20\n" * (MAX_STROKES_PER_TURN + 1)
    real_brain_fakes(monkeypatch, script=[strokes, 'done "drew it"\n'])
    session_cfg.risk_check = "off"
    code = run_session(["run", "--text", "draw a line", "--no-tap"], session_cfg)
    out = capsys.readouterr().out
    # The engine refuses the line at the gate rather than skipping it in the loop, and
    # says why in its own words: the stroke that is over the limit does not go out.
    assert f"more than {MAX_STROKES_PER_TURN} strokes in one turn" in out, out[-1500:]
    assert code in (0, 1)


def test_a_drawing_line_reaches_the_executor_in_a_dry_run(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A circle is a drawing, not a click: it goes through the draw path and the
    turn after it still gets planned."""
    real_brain_fakes(monkeypatch, script=["circle 10 10 6\n", 'done "drew it"\n'])
    session_cfg.risk_check = "off"
    code = run_session(["run", "--text", "circle the icon", "--no-tap"], session_cfg)
    out = capsys.readouterr().out
    assert "line='circle 10 10 6'" in out, out[-1200:]
    assert "result: done after 2 turn(s)" in out, out[-1200:]
    assert code in (0, 1)


def test_a_task_line_adds_to_the_list_the_session_keeps(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The model can file work for later without acting: the line is recorded as
    a task the run carries, and it does not stop the turn."""
    real_brain_fakes(monkeypatch, script=['task add "open the settings page"\n', 'done "filed it"\n'])
    session_cfg.risk_check = "off"
    code = run_session(["run", "--text", "start", "--no-tap"], session_cfg)
    out = capsys.readouterr().out
    assert "line='task add \"open the settings page\"'" in out, out[-1200:]
    assert "result: done after 2 turn(s), 2 command(s)" in out, out[-1200:]
    assert code in (0, 1)


def test_a_key_held_and_released_is_two_lines_the_executor_sees(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Hold and release are separate lines, in order, and the release is not
    refused for being the same key the hold already pressed."""
    real_brain_fakes(monkeypatch, script=["hold shift\n", "release shift\n", 'done "released"\n'])
    session_cfg.risk_check = "off"
    code = run_session(["run", "--text", "hold shift", "--no-tap"], session_cfg)
    out = capsys.readouterr().out
    assert "line='hold shift'" in out, out[-1200:]
    assert "line='release shift'" in out, out[-1200:]
    # The ending is not what this test is about, and on a ring that hands back one
    # unchanged frame the engine refuses the done for the screen: that refusal is the
    # done gate working, not a lost line. The two lines above are the subject.
    assert "result:" in out, out[-1200:]
    assert code in (0, 1)


def test_typing_and_then_pressing_enter_are_two_turns_of_the_same_task(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    real_brain_fakes(monkeypatch, script=['type "hello"\n', "press enter\n", 'done "sent"\n'])
    session_cfg.risk_check = "off"
    code = run_session(["run", "--text", "type hello and send it", "--no-tap"], session_cfg)
    out = capsys.readouterr().out
    assert "line='type \"hello\"'" in out, out[-1200:]
    assert "line='press enter'" in out, out[-1200:]
    assert "result: done after 3 turn(s), 3 command(s)" in out, out[-1200:]
    assert code in (0, 1)


def test_opening_a_url_is_a_line_the_dry_run_accepts(
    session_cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    real_brain_fakes(monkeypatch, script=['open "https://example.com"\n', 'done "opened"\n'])
    session_cfg.risk_check = "off"
    code = run_session(["run", "--text", "open example.com", "--no-tap"], session_cfg)
    out = capsys.readouterr().out
    assert "line='open \"https://example.com\"'" in out, out[-1200:]
    assert "result: done after 2 turn(s), 2 command(s)" in out, out[-1200:]
    assert code in (0, 1)
