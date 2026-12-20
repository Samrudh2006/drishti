"""A task from the installed client's serve path, not the `drishti run` CLI."""

from __future__ import annotations

import asyncio
import os
import shutil
import socket
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from drishti.config import Config
from drishti.engine import local_llm
from drishti.server.dispatch import DryRunOnly, MissingKey
from drishti.server.session import Session


def _a_short_socket_dir() -> Path:
    """A directory short enough that a unix socket can be bound inside it.

    macOS refuses a bind whose path is over 104 bytes. pytest's `tmp_path` lives under
    `/private/var/folders/.../pytest-of-runner/pytest-N/<test name>0`, which is longer than
    that before a filename is added, so the macos job failed with `OSError: AF_UNIX path
    too long` before the test's own subject ran. `TMPDIR` can be long for the same reason,
    so the socket gets a directory of its own in the shortest temp root the platform has.
    The product's socket is `~/.drishti/control-<port>` and is never this long; only the
    test's scratch path was.
    """
    root = "/tmp" if os.path.isdir("/tmp") else tempfile.gettempdir()
    return Path(tempfile.mkdtemp(prefix="dr-", dir=root))


@pytest.fixture()
def short_control_path() -> Iterator[Path]:
    """Where this test binds its control socket, short enough to bind anywhere."""
    directory = _a_short_socket_dir()
    try:
        yield directory / "control"
    finally:
        shutil.rmtree(directory, ignore_errors=True)


@pytest.mark.parametrize(
    "provider, env", [("openrouter:google/x", "OPENROUTER_API_KEY"), ("claude:x", "ANTHROPIC_API_KEY")]
)
@pytest.mark.parametrize(
    "has_key, has_local, named, expected",
    [
        (False, True, False, "local"),
        (False, False, False, "missing"),
        (True, True, False, "hosted"),
        (False, True, True, "local"),
        (True, True, True, "pair"),
    ],
)
def test_session_start_uses_the_selected_planner(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    provider: str,
    env: str,
    has_key: bool,
    has_local: bool,
    named: bool,
    expected: str,
) -> None:
    cfg = Config(provider=provider, decider="local", data_dir=str(tmp_path))
    cfg.local_when_no_key = True
    local = "ollama:qwen3-vl:8b"
    if named:
        cfg.local_llm = local
    for key_envs in cfg.key_envs.values():
        for key_env in key_envs:
            monkeypatch.delenv(key_env, raising=False)
    if has_key:
        monkeypatch.setenv(env, "test-key-not-used-for-network")
    probes: list[str] = []
    planners: list[Any] = []

    def probe(spec: str, config: Config) -> local_llm.LocalState:
        assert config is cfg
        probes.append(spec)
        return local_llm.LocalState("ready", ("qwen3-vl:8b",)) if has_local else local_llm.LocalState("not running", ())

    async def consent(*_: Any) -> None:
        pass

    async def plan(brain: Any, *_: Any) -> None:
        planners.append(brain.provider)

    def no_gpu_check() -> local_llm.Device:
        assert expected != "hosted", "an available hosted key must not trigger local discovery"
        return local_llm.Device("test", None, "test")

    monkeypatch.setattr(local_llm, "probe", probe)
    monkeypatch.setattr(local_llm, "device", no_gpu_check)

    async def exercise() -> None:
        session = Session(cfg, ws=None)
        monkeypatch.setattr(session, "require_consent", consent)
        monkeypatch.setattr(session, "start_capture", lambda _: None)
        monkeypatch.setattr(session, "plan", plan)
        try:
            if expected == "missing":
                with pytest.raises(MissingKey) as caught:
                    await session.start("Read the status shown in the active window", user=True)
                assert f"set {env}" in str(caught.value)
                assert "install" in str(caught.value).lower() and "`drishti local`" in str(caught.value)
                assert not planners
                assert not session.tasks.list()
            else:
                row = await session.start("Read the status shown in the active window", user=True)
                assert row["origin"] == "user"
                await session.job
                assert len(planners) == 1
                selected = planners[0]
                if expected == "local":
                    assert selected.name == local
                elif expected == "pair":
                    assert isinstance(selected, local_llm.LocalFirst)
                    assert selected.local.name == local
                    assert selected.hosted.name.startswith(("openrouter:", "anthropic:"))
                else:
                    assert selected.name.startswith(("openrouter:", "anthropic:"))
        finally:
            await session.close()

    asyncio.run(exercise())
    assert len(probes) == (0 if expected == "hosted" else 1)


