"""Our client, against a real brain, over the protocol's own socket.

The brain here is the real one (`drishti serve`) with a scripted model, and the
client is the one a person launches. What this proves: the client creates a
session the brain accepts, offers only the modes it can carry out, and answers
every line it is sent. A dry run is used on purpose - this box has no desktop, and
a test that claimed to have typed into Notepad from Linux would be a lie.

Two tests cover the two endings. The client sends one picture (`--frames`) and
resends it, so nothing is ever captured after the task starts and the brain ends
the run unverified rather than claiming a done no picture supports. The done path
is covered next to it with a real change: two pictures, the second one different
and captured later, which is the case the pair exists for.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests.brainport import builtin_open_line, cache_without_installed_apps

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
LISTENING = re.compile(r"ws://127\.0\.0\.1:(\d+)/v1/session")
PLAN = 'open "Notepad"\ntype "hello"\ndone "opened Notepad and typed hello"\n'


def start(tmp_path: Path) -> tuple[subprocess.Popen[bytes], Path, object]:
    log = tmp_path / "brain.log"
    script = tmp_path / "plan.txt"
    script.write_text(PLAN, encoding="utf-8")
    env = dict(os.environ)
    env["DRISHTI_ENGINE"] = "ours"
    env["DRISHTI_FAKE_SCRIPT_FILE"] = str(script)
    data_dir = tmp_path / "data"
    cache_without_installed_apps(data_dir)
    env["DRISHTI_DATA_DIR"] = str(data_dir)
    # The brain now keeps its task store in the data folder, so a run that does not say
    # where that is reads and writes the person's own ~/.drishti: this file would leave
    # its "open Notepad" in his queue, and the next test would start with it already
    # there (an active task from the previous test makes the new one queue instead of
    # take the slot). Each test gets its own folder.
    env["DRISHTI_HOME"] = str(tmp_path / "home")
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
    """The brain's address once its port accepts a connection, not just its log line."""
    from tests.brainport import ready_url

    return ready_url(log, seconds)


def stop(proc: subprocess.Popen[bytes], handle: object) -> None:
    proc.terminate()
    try:
        proc.wait(timeout=20)
    except subprocess.TimeoutExpired:
        proc.kill()
    handle.close()  # type: ignore[attr-defined]


def a_picture(tmp_path: Path) -> str:
    """A frame to send: the brain will not plan without one, and this box has no screen."""
    from PIL import Image

    path = tmp_path / "screen.png"
    Image.new("RGB", (640, 360), (200, 200, 200)).save(path)
    return str(path)


