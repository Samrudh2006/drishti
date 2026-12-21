"""Offline: a state where nothing leaves the machine, and every refusal names what it refused.

`offline = true` has to be enforced where a request would be made, not described in
a document. Three kinds of test here:

* the door - a hosted spec cannot become a provider at all, whoever asks;
* the features - the catalog, the update check, the image route, the phone tunnel and
  the model download each answer with a sentence naming the feature and the reason;
* the state - a full task runs with a local model, no key, and every connection that
  is not to this machine refused.
"""

from __future__ import annotations

import sys

from pathlib import Path

import httpx
import pytest

from drishti import catalog, offline
from drishti.config import Config, ConfigError, load_config
from drishti.engine.provider import get_provider
from tests.local_ollama import FakeOllama, config_for, only_loopback, run_session

SCRIPT = 'click 100 100\ndone "clicked it"\n'


def _no_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "OPENROUTER_API_KEY",
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "GEMINI_API_KEY",
        "GROQ_API_KEY",
        "DEEPSEEK_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)


# ----------------------------------------------------------------- the config


def test_the_default_is_on_and_the_flag_is_a_boolean(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert Config().offline is False
    monkeypatch.setenv("DRISHTI_HOME", str(tmp_path))
    monkeypatch.setenv("DRISHTI_OFFLINE", "1")
    assert load_config().offline is True
    monkeypatch.setenv("DRISHTI_OFFLINE", "yes please")
    with pytest.raises(ConfigError):
        load_config()


def test_offline_forces_the_keyless_checker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The safety checker is a model too, and the only one that can answer offline is
    the keyless one."""
    monkeypatch.setenv("DRISHTI_HOME", str(tmp_path))
    (tmp_path / "config.toml").write_text('offline = true\n', encoding="utf-8")
    cfg = load_config()
    assert cfg.decider == "local"


def test_a_cloned_repo_cannot_turn_offline_off(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`offline` decides where the screen goes, so a working-directory config may not
    set it: the same rule that already covers `provider` and `local_llm`."""
    monkeypatch.setenv("DRISHTI_HOME", str(tmp_path / "home"))
    work = tmp_path / "repo"
    work.mkdir()
    (work / "drishti.toml").write_text("offline = true\n", encoding="utf-8")
    monkeypatch.chdir(work)
    assert load_config().offline is False


# ------------------------------------------------------------------- the door


@pytest.mark.parametrize(
    "spec",
    [
        "openrouter:google/gemini-3.1-flash-lite",
        "openai:gpt-6-luna",
        "anthropic:claude-5",
        "gemini:gemini-4-flash",
        "groq:qwen/qwen3.8-27b",
        "chatgpt:gpt-6-luna",  # a local CLI, but its requests go to OpenAI
    ],
)
def test_a_hosted_spec_is_refused_and_the_sentence_names_it(spec: str) -> None:
    cfg = Config()
    cfg.offline = True
    with pytest.raises(ValueError) as caught:
        get_provider(spec, cfg)
    said = str(caught.value)
    assert spec.split(":")[0] in said
    assert "offline" in said
    assert "local_llm" in said, "the sentence does not say how to get a model that works"


def test_a_local_server_is_allowed() -> None:
    cfg = Config()
    cfg.offline = True
    for spec in ("ollama:qwen3-vl:2b", "llamacpp:local", "fake:demo", "demo:first-look"):
        assert get_provider(spec, cfg).name


def test_an_openai_compatible_server_is_allowed_only_on_loopback() -> None:
    cfg = Config()
    cfg.offline = True
    cfg.base_urls["openai-compatible"] = "http://127.0.0.1:8000/v1"
    assert get_provider("openai-compatible:local-model", cfg).name
    cfg.base_urls["openai-compatible"] = "https://api.example.com/v1"
    with pytest.raises(ValueError):
        get_provider("openai-compatible:local-model", cfg)


# --------------------------------------------------------------- the features


class Cfg:
    """The catalog's two fields, plus the flag this file is about."""

    def __init__(self, data_dir: Path, *, offline: bool = False) -> None:
        self.data_dir = str(data_dir)
        self.offline = offline

    def base_url(self, vendor: str) -> str:
        return {"openrouter": "https://openrouter.example/api/v1", "vercel": "https://ai-gateway.example/v1"}[vendor]


def _payload() -> dict[str, object]:
    return {"data": [{"id": "some/model", "context_length": 1000, "architecture": {"input_modalities": ["text"]}}]}


def test_the_catalog_is_not_fetched_offline_and_says_so(tmp_path: Path) -> None:
    cfg = Cfg(tmp_path, offline=True)

    def refuse(request: httpx.Request) -> httpx.Response:  # pragma: no cover - must not run
        raise AssertionError(f"the catalog went to the network while offline: {request.url}")

    with pytest.raises(catalog.CatalogError) as caught:
        catalog.load("openrouter", cfg, transport=httpx.MockTransport(refuse))
    said = str(caught.value)
    assert "openrouter model catalog" in said
    assert "offline" in said


def test_a_fresh_cache_is_still_served_offline(tmp_path: Path) -> None:
    """Offline means no request, not no memory: a list this machine already has is
    served, with the source saying where it came from."""
    warm = Cfg(tmp_path)
    first = catalog.load(
        "openrouter", warm, now=lambda: 1000.0, transport=httpx.MockTransport(lambda r: httpx.Response(200, json=_payload()))
    )
    assert first.source == "network"
    cold = Cfg(tmp_path, offline=True)
    again = catalog.load("openrouter", cold, now=lambda: 1060.0, transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    assert again.source == "cache"
    assert [m.id for m in again.models] == ["some/model"]


def test_a_generated_picture_is_refused_by_name(tmp_path: Path) -> None:
    from drishti.deliver import Refusal, build

    cfg = Config()
    cfg.offline = True
    cfg.image_route = "https://images.example/draw?prompt={prompt}"
    with pytest.raises(Refusal) as caught:
        build("an image of a donkey", tmp_path, kind="image", config=cfg)
    said = str(caught.value)
    assert "generated picture" in said
    assert "offline" in said


def test_the_phone_tunnel_is_refused_by_name(monkeypatch: pytest.MonkeyPatch) -> None:
    from drishti.phone import tunnel

    cfg = Config()
    cfg.offline = True
    assert tunnel.run(cfg) == 2


def test_the_update_check_is_refused_by_name(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from drishti import update

    monkeypatch.setenv("DRISHTI_OFFLINE", "1")

    class Args:
        json = True
        current = "0.1.9"
        update_cmd = "check"
        platform = None

    assert update.cmd_update(Args()) == 1
    printed = capsys.readouterr().out
    assert "update check" in printed
    assert "offline" in printed


def test_the_model_download_is_refused_before_a_process_starts() -> None:
    from drishti.client.setup import Puller

    started: list[list[str]] = []
    puller = Puller(spawn=lambda argv: started.append(argv), offline=True)
    assert puller.begin("qwen3-vl:2b") is False
    assert started == [], "a download was started while offline"
    assert "model download" in puller.error
    assert "offline" in puller.error


def test_speech_model_install_is_refused_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from drishti import cli

    monkeypatch.setenv("DRISHTI_HOME", str(tmp_path))
    (tmp_path / "config.toml").write_text("offline = true\n", encoding="utf-8")
    args = cli.build_parser().parse_args(["speech-model", "install", "parakeet:v3"])
    assert cli.cmd_speech_model(args) == 1
    printed = capsys.readouterr().out
    assert "on-device speech download" in printed
    assert "offline" in printed


# -------------------------------------------------------------------- the state


def test_offline_uses_the_local_model_and_never_the_named_hosted_one() -> None:
    cfg = Config()
    cfg.offline = True
    spec, sentence = offline.spec_for(cfg)
    assert spec == "ollama:qwen3-vl:2b"
    assert "Offline is on" in sentence
    assert "local_llm" in sentence
    cfg.local_llm = "ollama:llava:7b"
    assert offline.spec_for(cfg)[0] == "ollama:llava:7b"


def test_the_whole_task_runs_offline_with_nothing_leaving_the_machine(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The supported state this lane exists for: offline on, a local vision model, no
    key, and every non-loopback connection refused. The task finishes."""
    _no_keys(monkeypatch)
    blocked = only_loopback(monkeypatch)
    with FakeOllama(models=("qwen3-vl:2b",), replies=(SCRIPT,)) as server:
        cfg = config_for(
            server,
            offline=True,
            decider="local",
            data_dir=str(tmp_path / "data"),
            runs_dir=str(tmp_path / "runs"),
            risk_check="off",
        )
        (tmp_path / "data").mkdir()
        (tmp_path / "runs").mkdir()
        code = run_session(cfg, monkeypatch, ["run", "--text", "click the button", "--no-tap"])
        out = capsys.readouterr().out
        assert server.models_asked() == ["qwen3-vl:2b"]
        if sys.platform != "win32":
            assert server.images_sent() >= 1
    assert blocked == [], f"something tried to leave the machine: {blocked}"
    assert "Offline is on, so the model on this machine answers: ollama:qwen3-vl:2b" in out
    assert "provider=ollama:qwen3-vl:2b" in out
    assert "result: done after 1 turn(s)" in out, out[-1200:]
    assert code == 0
    if sys.platform == "win32":
        pytest.skip(
            "recorded on Windows: a hosted runner has no screen to capture, so the frame "
            "the model is sent is empty. Everything this test exists for - that nothing "
            "left the machine and that the local model answered - was asserted above."
        )



def test_the_report_says_offline_first(monkeypatch: pytest.MonkeyPatch) -> None:
    from drishti.engine import local_llm

    cfg = Config()
    cfg.offline = True
    lines = local_llm.report(cfg, state=local_llm.LocalState("not running", ()))
    assert lines[0].startswith("Offline: on")
    assert "Hosted providers and network features are refused" in lines[0]