async def wait_until_accepting(port: int, *, attempts: int = 100) -> None:
    """Dial until the socket accepts, then let the test dial for real.

    `on_listening` fires when the server has its socket, which on a loaded runner can be
    before it is accepting: three parametrisations of the consent test below died on
    ConnectionRefusedError to 127.0.0.1:<port> in one macOS job while the other three
    passed in the same job. Waiting for a connection that succeeds is the difference
    between a test that races the server and one that waits for it. Widening the client's
    own timeout would only hide the next real refusal behind a longer wait.
    """
    for _ in range(attempts):
        try:
            _, writer = await asyncio.open_connection("127.0.0.1", port)
        except OSError:
            await asyncio.sleep(0.02)
            continue
        writer.close()
        try:
            await writer.wait_closed()
        except OSError:
            pass
        return
    pytest.fail(f"the server never accepted a connection on 127.0.0.1:{port}")


@pytest.mark.parametrize("action", ["approve", "decline", "typed-stop", "spoken-stop", "stale-yes", "disconnect"])
def test_a_client_can_answer_the_screen_consent_question_over_the_wire(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, short_control_path: Path, action: str
) -> None:
    from contextlib import suppress
    from io import BytesIO

    from PIL import Image

    from drishti import server
    from drishti.server import session as session_module
    from drishti.cli import serve_notes
    from drishti.client.app import Client
    from drishti.client.dispatch import Dispatcher
    from drishti.engine import consent
    from drishti.engine.provider._http import aclose_all
    from tests.local_ollama import FakeOllama, config_for, only_loopback
    from tests.test_client_brainhost import free_port, url

    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    blocked = only_loopback(monkeypatch)
    monkeypatch.delenv(consent.ENV, raising=False)
    monkeypatch.setattr(consent, "ANSWER_S", 0.3 if action == "stale-yes" else 4.0)
    if action == "spoken-stop":

        class StopRecognizer:
            async def transcribe(self, *_: Any) -> str:
                return "stop now"

        monkeypatch.setattr(session_module, "make_stt", lambda *_: StopRecognizer())
        monkeypatch.setattr(session_module, "heard_speech", lambda *_: True)
    monkeypatch.setattr(server, "socket_path", lambda _: short_control_path)
    monkeypatch.setattr(Session, "_elements_read", lambda *args, **kwargs: [])  # no real desktop in this test
    reply = 'say "the local model answered"\ndone "read the status"\n'
    with FakeOllama(models=("qwen3-vl:8b",), replies=(reply,)) as ollama:
        cfg = config_for(
            ollama,
            data_dir=str(tmp_path),
            runs_dir=str(tmp_path / "runs"),
            stt="whisper-local",
            done_needs_change=False,  # the test supplies one still frame and does not act
        )
        serve_notes(cfg)  # the launch command's offline safety checker fallback

        async def exchange() -> list[dict[str, Any]]:
            port = free_port()
            bound = asyncio.Event()
            serving = asyncio.create_task(server.serve("127.0.0.1", port, cfg, on_listening=bound.set))
            client = Client(
                url(port), dispatcher=Dispatcher(actor=None, mode="dry-run"), voice=object(), on_consent=lambda _: True
            )
            events: list[dict[str, Any]] = []
            try:
                async with asyncio.timeout(15):
                    await bound.wait()
                    await wait_until_accepting(port)
                    created = await client.open()
                    assert created["provider"] == cfg.provider, "the handshake takes place before planner selection"
                    image = BytesIO()
                    Image.new("RGB", (180, 90), "white").save(image, format="JPEG")
                    await client.frame(image.getvalue(), width=180, height=90)
                    await client.say("Read the status shown in the active window")

                    async def prompt() -> str:
                        while event := await client._next():
                            if event["type"] == "consent.request":
                                assert not ollama.requests, "the model must not see a frame before the answer"
                                await client._handle(event)
                                return str(event["data"]["consent_id"])
                            assert event["type"] != "error", event["data"]
                        pytest.fail("client disconnected before the consent question")

                    question = await prompt()
                    if action == "disconnect":
                        return events  # close while the question is pending; server cleanup must not hang
                    if action == "stale-yes":
                        while event := await client._next():
                            if event["type"] == "error":
                                assert event["data"]["code"] == "consent_needed"
                                assert "timed out" in event["data"]["message"]
                                break
                        assert not ollama.requests and not (tmp_path / "consent.json").exists()
                        monkeypatch.setattr(consent, "ANSWER_S", 4.0)
                        await client.say("Read the status shown in the active window")
                        current = await prompt()
                        assert current != question
                        await client.send("consent.reply", {"approved": True, "consent_id": question})
                        await client.answer_consent(False)
                    elif action == "typed-stop":
                        await client.say("stop now")
                    elif action == "spoken-stop":
                        await client.audio(b"\x00\x00" * 24000)
                        await client.audio_end()
                    else:
                        approved = action == "approve"
                        reply = await client.answer_consent(approved)
                        assert reply == {"answered": True, "approved": approved}
                    done = answered = False
                    try:
                        async with asyncio.timeout(2):
                            while event := await client._next():
                                events.append(event)
                                if action in ("decline", "stale-yes") and event["type"] == "error":
                                    assert event["data"]["code"] == "consent_needed"
                                    assert "not approved" in event["data"]["message"].lower()
                                    return events
                                assert event["type"] != "error", event["data"]
                                if event["type"] == "task.updated" and event["data"].get("state") == "done":
                                    done = True
                                if event["type"] == "say" and "the local model answered" in event["data"].get(
                                    "text", ""
                                ):
                                    answered = True
                                if action == "approve" and done and answered:
                                    return events
                                if action in ("typed-stop", "spoken-stop") and event["type"] == "say":
                                    # The refusal names the instruction it abandoned: the
                                    # generic line could not say which ask the stop took.
                                    assert event["data"]["text"].startswith("I did not start")
                                    await client.send("consent.reply", {"approved": True, "consent_id": question})
                                    return events
                    except TimeoutError:
                        pytest.fail(
                            f"server did not act on {action} within 2 seconds after consent.request; events={events}"
                        )
                    pytest.fail(f"client disconnected before the server handled consent: {events}")
            finally:
                await client.close()
                serving.cancel()
                with suppress(asyncio.CancelledError):
                    await serving
                await aclose_all()

        events = asyncio.run(exchange())
        if action == "approve":
            assert ollama.models_asked() == ["qwen3-vl:8b"]
            assert ollama.images_sent() == 1
            assert any("the local model answered" in str(event["data"]) for event in events)
        else:
            assert ollama.requests == []
            assert not (tmp_path / "consent.json").exists()
            assert all(event["type"] != "task.updated" for event in events)
    assert blocked == []