def client_json(url: str, *extra: str, seconds: float = 45.0) -> dict[str, object]:
    env = dict(os.environ)
    path = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(SRC) + (os.pathsep + path if path else "")
    done = subprocess.run(
        [sys.executable, "-m", "drishti", "client", "--url", url, "--json", *extra],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=seconds,
    )
    assert done.returncode == 0, f"exit {done.returncode}\nstdout={done.stdout[-2000:]}\nstderr={done.stderr[-2000:]}"
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_the_client_carries_the_session_and_answers_every_line(tmp_path: Path) -> None:
    proc, log, handle = start(tmp_path)
    try:
        url = url_from(log)
        assert url is not None, log.read_text(encoding="utf-8", errors="replace")[-2000:]
        report = client_json(
            url,
            "--mode",
            "dry-run",
            "--frames",
            a_picture(tmp_path),
            "--utterance",
            "open Notepad",
            "--exit-when-done",
            "--seconds",
            "20",
        )
        lines = [str(command["line"]) for command in report["commands"]]  # type: ignore[union-attr]
        # The brain sends the lines it decides on, and this run decided one. What
        # this asserts is the client's side of the contract: every line it was sent
        # was carried out and acknowledged, none was dropped.
        assert lines == [builtin_open_line("Notepad")], report
        assert all(command["ok"] for command in report["commands"]), report  # type: ignore[union-attr]
        assert all(command["via"] == "dry-run" for command in report["commands"]), report  # type: ignore[union-attr]
        # One picture, resent: every frame carries the time it was made, and that is
        # before the task started, so no frame was captured after the task began and
        # nothing on screen can be checked. The run ends unverified and says so - a
        # done here would be a done nothing on screen supports. The test after this
        # one covers the done path with a picture that really is newer.
        titles = [task["title"] for task in report["tasks"] if task["state"] == "done"]  # type: ignore[union-attr]
        assert titles == [], report
        unverified = [task["title"] for task in report["tasks"] if task["state"] == "unverified"]  # type: ignore[union-attr]
        assert unverified == ["open Notepad"], report
        assert "state=no-newer-frame" in log.read_text(encoding="utf-8", errors="replace"), (
            "the brain ended the run without saying the picture was never newer than the task"
        )
        # The client leaves when the last task finishes, and this one finished
        # unverified, so there was no done to leave on: it stayed for its own window
        # and closed on the clock. That is the client being honest too - it did not
        # report a finish that never came.
        assert report["closed"] == "time", report
        # It offered only what this run can carry out: this client was started with
        # --mode dry-run and without --desktop, so it has no actor to drive with and
        # offers dry-run alone on every platform (cli.py: actor = desktop_actor() if
        # (args.desktop or args.mode != "dry-run") else None).
        assert report["modes"] == ["dry-run"], report
        # A capability describes what this client can do, so this expectation follows the
        # environment on purpose: reading needs the accessibility extra (uiautomation,
        # installed here or not) and no actor, while writing into the person's field needs
        # an actor, which a dry run without --desktop does not have on any platform. The
        # old expectation was [] everywhere, which held on linux only because there is no
        # Windows selection source to build: it described the machine the job ran on.
        reader = sys.platform == "win32" and importlib.util.find_spec("uiautomation") is not None
        assert ("selection.read" in report["capabilities"]) is reader, report
        assert "selection.replace" not in report["capabilities"], report
    finally:
        stop(proc, handle)


