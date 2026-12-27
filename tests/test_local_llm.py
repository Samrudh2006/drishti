"""A local model on this machine: the suggestion, the read, and the handover.

The rules this file holds: the tier is a suggestion the person overrides, the
commands are printed and never run, nothing is downloaded, and a local model that
is missing or too slow hands the turn to the hosted provider with one sentence
rather than stalling or failing quietly.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, AsyncIterator, Sequence

import httpx
import pytest

from drishti.config import Config, load_config
from drishti.engine import local_llm
from drishti.engine.provider.base import ProviderError, StreamTiming
from drishti.engine.types import Frame, Message

GIB = local_llm.GIB
MESSAGES = [Message("user", "click Save")]


def gpu(vram_gib: float | None) -> local_llm.Device:
    return local_llm.Device("Test GPU", None if vram_gib is None else int(vram_gib * GIB), "nvidia-smi")


class FakeProvider:
    """A provider that answers from a script, so a handover can be watched."""

    supports_images = True
    supports_audio_in = False

    def __init__(
        self,
        name: str,
        *,
        chunks: Sequence[str] = (),
        error: str = "",
        fail_after_chunks: bool = False,
        delay: float = 0.0,
    ) -> None:
        self.name = name
        self.chunks = tuple(chunks)
        self.error = error
        self.fail_after_chunks = fail_after_chunks
        self.delay = delay
        self.timing = StreamTiming()
        self.streams = 0

    async def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[Frame] = (),
        tools: Sequence[Any] = (),
        max_tokens: int = 800,
    ) -> AsyncIterator[str]:
        self.streams += 1
        # A real adapter starts a fresh StreamTiming per stream: the pair has to read
        # through to whichever provider answered, not to a copy taken before the call.
        self.timing = StreamTiming()
        if self.delay:
            await asyncio.sleep(self.delay)
        for chunk in self.chunks:
            self.timing.mark_token()
            yield chunk
        if self.error and (self.fail_after_chunks or not self.chunks):
            raise ProviderError(self.error)


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def collect(provider: Any) -> list[str]:
    async def go() -> list[str]:
        return [text async for text in provider.stream(MESSAGES, max_tokens=100)]

    return run(go())


# ------------------------------------------------------------------------ the tier


@pytest.mark.parametrize(
    ("vram_gib", "key"),
    [
        (None, "cpu"),
        (4, "cpu"),
        (6, "cpu"),
        (7, "8b"),
        (8, "8b"),
        (10, "8b"),
        (12, "mid"),
        (16, "mid"),
        (23, "mid"),
        (24, "large"),
        (48, "large"),
    ],
)
def test_the_size_class_a_measured_vram_gets(vram_gib: float | None, key: str) -> None:
    assert local_llm.tier_for(gpu(vram_gib).vram).key == key


def test_the_three_classes_the_person_asked_for_are_the_ones_offered() -> None:
    labels = {tier.key: tier.label for tier in local_llm.TIERS}
    assert "8B" in labels["8b"]
    assert "8B-14B" in labels["mid"]
    assert labels["large"].startswith("30B+")
    assert local_llm.tier_for(8 * GIB).models[0].startswith("qwen3-vl:8b")
    assert local_llm.tier_for(16 * GIB).models[0].startswith("qwen3-vl:8b")
    assert local_llm.tier_for(24 * GIB).models[0].startswith("qwen3-vl:32b")


def test_an_unknown_tier_name_is_refused_with_the_ones_that_exist() -> None:
    with pytest.raises(ValueError) as caught:
        local_llm.tier_named("huge")
    assert "unknown local tier 'huge'" in str(caught.value)
    assert "known: large, mid, 8b, cpu" in str(caught.value)


# ------------------------------------------------------------------ the suggestion


def test_the_suggestion_is_one_spec_with_the_command_that_gets_it() -> None:
    suggestion = local_llm.suggest(Config(), measured=gpu(12))
    assert suggestion.spec == "ollama:qwen3-vl:8b"
    assert suggestion.overridden is False
    assert suggestion.commands == ("ollama pull qwen3-vl:8b",)
    assert "ollama pull qwen3-vl:8b" in suggestion.line()
    assert "Drishti does not download models" in suggestion.line()


def test_a_tier_in_config_wins_over_the_measured_one() -> None:
    config = Config()
    config.local_tier = "cpu"
    suggestion = local_llm.suggest(config, measured=gpu(24))
    assert (suggestion.spec, suggestion.tier.key, suggestion.overridden) == ("ollama:qwen3-vl:2b", "cpu", True)
    assert "(set in config)" in suggestion.line()


def test_a_spec_in_config_is_used_as_written_even_for_a_gguf_server() -> None:
    config = Config()
    config.local_llm = "llamacpp:local"
    suggestion = local_llm.suggest(config, measured=gpu(8))
    assert (suggestion.spec, suggestion.overridden) == ("llamacpp:local", True)
    assert suggestion.commands == ("llama-server -m <file>.gguf --port 8080",)
    assert "ollama pull" not in suggestion.line()


def test_a_suggestion_runs_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("a suggestion must not run a program")

    monkeypatch.setattr(local_llm.subprocess, "check_output", refuse)
    suggestion = local_llm.suggest(Config(), measured=gpu(24))
    assert suggestion.commands and all(isinstance(command, str) for command in suggestion.commands)


# ----------------------------------------------------------------------- the read


def tags(*names: str) -> httpx.MockTransport:
    body = httpx.Response(200, content=('{"models":[' + ",".join(f'{{"name":"{n}"}}' for n in names) + "]}").encode())
    return httpx.MockTransport(lambda request: body)


def test_a_running_ollama_says_which_models_it_has() -> None:
    state = local_llm.probe("ollama:qwen3-vl:8b", Config(), transport=tags("qwen3-vl:8b", "gemma3:12b"))
    assert state.server == "ready"
    assert state.has("qwen3-vl:8b") is True
    assert state.has("moondream:1.8b") is False


def test_a_tag_that_ollama_lists_with_its_latest_suffix_still_counts() -> None:
    assert local_llm.LocalState("ready", ("qwen3-vl:8b:latest",)).has("qwen3-vl:8b") is True


def test_a_server_that_is_installed_but_not_running_says_so() -> None:
    def refused(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    transport = httpx.MockTransport(refused)
    stopped = local_llm.probe("ollama:qwen3-vl:8b", Config(), transport=transport, which=lambda name: "/usr/bin/ollama")
    assert stopped == local_llm.LocalState("not running", ())
    absent = local_llm.probe("ollama:qwen3-vl:8b", Config(), transport=transport, which=lambda name: None)
    assert absent.server == "not installed"


def test_a_gguf_server_is_asked_through_its_own_endpoint() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, content=b'{"data":[{"id":"local"}]}')

    state = local_llm.probe("llamacpp:local", Config(), transport=httpx.MockTransport(handler))
    assert state == local_llm.LocalState("ready", ("local",))
    assert seen == ["http://127.0.0.1:8080/v1/models"]


def test_a_hosted_spec_is_not_a_local_backend() -> None:
    with pytest.raises(ValueError) as caught:
        local_llm.probe("openrouter:google/gemini-3.1-flash-lite", Config())
    assert "is not a local backend" in str(caught.value)


# -------------------------------------------------------------------- the handover


def test_local_off_says_nothing_and_uses_the_hosted_provider() -> None:
    choice = local_llm.choose(Config())
    assert (choice.local, choice.reason, choice.sentence) == (False, "not configured", "")
    assert choice.spec == Config().provider


def test_a_ready_local_model_is_chosen_with_no_sentence() -> None:
    config = Config()
    config.local_llm = "ollama:qwen3-vl:8b"
    choice = local_llm.choose(config, state=local_llm.LocalState("ready", ("qwen3-vl:8b",)), first_token_s=0.9)
    assert (choice.spec, choice.local, choice.sentence) == ("ollama:qwen3-vl:8b", True, "")


def test_a_model_that_is_not_pulled_names_the_command_and_the_hosted_provider() -> None:
    config = Config()
    config.local_llm = "ollama:qwen3-vl:8b"
    choice = local_llm.choose(config, state=local_llm.LocalState("ready", ("qwen3-vl:2b",)))
    assert (choice.local, choice.reason) == (False, "not_pulled")
    assert "ollama pull qwen3-vl:8b" in choice.sentence
    assert config.provider in choice.sentence
    assert choice.sentence.endswith("Drishti does not download models for you.")


def test_a_slow_local_model_is_named_with_its_seconds_and_the_budget() -> None:
    config = Config()
    config.local_llm = "ollama:qwen3-vl:8b"
    choice = local_llm.choose(config, state=local_llm.LocalState("ready", ("qwen3-vl:8b",)), first_token_s=9.4)
    assert (choice.local, choice.reason) == (False, "too_slow")
    assert "9.4 s to its first token" in choice.sentence
    assert "4.0 s budget" in choice.sentence
    assert config.provider in choice.sentence


def test_a_local_server_that_is_not_there_is_one_sentence_not_a_failure() -> None:
    config = Config()
    config.local_llm = "ollama:qwen3-vl:8b"
    choice = local_llm.choose(config, state=local_llm.LocalState("not running", ()))
    assert (choice.local, choice.reason) == (False, "not_running")
    assert "not answering" in choice.sentence
    assert "set local_llm" in choice.sentence


def test_the_budget_comes_from_config() -> None:
    config = Config()
    config.local_llm = "ollama:qwen3-vl:8b"
    config.local_first_token_s = 20.0
    choice = local_llm.choose(config, state=local_llm.LocalState("ready", ("qwen3-vl:8b",)), first_token_s=9.4)
    assert choice.local is True


def test_the_runtime_sentence_names_both_models_and_what_went_wrong() -> None:
    assert (
        local_llm.handover("ollama:qwen3-vl:8b", "timeout", "openrouter:google/gemini-3.1-flash-lite")
        == "Local model ollama:qwen3-vl:8b was too slow; answering with "
        "openrouter:google/gemini-3.1-flash-lite instead."
    )
    assert "did not answer" in local_llm.handover("ollama:qwen3-vl:8b", "something new", "hosted:m")
    assert "unusable" in local_llm.handover("ollama:qwen3-vl:8b", "unusable", "hosted:m")


# ----------------------------------------------------------------- the local-first pair


def test_a_local_answer_is_used_and_the_hosted_provider_is_never_called() -> None:
    local = FakeProvider("ollama:qwen3-vl:8b", chunks=["click ", "Save\n"])
    hosted = FakeProvider("hosted:model", chunks=["wrong"])
    told: list[str] = []

    async def tell(sentence: str) -> None:
        told.append(sentence)

    pair = local_llm.LocalFirst(local, hosted, budget=5.0, tell=tell)
    assert collect(pair) == ["click ", "Save\n"]
    assert hosted.streams == 0
    assert told == []
    assert pair.timing is local.timing


def test_a_local_model_that_is_not_answering_hands_over_with_one_sentence() -> None:
    local = FakeProvider("ollama:qwen3-vl:8b", error="ollama did not answer at http://127.0.0.1:11434")
    hosted = FakeProvider("openrouter:hosted", chunks=["from the hosted model"])
    told: list[str] = []

    async def tell(sentence: str) -> None:
        told.append(sentence)

    pair = local_llm.LocalFirst(local, hosted, budget=5.0, tell=tell)
    assert collect(pair) == ["from the hosted model"]
    assert told == ["Local model ollama:qwen3-vl:8b did not answer; answering with openrouter:hosted instead."]
    assert pair.last_reason == "unavailable"
    assert pair.timing is hosted.timing


def test_a_local_model_over_its_budget_hands_over_before_the_first_token() -> None:
    local = FakeProvider("ollama:qwen3-vl:8b", chunks=["too late"], delay=0.3)
    hosted = FakeProvider("openrouter:hosted", chunks=["hosted answer"])
    told: list[str] = []

    async def tell(sentence: str) -> None:
        told.append(sentence)

    pair = local_llm.LocalFirst(local, hosted, budget=0.05, tell=tell)
    assert collect(pair) == ["hosted answer"]
    assert pair.last_reason == "timeout"
    assert told and "was too slow" in told[0]


def test_a_local_model_that_says_nothing_is_unusable_and_hands_over() -> None:
    local = FakeProvider("ollama:qwen3-vl:8b")
    hosted = FakeProvider("openrouter:hosted", chunks=["hosted answer"])
    pair = local_llm.LocalFirst(local, hosted, budget=5.0)
    assert collect(pair) == ["hosted answer"]
    assert pair.last_reason == "unusable"


def test_a_failure_after_the_first_token_is_raised_not_replaced() -> None:
    local = FakeProvider("ollama:qwen3-vl:8b", chunks=["half an answer"], error="stream broke", fail_after_chunks=True)
    hosted = FakeProvider("openrouter:hosted", chunks=["a second answer"])
    pair = local_llm.LocalFirst(local, hosted, budget=5.0)
    with pytest.raises(ProviderError):
        collect(pair)
    assert hosted.streams == 0


# --------------------------------------------------------------------------- the report


def test_the_report_names_the_gpu_the_suggestion_and_the_state() -> None:
    lines = local_llm.report(
        Config(), measured=gpu(8), state=local_llm.LocalState("ready", ("qwen3-vl:8b", "qwen3-vl:8b"))
    )
    text = "\n".join(lines)
    assert "GPU: Test GPU (8.0 GiB VRAM, from nvidia-smi)" in text
    assert "suggests: 4B-8B quantized (8 GB of VRAM): ollama:qwen3-vl:8b" in text
    assert "2 model(s): qwen3-vl:8b, qwen3-vl:8b" in text
    assert "qwen3-vl:8b is there" in text
    assert "local_llm is off" in text


def test_the_report_says_a_missing_model_is_not_downloaded_for_you() -> None:
    config = Config()
    config.local_llm = "ollama:qwen3-vl:8b"
    lines = local_llm.report(config, measured=gpu(16), state=local_llm.LocalState("ready", ("gemma3:12b",)))
    text = "\n".join(lines)
    assert "qwen3-vl:8b is not there; run `ollama pull qwen3-vl:8b` once" in text
    assert "local_llm = ollama:qwen3-vl:8b" in text
    assert "ollama pull qwen3-vl:8b" in text


# -------------------------------------------------------------------------- the config


def test_the_local_defaults_are_off_and_the_gguf_server_has_a_loopback_home() -> None:
    config = Config()
    assert (config.local_llm, config.local_tier, config.local_first_token_s) == ("", "", 4.0)
    assert config.base_urls["llamacpp"] == "http://127.0.0.1:8080/v1"


def test_a_config_file_sets_the_local_model_and_its_tier(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text('local_llm = "ollama:qwen3-vl:8b"\nlocal_tier = "8b"\nlocal_first_token_s = 6\n', encoding="utf-8")
    config = load_config(path)
    assert (config.local_llm, config.local_tier, config.local_first_token_s) == ("ollama:qwen3-vl:8b", "8b", 6.0)


def test_a_tier_name_that_does_not_exist_is_refused_where_the_file_is_read(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text('local_tier = "huge"\n', encoding="utf-8")
    with pytest.raises(ValueError) as caught:
        load_config(path)
    assert "config 'local_tier' must be one of" in str(caught.value)


def test_a_cloned_repo_may_not_choose_the_local_model() -> None:
    from drishti.config import CWD_CONFIG_UNTRUSTED

    assert "local_llm" in CWD_CONFIG_UNTRUSTED


# ---------------------------------------------------------------------------- the docs


def test_the_doc_names_every_class_and_both_servers() -> None:
    root = Path(__file__).resolve().parents[1]
    doc = (root / "docs" / "LOCAL-MODELS.md").read_text(encoding="utf-8")
    for tier in local_llm.TIERS:
        assert tier.models[0] in doc, tier.key
        assert f"ollama pull {tier.models[0]}" in doc or tier.key == "cpu" or tier.key == "mid", tier.key
    assert "`ollama:qwen3-vl:8b`" in doc
    assert "`llamacpp:local`" in doc
    assert "local_first_token_s" in doc
    assert "never downloads a model" in doc


def test_the_readme_states_the_thresholds_the_code_uses() -> None:
    root = Path(__file__).resolve().parents[1]
    readme = (root / "README.md").read_text(encoding="utf-8")
    assert "8B class at 8 GB of VRAM" in readme
    assert "14B-30B quantized at 12 to 23 GB" in readme
    assert "30B+ at 24 GB and up" in readme
    assert local_llm.tier_for(8 * GIB).key == "8b"
    assert local_llm.tier_for(12 * GIB).key == "mid"
    assert local_llm.tier_for(23 * GIB).key == "mid"
    assert local_llm.tier_for(24 * GIB).key == "large"


# ------------------------------------------------------- a wrong address, a wrong spec


def test_a_base_url_config_refuses_is_a_sentence_not_a_traceback() -> None:
    config = Config()
    config.local_llm = "ollama:qwen3-vl:8b"
    config.base_urls["ollama"] = "http://example.com/v1"  # cleartext to another host
    state = local_llm.probe("ollama:qwen3-vl:8b", config)
    assert state.server.startswith("misconfigured: base URL for 'ollama'")
    choice = local_llm.choose(config)
    assert (choice.local, choice.reason) == (False, "misconfigured")
    assert "Fix that address" in choice.sentence
    assert config.provider in choice.sentence


def test_the_report_does_not_tell_you_to_start_a_server_whose_address_is_wrong() -> None:
    config = Config()
    config.base_urls["ollama"] = "http://example.com/v1"
    text = "\n".join(local_llm.report(config, measured=gpu(8)))
    assert "Fix the ollama base URL first" in text
    assert "winget install" not in text


def test_a_local_llm_that_names_a_hosted_provider_says_which_specs_are_local() -> None:
    config = Config()
    config.local_llm = "openrouter:google/gemini-3.1-flash-lite"
    choice = local_llm.choose(config)
    assert (choice.local, choice.reason) == (False, "not_local")
    assert "is not a local backend" in choice.sentence
    assert "llamacpp:<model> or ollama:<model>" in choice.sentence
    assert config.provider in choice.sentence


def test_the_report_survives_a_local_llm_that_is_not_a_local_backend() -> None:
    config = Config()
    config.local_llm = "openrouter:google/gemini-3.1-flash-lite"
    lines = local_llm.report(config, measured=gpu(8), state=local_llm.LocalState("not a local backend", ()))
    text = "\n".join(lines)
    assert "is not a local backend" in text
    assert "local_llm = openrouter:google/gemini-3.1-flash-lite" in text


def test_the_report_does_not_ask_you_to_name_a_model_you_already_named() -> None:
    config = Config()
    config.local_llm = "ollama:qwen3-vl:8b"
    text = "\n".join(local_llm.report(config, measured=gpu(8), state=local_llm.LocalState("ready", ("qwen3-vl:8b",))))
    assert "qwen3-vl:8b is there. Drishti will use it." in text
    assert "when local_llm names it" not in text


def test_the_latency_marks_belong_to_the_provider_that_answered() -> None:
    local = FakeProvider("ollama:qwen3-vl:8b", error="ollama did not answer")
    hosted = FakeProvider("openrouter:hosted", chunks=["hosted answer"])
    pair = local_llm.LocalFirst(local, hosted, budget=5.0)
    assert collect(pair) == ["hosted answer"]
    assert pair.timing is hosted.timing
    assert pair.timing.first_token_at is not None


def test_a_local_answer_leaves_the_marks_on_the_local_provider() -> None:
    local = FakeProvider("ollama:qwen3-vl:8b", chunks=["local answer"])
    hosted = FakeProvider("openrouter:hosted", chunks=["wrong"])
    pair = local_llm.LocalFirst(local, hosted, budget=5.0)
    assert collect(pair) == ["local answer"]
    assert pair.timing is local.timing
    assert pair.timing.first_token_at is not None


# ------------------------------------------------- the provider behind the local one


def test_a_local_model_with_no_hosted_key_is_used_with_no_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    """The dead end this exists for: a local model, no key, and a budget over nothing.

    With no key for the hosted vendor, `LocalFirst` would wait out `local_first_token_s`
    on every turn and then fail on the missing key - a machine that has a working model
    on it, answering nothing. The local provider comes back on its own instead.
    """
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    config = Config()
    config.local_llm = "ollama:qwen3-vl:2b"
    hosted = FakeProvider("openrouter:google/gemini-3.1-flash-lite")
    chosen = local_llm.pair(config, hosted, state=local_llm.LocalState("ready", ("qwen3-vl:2b",)))
    assert not isinstance(chosen, local_llm.LocalFirst)
    assert chosen is not hosted
    assert chosen.name == "ollama:qwen3-vl:2b"


def test_a_local_model_with_a_key_still_gets_the_handover(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key-not-a-real-one")
    config = Config()
    config.local_llm = "ollama:qwen3-vl:2b"
    hosted = FakeProvider("openrouter:google/gemini-3.1-flash-lite", chunks=["hosted answer"])
    chosen = local_llm.pair(config, hosted, state=local_llm.LocalState("ready", ("qwen3-vl:2b",)))
    assert isinstance(chosen, local_llm.LocalFirst)
    assert chosen.hosted is hosted


def test_a_hosted_provider_that_needs_no_key_keeps_the_budget() -> None:
    """The demo and a server on this machine answer with no key, so they are a fallback."""
    config = Config()
    config.local_llm = "ollama:qwen3-vl:2b"
    hosted = FakeProvider("demo:scripted", chunks=["scripted answer"])
    chosen = local_llm.pair(config, hosted, state=local_llm.LocalState("ready", ("qwen3-vl:2b",)))
    assert isinstance(chosen, local_llm.LocalFirst)


def test_off_still_returns_the_hosted_provider_untouched(monkeypatch: pytest.MonkeyPatch) -> None:
    """With nothing local to answer, a refused key comes back exactly as it was raised.

    This used to read:

        assert local_llm.pair(config, hosted) is hosted

    which is the same property said about a mechanism: what a person gets with no local
    model is the hosted provider's own failure, not a retry, not a second attempt, not a
    sentence that hides it. The provider is watched instead, and it is called once.
    """
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    config = Config()
    hosted = FakeProvider("openrouter:google/gemini-3.1-flash-lite", error="401 Unauthorized: Invalid API Key")
    paired = local_llm.pair(config, hosted)
    with pytest.raises(ProviderError) as caught:
        collect(paired)
    assert "401 Unauthorized" in str(caught.value), caught.value
    assert hosted.streams == 1, f"the hosted provider was called {hosted.streams} times, not once"
    assert not isinstance(paired, local_llm.LocalFirst), "nothing local was put in front of it"