def test_the_first_run_demo_still_cannot_post_live_input(tmp_path: Path) -> None:
    cfg = Config(decider="local", data_dir=str(tmp_path), demo=True)

    async def run() -> None:
        session = Session(cfg, ws=None)
        try:
            session.mode = "drive"
            session.modes.add("drive")
            session.consent = True
            with pytest.raises(DryRunOnly):
                await session.start("Read the status shown in the active window", user=True)
        finally:
            await session.close()

    asyncio.run(run())


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="the 104-byte limit this pins is a POSIX one; a Windows unix socket is not that",
)
def test_a_consent_socket_path_fits_where_macos_says_it_must(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The socket the consent test binds is short enough for macOS, whatever TMPDIR is.

    Proved by binding a real socket at the path the fixture hands out, with TMPDIR set to
    something long enough that the old path could not have been bound at all. The first
    assertion keeps the scenario honest: if it ever stops being longer than the limit, this
    test is no longer testing the failure it was written for.
    """
    long_root = tmp_path / ("long-" * 20)
    long_root.mkdir()
    monkeypatch.setenv("TMPDIR", str(long_root))
    monkeypatch.setattr(tempfile, "tempdir", None)  # gettempdir re-reads TMPDIR
    assert len(os.fsencode(long_root / "control")) > 104, "this test no longer simulates the macOS limit"
    directory = _a_short_socket_dir()
    path = directory / "control"
    try:
        assert len(os.fsencode(path)) <= 104, f"the socket path is {len(os.fsencode(path))} bytes: {path}"
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            server.bind(str(path))
        finally:
            server.close()
    finally:
        shutil.rmtree(directory, ignore_errors=True)