def test_a_windows_dry_run_client_offers_no_replace_and_no_border(monkeypatch) -> None:
    """The Windows branch, simulated on every platform so the linux jobs see it too.

    A win32 client with no injected source built a Windows selection source from the
    platform name alone, and the constructor opened the driving border before it looked
    at whether it had an actor, then reached for `.driving` on whatever dispatcher it
    was handed. On a box with a display that is a window nobody asked for; the linux
    jobs never saw either half because neither branch runs there.
    """
    from types import SimpleNamespace

    from drishti import driving as drive_module
    from drishti.client import app as app_module
    from drishti.client.app import Client
    from drishti.engine import selectionwire

    opened: list[str] = []

    class Border:
        def show(self, words: str) -> None:
            pass

        def hide(self) -> None:
            pass

        def close(self) -> None:
            pass

    def make() -> Border:
        opened.append("border")
        return Border()

    monkeypatch.setattr(app_module, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(drive_module, "open_border", make)

    from drishti.client import selection as selection_module

    def reader(installed: bool) -> None:
        monkeypatch.setattr(selection_module.WindowsSelection, "can_read", lambda self: installed)

    # Without the accessibility extra there is nothing this client can read, and with no
    # actor it has nothing to write with either: of the desktop abilities it advertises
    # none. `routines` is not a desktop ability - it is the local file this client keeps,
    # which a dry-run client on a box with no actor has as much as any other - so it is
    # the one entry here that does not follow the rule above.
    reader(False)
    idle = Client("ws://127.0.0.1:9/v1/session", dispatcher=object())  # type: ignore[arg-type]
    assert opened == [], "a client with no actor opened the driving border"
    assert idle.lamp is None
    assert idle.capabilities() == ["routines"], idle.capabilities()

    # A reader but still no actor: reading is honest, writing is not.
    reader(True)
    reading = Client("ws://127.0.0.1:9/v1/session", dispatcher=object())  # type: ignore[arg-type]
    assert reading.capabilities() == [selectionwire.CAPABILITY_READ, "routines"], reading.capabilities()

    # The extra is installed: a read without an actor is still only a read.
    busy = SimpleNamespace(actor=object(), driving=None)
    reader(False)
    blind = Client("ws://127.0.0.1:9/v1/session", dispatcher=busy)  # type: ignore[arg-type]
    assert opened == ["border"], "an actor's border is still opened"
    assert blind.capabilities() == ["routines"], blind.capabilities()

    # An actor and a reader: both halves, and the border is what it writes behind.
    reader(True)
    driving_client = Client("ws://127.0.0.1:9/v1/session", dispatcher=SimpleNamespace(actor=object(), driving=None))  # type: ignore[arg-type]
    assert driving_client.capabilities() == [
        selectionwire.CAPABILITY_READ,
        selectionwire.CAPABILITY_REPLACE,
        "routines",
    ], driving_client.capabilities()


def test_a_picture_taken_after_the_task_started_lets_it_finish(tmp_path: Path) -> None:
    """The done path, on a real change: two pictures, the second one newer and different.

    The same brain and the same script as the test above, driven over the protocol's
    socket instead of through `--frames`, because one file cannot be two pictures.
    The first frame is the screen the task starts on; the second is a different
    picture the client captured after the task started, which is the evidence the
    change check needs to call the task done.
    """
    from drishti.harness import Harness, jpeg_bytes

    proc, log, handle = start(tmp_path)
    try:
        url = url_from(log)
        assert url is not None, log.read_text(encoding="utf-8", errors="replace")[-2000:]

        async def drive() -> object:
            harness = Harness(url, mode="dry-run")
            await harness.open()
            try:
                await harness.frame(jpeg_bytes(200))
                await harness.say("open Notepad")
                # The task is visible before the open; only a post-command frame
                # can prove the thing it did changed the screen.
                await harness.pump(seconds=20.0, stop_when=lambda res: bool(res.tasks and res.commands))
                assert harness.result.tasks, "the brain never started a task"
                assert harness.result.commands, "the brain never sent the open line"
                await harness.frame(jpeg_bytes(40), captured=time.time())
                await harness.pump(
                    seconds=25.0,
                    stop_when=lambda res: bool(res.done_titles)
                    or any(task.get("state") == "unverified" for task in res.tasks),
                )
            finally:
                await harness.close()
            return harness.result

        result = asyncio.run(drive())
        assert result.done_titles == ["open Notepad"], (result.states, result.errors)  # type: ignore[attr-defined]
        assert not result.errors, result.errors  # type: ignore[attr-defined]
    finally:
        stop(proc, handle)


def test_the_client_will_not_offer_a_mode_it_cannot_carry_out(tmp_path: Path) -> None:
    """A drive session on a box with no desktop: said before the socket opens."""
    if sys.platform == "win32":
        pytest.skip(
            "this asserts the refusal off Windows: a Windows box has a desktop, so a drive "
            "session is carried out there and there is no refusal to see"
        )
    proc, log, handle = start(tmp_path)
    try:
        url = url_from(log)
        assert url is not None, log.read_text(encoding="utf-8", errors="replace")[-2000:]
        env = dict(os.environ)
        path = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = str(SRC) + (os.pathsep + path if path else "")
        done = subprocess.run(
            [sys.executable, "-m", "drishti", "client", "--url", url, "--mode", "drive", "--json"],
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert done.returncode == 1, f"stdout={done.stdout[-2000:]}\nstderr={done.stderr[-2000:]}"
        # His words, not ours: the fact is that this machine cannot be controlled,
        # and the sentence says what he loses by staying rather than naming modes.
        assert "cannot be controlled by Drishti" in done.stdout, done.stdout
        assert "nothing here can be clicked" in done.stdout, done.stdout
        assert "cannot offer" not in done.stdout, done.stdout
    finally:
        stop(proc, handle)


def test_a_hung_command_cannot_keep_the_client_alive(monkeypatch: object) -> None:
    """The pump checks the clock between events, so a dispatcher call that never
    returns used to keep the process alive past its time - on a CI runner the exe
    was still running when the job was cancelled. The client now always exits."""
    import asyncio
    import time


    from drishti.client.app import Client

    class Wire:
        async def send(self, *args: object, **kwargs: object) -> None:
            return None

        async def close(self) -> None:
            return None

    class Hanging:
        async def run(self, cmd: dict[str, object]) -> object:
            await asyncio.sleep(3600)
            raise AssertionError("unreachable")

    async def fake_open(self: Client, timeout: float = 10.0) -> dict[str, object]:
        self._ws = Wire()
        self.report.session = {"brain": "fake"}
        return self.report.session

    async def fake_next(self: Client) -> dict[str, object]:
        return {"type": "computer.commands", "data": {"cmds": [{"line": "click 1 1", "cmd_id": "1"}]}}

    monkeypatch.setattr(Client, "open", fake_open)  # type: ignore[attr-defined]
    monkeypatch.setattr(Client, "_next", fake_next)  # type: ignore[attr-defined]

    client = Client("ws://127.0.0.1:1/v1/session", mode="drive", dispatcher=Hanging(), seconds=0.2)  # type: ignore[arg-type]
    started = time.monotonic()
    report = asyncio.run(client.run())
    took = time.monotonic() - started
    assert took < 10.0, took
    assert "time" in report.closed, report.closed


def test_a_blocked_command_cannot_keep_the_client_alive(tmp_path: Path) -> None:
    """A synchronous call that never returns cannot hold the process past its time.

    The pump's asyncio bound cannot interrupt a blocking call: one injection call
    that never returns holds the thread, so the loop never reaches its own timeout.
    The client arms a thread that ends the process instead, and this is that thread
    with a command that is a plain sleep, which no cancellation reaches.
    """
    script = tmp_path / "blocked.py"
    script.write_text(
        "import time\n"
        "from drishti.client.app import Client\n"
        "client = Client('ws://127.0.0.1:1/v1/session', mode='dry-run', platform='windows', seconds=0.2)\n"
        "client.EXIT_MARGIN = 0.3\n"
        "client.arm_deadline()\n"
        "time.sleep(30)\n",
        encoding="utf-8",
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC)
    started = time.monotonic()
    done = subprocess.run([sys.executable, str(script)], env=env, capture_output=True, text=True, timeout=25)
    elapsed = time.monotonic() - started
    assert done.returncode == 3, (done.returncode, done.stdout, done.stderr)
    assert elapsed < 10, elapsed
    assert "still in flight" in done.stdout


def test_a_bare_run_acts_and_planning_has_to_be_asked_for() -> None:
    """A plain run does the real thing: dry-run is a mode you name, not the default.

    The default was dry-run, so a person who unzipped the download and ran the exe got
    a program that planned every instruction and sent nothing, with no sign it was
    pretending. That is the same failure as a stop reason that claims more than it
    measured, and it is now pinned here.
    """
    from drishti.client.__main__ import parse

    assert parse([]).mode == "background"
    assert parse(["--mode", "dry-run"]).mode == "dry-run"


class _CanDrive:
    """A dispatcher that can act on the screen but has no app to act in."""

    actor = object()
    drawings = None


def test_background_without_an_app_asks_for_the_app_and_not_for_a_machine() -> None:
    """A bare run on a machine that can drive: the missing thing is the app, and the
    sentence has to say so. It used to say the machine could not do it, which is false
    about a machine that offers drive, and that is what a runner read."""
    from drishti.client import trouble
    from drishti.client.app import Client

    client = Client(
        "ws://127.0.0.1:1/v1/session",
        mode="background",
        dispatcher=_CanDrive(),  # type: ignore[arg-type]
        platform="windows",
    )
    with pytest.raises(trouble.Refused) as refused:
        asyncio.run(client.open())
    said = refused.value.sentence
    assert "--target-app" in said, said
    assert "cannot do that on this machine" not in said, said
    assert "cannot be controlled" not in said, said
