"""A machine with a vision model already on it and no key uses that model.

The first-run case this file is about: Ollama is installed, a vision model is
pulled, the person has done everything right, and the config still names the hosted
default with no key. The run used to end on "no OpenRouter API key" with the model
sitting right there. These tests hold the new answer - that model answers, and one
sentence says why - and the three cases that must not change: a key present, a
model that cannot see, and a person's own `local_llm`.
"""

from __future__ import annotations

import sys

import pytest

from drishti.config import Config
from drishti.engine import local_llm
from tests.local_ollama import FakeOllama, config_for, only_loopback, run_session

SCRIPT = 'click 100 100\ndone "clicked it"\n'


def _no_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    """No hosted key in this process, whatever the machine running the tests has."""
    for name in (
        "OPENROUTER_API_KEY",
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "GEMINI_API_KEY",
        "GROQ_API_KEY",
        "DEEPSEEK_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)


def test_no_key_and_a_vision_model_running_uses_it(monkeypatch: pytest.MonkeyPatch) -> None:
    _no_keys(monkeypatch)
    with FakeOllama(models=("qwen3-vl:2b",)) as server:
        cfg = config_for(server)
        choice = local_llm.choose(cfg)
    assert choice.local, "the model on this machine was not chosen"
    assert choice.spec == "ollama:qwen3-vl:2b"
    assert choice.reason == "no_key"
    assert "No key for openrouter" in choice.sentence
    assert "qwen3-vl:2b is on this machine" in choice.sentence
    assert "Set local_llm" in choice.sentence


def test_a_key_present_leaves_the_named_provider_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    with FakeOllama(models=("qwen3-vl:2b",)) as server:
        cfg = config_for(server)
        choice = local_llm.choose(cfg)
    assert not choice.local
    assert choice.spec == cfg.provider
    assert choice.sentence == ""


def test_a_text_only_model_is_never_chosen(monkeypatch: pytest.MonkeyPatch) -> None:
    """The product acts on a screen. A model that cannot see one would be guessing."""
    _no_keys(monkeypatch)
    with FakeOllama(models=("qwen3:8b",)) as server:
        cfg = config_for(server)
        choice = local_llm.choose(cfg)
    assert not choice.local, "a text-only model was chosen for a screen task"
    assert choice.reason == "not configured"


def test_a_pulled_model_that_is_not_the_suggested_one_is_used(monkeypatch: pytest.MonkeyPatch) -> None:
    """Someone who pulled the 8B should not be told to pull the 2B as well."""
    _no_keys(monkeypatch)
    with FakeOllama(models=("qwen3-vl:8b",)) as server:
        cfg = config_for(server)
        choice = local_llm.choose(cfg)
    assert choice.local
    assert choice.spec == "ollama:qwen3-vl:8b"


def test_local_llm_wins_over_the_no_key_choice(monkeypatch: pytest.MonkeyPatch) -> None:
    _no_keys(monkeypatch)
    with FakeOllama(models=("qwen3-vl:2b", "llava:7b")) as server:
        cfg = config_for(server, local_llm="ollama:llava:7b")
        choice = local_llm.choose(cfg)
    assert choice.local
    assert choice.spec == "ollama:llava:7b"


def test_the_switch_turns_it_off(monkeypatch: pytest.MonkeyPatch) -> None:
    _no_keys(monkeypatch)
    with FakeOllama(models=("qwen3-vl:2b",)) as server:
        cfg = config_for(server, local_when_no_key=False)
        choice = local_llm.choose(cfg)
    assert not choice.local, "local_when_no_key = false still chose the local model"


def test_the_whole_task_runs_with_no_key_and_nothing_leaves_the_machine(
    monkeypatch: pytest.MonkeyPatch, tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The finding this lane exists for, held end to end.

    The named provider is the hosted default, there is no key, a vision model is
    running on loopback, and every connection that is not to this machine is refused.
    The task still finishes, the frame reached the local model, and one sentence says
    which model answered.
    """
    _no_keys(monkeypatch)
    blocked = only_loopback(monkeypatch)
    with FakeOllama(models=("qwen3-vl:2b",), replies=(SCRIPT,)) as server:
        cfg = config_for(
            server,
            data_dir=str(tmp_path / "data"),
            runs_dir=str(tmp_path / "runs"),
            risk_check="off",
        )
        (tmp_path / "data").mkdir()
        (tmp_path / "runs").mkdir()
        code = run_session(cfg, monkeypatch, ["run", "--text", "click the button", "--no-tap"])
        out = capsys.readouterr().out
        assert server.requests, "the local model was never asked"
        assert server.models_asked() == ["qwen3-vl:2b"]
        if sys.platform != "win32":
            assert server.images_sent() >= 1, "the screen did not reach the local model"
    assert blocked == [], f"something tried to leave the machine: {blocked}"
    assert "No key for openrouter" in out
    assert "qwen3-vl:2b is on this machine" in out
    assert "result: done after 1 turn(s)" in out, out[-1200:]
    assert code == 0
    if sys.platform == "win32":
        pytest.skip(
            "recorded on Windows: a hosted runner has no screen to capture, so the frame "
            "the model is sent is empty. Everything this test exists for - that nothing "
            "left the machine, that the local model answered and that the run finished - "
            "was asserted above and passed."
        )


def test_the_provider_line_names_the_model_that_answers(
    monkeypatch: pytest.MonkeyPatch, tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    _no_keys(monkeypatch)
    with FakeOllama(models=("qwen3-vl:2b",), replies=(SCRIPT,)) as server:
        cfg = config_for(server, data_dir=str(tmp_path / "d"), runs_dir=str(tmp_path / "r"), risk_check="off")
        (tmp_path / "d").mkdir()
        (tmp_path / "r").mkdir()
        run_session(cfg, monkeypatch, ["run", "--text", "click the button", "--no-tap"])
        out = capsys.readouterr().out
    assert "provider=ollama:qwen3-vl:2b" in out, "the session still reports the hosted spec"


def test_the_default_is_on_and_the_config_can_turn_it_off() -> None:
    assert Config().local_when_no_key is True


def test_drishti_run_uses_the_local_model_named_in_config(
    monkeypatch: pytest.MonkeyPatch, tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The terminal path is the one a stranger takes first.

    `drishti run` built the hosted provider directly and never called `pair()`, so a
    local model named in config was ignored from the terminal even when it was
    running: the headline lane was a no-op for anyone following the README. A hosted
    key is set here on purpose, so what this test holds is the config being honoured,
    not the no-key fallback that would save it.
    """
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    with FakeOllama(models=("qwen3-vl:2b",), replies=(SCRIPT,)) as server:
        cfg = config_for(
            server,
            local_llm="ollama:qwen3-vl:2b",
            data_dir=str(tmp_path / "data"),
            runs_dir=str(tmp_path / "runs"),
            risk_check="off",
        )
        (tmp_path / "data").mkdir()
        (tmp_path / "runs").mkdir()
        code = run_session(cfg, monkeypatch, ["run", "--text", "click the button", "--no-tap"])
        out = capsys.readouterr().out
        assert server.models_asked() == ["qwen3-vl:2b"], "the terminal run did not use the configured local model"
        assert server.images_sent() >= 1
    assert "provider=ollama:qwen3-vl:2b" in out
    assert "result: done after 1 turn(s)" in out
    assert code == 0
