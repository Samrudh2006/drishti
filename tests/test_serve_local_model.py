"""A task from the installed client's serve path, not the `drishti run` CLI."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from drishti.config import Config
from drishti.engine import local_llm
from drishti.server.dispatch import DryRunOnly, MissingKey
from drishti.server.session import Session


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

    async def consent() -> None:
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


def test_a_client_task_reaches_the_ollama_adapter_through_serve(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from contextlib import suppress
    from io import BytesIO

    from PIL import Image

    from drishti import server
    from drishti.cli import serve_notes
    from drishti.client.app import Client
    from drishti.client.dispatch import Dispatcher
    from drishti.engine.provider._http import aclose_all
    from tests.local_ollama import FakeOllama, config_for, only_loopback
    from tests.test_client_brainhost import free_port, url

    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    blocked = only_loopback(monkeypatch)
    monkeypatch.setenv("DRISHTI_CONSENT", "yes")  # only the test's generated frame can be sent
    monkeypatch.setattr(server, "socket_path", lambda _: tmp_path / "control")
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
            client = Client(url(port), dispatcher=Dispatcher(actor=None, mode="dry-run"), voice=object())
            events: list[dict[str, Any]] = []
            try:
                async with asyncio.timeout(15):
                    await bound.wait()
                    created = await client.open()
                    assert created["provider"] == cfg.provider, "the handshake takes place before planner selection"
                    image = BytesIO()
                    Image.new("RGB", (180, 90), "white").save(image, format="JPEG")
                    await client.frame(image.getvalue(), width=180, height=90)
                    await client.say("Read the status shown in the active window")
                    done = answered = False
                    while event := await client._next():
                        events.append(event)
                        assert event["type"] != "error", event["data"]
                        if event["type"] == "task.updated" and event["data"].get("state") == "done":
                            done = True
                        if event["type"] == "say" and "the local model answered" in event["data"].get("text", ""):
                            answered = True
                        if done and answered:
                            return events
                    pytest.fail(f"client disconnected before the task was done: {events}")
            finally:
                await client.close()
                serving.cancel()
                with suppress(asyncio.CancelledError):
                    await serving
                await aclose_all()

        events = asyncio.run(exchange())
        assert ollama.models_asked() == ["qwen3-vl:8b"]
        assert ollama.images_sent() == 1
        assert any("the local model answered" in str(event["data"]) for event in events)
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
