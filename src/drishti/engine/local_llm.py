"""A local model on this machine: what it could run, what it has, and when to stop waiting.

Three jobs, and none of them installs anything:

- `device()` measures the GPU and its VRAM, and `suggest()` turns that into one
  tier - 8B class at 8 GB, 14B-30B quantized at 12 to 23 GB, 30B+ at 24 GB and
  up - with the exact command a person runs to get a model. It is a suggestion:
  `local_tier` or `local_llm` in config overrides it, and nothing is chosen for
  the person that they cannot change.
- `probe()` asks a running server which models it has, so "not pulled" is a fact
  rather than a guess.
- `choose()` and `LocalFirst` keep the hosted provider behind the local one. A
  local model that is not running, not pulled, or too slow to produce a first
  token hands the turn to the hosted provider, and says so in one sentence
  instead of failing quietly or stalling. When there is no usable provider behind
  it - no key for the hosted vendor, and nothing local to fall back to - the local
  model is used as it is, with no budget at all.
- a hosted key that is present and refused is treated as no key: the `401` is
  recorded for the run, and the model on this machine answers the turn instead of the
  task ending on "model failed".
- `choose()` also names a model the person did not: the one this machine can run
  when the named provider has no key (`local_when_no_key`), when its key was refused,
  and when the machine is offline with `local_llm` empty. Both are the cases where the alternative is no
  answer at all, both say which model and why in one sentence, and `local_llm`
  overrides either. A provider that can answer is never replaced.

No model is downloaded here, and none is bundled in the exe: a local model is
something the person installs and starts, and this module only reads what is
already there.
"""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import sys
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable, Sequence
from contextlib import aclosing
from dataclasses import dataclass

import httpx

from drishti import platform_hints
from drishti.config import DEFAULT_BASE_URLS, Config, key_vendor, split_spec
from drishti.engine.model_defaults import UPGRADE_MODEL
from drishti.engine.provider import get_provider, llamacpp, ollama
from drishti.engine.provider.base import Frame, Message, Provider, ProviderError, StreamTiming, ToolSpec
from .token_budget import OutputBudgetExhausted, TaskOutputBudget

__all__ = [
    "GIB",
    "LOCAL_VENDORS",
    "TIERS",
    "TIER_KEYS",
    "Choice",
    "Device",
    "LocalFirst",
    "LocalState",
    "Suggestion",
    "Tier",
    "choose",
    "clear_refusals",
    "device",
    "handover",
    "hosted_usable",
    "is_refusal",
    "machine_model",
    "mark_refused",
    "pair",
    "probe",
    "RefusedKeyFallback",
    "refused",
    "refused_handover",
    "report",
    "suggest",
    "tier_for",
]

GIB = 1 << 30
LOCAL_VENDORS = frozenset({"ollama", "llamacpp"})


@dataclass(frozen=True)
class Device:
    """The GPU this machine has, and the VRAM a model could use. None = not measured."""

    gpu: str
    vram: int | None
    source: str

    @property
    def line(self) -> str:
        if self.vram is None:
            return f"{self.gpu} (no VRAM measured)"
        return f"{self.gpu} ({self.vram / GIB:.1f} GiB VRAM, from {self.source})"


def device() -> Device:
    """Measure the GPU once: nvidia-smi for total VRAM, then the platform's own probe.

    `brain_budget.accelerator()` is the platform probe the first-run inventory
    already uses, and it answers a name with no usable VRAM on Windows by design
    (Win32_VideoController.AdapterRAM is a 32-bit field and can describe shared
    memory), so it is used here for the name only.
    """
    if binary := shutil.which("nvidia-smi"):
        try:
            output = subprocess.check_output(
                [binary, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                timeout=3,
                text=True,
                stderr=subprocess.DEVNULL,
            )
            rows = [
                (name.strip(), int(total.strip()) << 20)
                for line in output.splitlines()
                for name, total in [line.rsplit(",", 1)]
            ]
            if rows:
                gpu, vram = max(rows, key=lambda row: row[1])
                return Device(gpu, vram, "nvidia-smi")
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    if sys.platform == "darwin":
        try:
            total = int(subprocess.check_output(["/usr/sbin/sysctl", "-n", "hw.memsize"], timeout=2, text=True))
            # Unified memory is not VRAM: the GPU shares it with everything else,
            # so two thirds is the part a model may reasonably occupy.
            return Device("Apple silicon, unified memory", int(total * 2 / 3), "sysctl")
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    from drishti.engine.brain_budget import accelerator

    name, _free = accelerator()
    measured = not name.startswith("none")
    return Device(name, None, "name only" if measured else "none")


@dataclass(frozen=True)
class Tier:
    """One size class of model, with what it needs and how a person gets one.

    `vision` is not decoration. This product acts on what is on the screen, so a model
    that cannot read a picture is not a smaller answer to the same question - it is a
    model that will be handed an element table and no frame, and cannot do the half of
    the job that lives in the pixels. Every model in `models` is checked against the same
    family list the provider gate uses (`provider.base.model_sees`), so a text-only model
    cannot drift back into a recommendation.
    """

    key: str
    label: str
    models: tuple[str, ...]
    approx_gib: float
    because: str
    vision: bool = True


TIERS: tuple[Tier, ...] = (
    Tier("large", "30B+ class", ("qwen3-vl:32b", "gemma3:27b"), 20.0, "24 GB of VRAM or more"),
    Tier("mid", "8B-14B quantized", (UPGRADE_MODEL, "gemma3:12b"), 10.0, "12 to 23 GB of VRAM"),
    Tier("8b", "4B-8B quantized", (UPGRADE_MODEL, "gemma3:4b"), 5.5, "8 GB of VRAM"),
    # The CPU tier used to name `qwen3:4b`, a text-only model. That made the tier this
    # table recommends to every laptop with no discrete GPU a model that cannot see the
    # screen, which is the one thing this product is for. A 2B vision model of the same
    # family as the 8B the page offers is the smallest thing that can still do the job.
    Tier("cpu", "2B-4B vision, at CPU speed", ("qwen3-vl:2b", "qwen3-vl:4b"), 3.0, "no usable GPU memory"),
)
TIER_KEYS: tuple[str, ...] = tuple(tier.key for tier in TIERS)


def tier_for(vram: int | None) -> Tier:
    """The size class for a measured VRAM. Unmeasured is the CPU tier, never a promise."""
    if vram is not None:
        if vram >= 24 * GIB:
            return TIERS[0]
        if vram >= 12 * GIB:
            return TIERS[1]
        if vram >= 7 * GIB:
            return TIERS[2]
    return TIERS[3]


def tier_named(key: str) -> Tier:
    for tier in TIERS:
        if tier.key == key:
            return tier
    raise ValueError(f"unknown local tier {key!r}; known: {', '.join(TIER_KEYS)}")


def commands_for(spec: str) -> tuple[str, ...]:
    """What the person runs to get the model. Printed, never executed."""
    vendor, model = split_spec(spec)
    if vendor == "llamacpp":
        return ("llama-server -m <file>.gguf --port 8080",)
    if vendor == "ollama":
        return (f"ollama pull {model}",)
    return ()


@dataclass(frozen=True)
class Suggestion:
    """One tier, one spec, and the command that gets it. A suggestion, not a decision."""

    spec: str
    tier: Tier
    device: Device
    overridden: bool
    commands: tuple[str, ...]

    def line(self) -> str:
        head = f"{self.tier.label} ({self.tier.because}): {self.spec}"
        if self.overridden:
            head += " (set in config)"
        if self.commands:
            head += f". Get it with: {'; '.join(self.commands)}"
        return head + ". Drishti does not download models."


def suggest(config: Config | None = None, *, measured: Device | None = None) -> Suggestion:
    """The local model this machine could run, with the person's own choice winning."""
    config = config or Config()
    measured = measured or device()
    tier_key = str(getattr(config, "local_tier", "") or "").strip()
    tier = tier_named(tier_key) if tier_key else tier_for(measured.vram)
    override = str(getattr(config, "local_llm", "") or "").strip()
    if override:
        return Suggestion(override, tier, measured, True, commands_for(override))
    spec = f"ollama:{tier.models[0]}"
    return Suggestion(spec, tier, measured, bool(tier_key), commands_for(spec))


@dataclass(frozen=True)
class LocalState:
    """What a local server answered: ready, not running, or not installed at all."""

    server: str
    models: tuple[str, ...]

    def has(self, model: str) -> bool:
        return model in self.models or f"{model}:latest" in self.models


def probe(
    spec: str,
    config: Config | None = None,
    *,
    timeout: float = 0.8,
    transport: httpx.BaseTransport | None = None,
    which: Callable[[str], str | None] = shutil.which,
) -> LocalState:
    """Ask a local server which models it has. A read: nothing is pulled or started."""
    vendor, _model = split_spec(spec)
    if vendor not in LOCAL_VENDORS:
        raise ValueError(f"{spec!r} is not a local backend; use one of: {', '.join(sorted(LOCAL_VENDORS))}")
    try:
        base = config.base_url(vendor) if config is not None else DEFAULT_BASE_URLS.get(vendor, "")
    except ValueError as exc:
        # A base URL config refuses (cleartext to another host, credentials in it)
        # is a sentence a person can act on, not a traceback at session start.
        return LocalState(f"misconfigured: {exc}", ())
    models = (
        ollama.installed(base, timeout=timeout, transport=transport)
        if vendor == "ollama"
        else llamacpp.served(base, timeout=timeout, transport=transport)
    )
    if models is None:
        installed = vendor != "ollama" or which("ollama") is not None
        return LocalState("not running" if installed else "not installed", ())
    return LocalState("ready", models)


@dataclass(frozen=True)
class Choice:
    """The spec to use now, and - when it is not the local one - the sentence saying why."""

    spec: str
    local: bool
    reason: str
    sentence: str


def _hosted_key(config: Config, spec: str) -> bool:
    """Whether a spec's vendor has a key, or needs none. A local spec needs none."""
    vendor = key_vendor(spec)
    return vendor is None or vendor not in config.key_envs or bool(config.api_key(vendor))


# A key the server refused: present, so `_hosted_key` says yes, and dead, so the first
# call comes back 401. Remembered for the rest of the session, because a provider that
# answered 401 answers 401 on the next turn too, and the model on this machine should
# not stay parked behind it while turn after turn ends on the same refusal. A new
# session starts with nothing refused, so replacing the key is enough.
_REFUSED: set[str] = set()


def _vendor(name: str) -> str:
    """The vendor part of a spec: `openrouter:google/gemini-3.1-flash-lite` -> openrouter."""
    return str(name or "").split(":", 1)[0]


def refused(name: str) -> bool:
    """Whether this provider's key was refused during this run.

    Compared by vendor, because the same provider arrives here in two shapes: an
    adapter's own name (`openrouter`) from `LocalFirst`, and the configured spec
    (`openrouter:google/gemini-3.1-flash-lite`) from `choose()`. One refusal has to
    cover both, or the two halves of this fix disagree about the same key.
    """
    vendor = _vendor(name)
    if not vendor:
        return False
    return any(_vendor(entry) == vendor for entry in _REFUSED)


def mark_refused(name: str) -> None:
    """Record a refused key, so the local model stops waiting behind that provider."""
    if name:
        _REFUSED.add(name)


def clear_refusals() -> None:
    """Forget every refusal: for a test, and for a key that has just been replaced."""
    _REFUSED.clear()


def is_refusal(exc: BaseException) -> bool:
    """Whether a provider failure is the key being refused, not the model failing.

    Read from the failure the adapters already build - kind `auth`, or a 401/403 - and
    from the sentence when an adapter raised without one, because the difference
    decides whether the person is told to replace a key or to try again.
    """
    failure = getattr(exc, "failure", None)
    if failure is not None:
        if str(getattr(failure, "kind", "")) == "auth":
            return True
        if getattr(failure, "status", None) in (401, 403):
            return True
    text = str(exc).lower()
    return any(
        phrase in text
        for phrase in ("invalid api key", "incorrect api key", "unauthorized", "authentication", " 401")
    )


def answers_alone(config: Config | None = None) -> bool:
    """Whether the planner that answers this turn is the local model with nothing behind it.

    `pair()` puts a local model in front of a hosted provider, and a slow local model
    hands the turn over. Two setups have nothing behind the local one: offline, where
    the local model is the only provider, and a hosted provider with no key, which
    raises at its first call. There the local model plans the whole turn, and that is
    the case the compact prompt was measured for: `qwen2.5:1.5b` on a CPU laptop went
    from 2,619 prompt tokens and an 88 s cold `prompt_eval` to 319 tokens and 7 s.
    A machine set to a mid or large local model keeps the full prompt, because it has
    the speed to read it and the compact prompt names four verbs instead of all of them.
    """
    config = config or Config()
    tier = str(getattr(config, "local_tier", "") or "").strip()
    if tier in ("mid", "large"):
        return False
    from drishti import offline

    if offline.on(config):
        return True
    hosted = str(getattr(config, "provider", "") or "")
    if _hosted_key(config, hosted) and not refused(hosted):
        return False
    # No usable hosted provider: the only thing that can answer is the local model,
    # named in config or the one already running here (`local_when_no_key`).
    return bool(str(getattr(config, "local_llm", "") or "").strip()) or bool(
        getattr(config, "local_when_no_key", True)
    )


def model_on_machine(config: Config, state: LocalState, spec: str = "") -> str:
    """The model a running server has that can see a screen, named as a spec.

    The suggestion is tried first, because it is the size class this machine's GPU
    was measured for. When it is not pulled, the first pulled model that can read a
    picture is used instead: a person who already downloaded `qwen3-vl:8b` should not
    be told to pull the 2b as well. A text-only model is never chosen - the product
    acts on a screen, and a model that cannot see one would be guessing.
    """
    from drishti.engine.provider.base import model_sees

    vendor, model = split_spec(spec or suggest(config).spec)
    if model and state.has(model) and model_sees(model):
        return f"{vendor}:{model}"
    for name in state.models:
        if model_sees(name):
            return f"{vendor}:{name}"
    return ""


def choose(
    config: Config | None = None,
    *,
    state: LocalState | None = None,
    first_token_s: float | None = None,
    hosted: str = "",
    probe_local: Callable[[str, Config], LocalState] | None = None,
) -> Choice:
    """Local when it is there and quick enough, hosted otherwise, with the reason in words.

    Three things put a local model in front of the hosted one, in this order: the
    person named it (`local_llm`), the machine is set to offline (`offline = true`,
    where the local model is the only provider and no fallback exists), or the named
    provider has no key and a vision model is already running here
    (`local_when_no_key`). The last one is the first-run case: the model is on the
    machine, the person has done the right thing, and the run used to end on a
    missing key instead.
    """
    from drishti import offline

    config = config or Config()
    hosted = hosted or config.provider
    ask = probe_local or probe
    spec = str(getattr(config, "local_llm", "") or "").strip()
    if not spec and offline.on(config):
        spec = offline.spec_for(config)[0]
    has_key = _hosted_key(config, hosted)
    dead_key = refused(hosted)
    if not spec and getattr(config, "local_when_no_key", True) and (not has_key or dead_key):
        # A local server is only asked when the named provider cannot answer: this
        # never overrides a provider that has a key and answers with it. A key that was
        # refused this run counts as not answering - it is present, so `_hosted_key`
        # says yes, and it is dead, so every turn would end on a 401 while the model on
        # this machine was never asked.
        suggested = suggest(config)
        found = state if state is not None else ask(suggested.spec, config)
        if found.server == "ready":
            picked = model_on_machine(config, found, suggested.spec)
            if picked:
                vendor, model = split_spec(picked)
                if dead_key:
                    sentence = (
                        f"{split_spec(hosted)[0]} refused its key, and {model} is on this machine; "
                        "using it. Replace the key to use the hosted model again."
                    )
                    return Choice(picked, True, "key_refused", sentence)
                sentence = (
                    f"No key for {split_spec(hosted)[0]}, and {model} is on this machine; using it. "
                    "Set local_llm to make that choice yours."
                )
                return Choice(picked, True, "no_key", sentence)
    if not spec:
        return Choice(hosted, False, "not configured", "")
    vendor, model = split_spec(spec)
    if vendor not in LOCAL_VENDORS:
        known = " or ".join(f"{name}:<model>" for name in sorted(LOCAL_VENDORS))
        sentence = f"local_llm = {spec!r} is not a local backend; local models are {known}. Using {hosted} instead."
        return Choice(hosted, False, "not_local", sentence)
    if state is None:
        state = ask(spec, config)
    if state.server != "ready":
        advice = (
            'Fix that address, or set local_llm = "" to stop asking for it.'
            if state.server.startswith("misconfigured")
            else 'Start it, or set local_llm = "" to stop asking for it.'
        )
        sentence = f"Local model {spec} is not answering ({state.server}); using {hosted} instead. {advice}"
        return Choice(hosted, False, state.server.split(":")[0].replace(" ", "_"), sentence)
    if not state.has(model):
        pull = " ".join(commands_for(spec)) or "pull the model once"
        sentence = (
            f"Local model {model} is not there yet; run `{pull}` once. "
            f"Using {hosted} until then. Drishti does not download models for you."
        )
        return Choice(hosted, False, "not_pulled", sentence)
    budget = float(getattr(config, "local_first_token_s", 4.0) or 4.0)
    if first_token_s is not None and first_token_s > budget:
        sentence = (
            f"Local model {model} took {first_token_s:.1f} s to its first token, over the {budget:.1f} s budget; "
            f"using {hosted} instead."
        )
        return Choice(hosted, False, "too_slow", sentence)
    return Choice(spec, True, "", "")


def hosted_usable(config: Config, provider: Provider) -> bool:
    """Whether the provider behind the local one can actually answer a turn.

    A hosted vendor with no key is not a fallback: it is a provider that raises at the
    first call. Sitting the local model in front of it means every turn waits out
    `local_first_token_s` and then fails on the missing key, which on a machine whose
    only model is the local one is the difference between a slow answer and no answer.
    A vendor that needs no key - a server on this machine, the scripted demo, the
    person's own `codex` - is a real fallback and keeps the budget.
    """
    name = str(getattr(provider, "name", "") or "")
    # A refused key is not a fallback either: it raises at the first call, which is the
    # case this function exists to keep out from behind the local model.
    return not name or (_hosted_key(config, name) and not refused(name))


_WHY = {
    "timeout": "was too slow",
    "unusable": "answered with something unusable",
    "unavailable": "did not answer",
    "quota": "ran out of its allowance",
}


def handover(local: str, reason: str, hosted: str) -> str:
    """One sentence for the moment a local model hands the turn to the hosted one.

    With no hosted provider behind it there is nothing to hand to, and the
    sentence says that rather than promising a fallback that does not exist.
    """
    what = _WHY.get(reason, "did not answer")
    if not hosted:
        return f"Local model {local} {what}, and there is no hosted provider behind it."
    return f"Local model {local} {what}; answering with {hosted} instead."


def refused_handover(hosted: str, local: str) -> str:
    """One sentence for the moment a hosted key is refused and the local model answers.

    A person reads this instead of "model failed": what happened, what answered
    instead, and the one action that puts the hosted model back.
    """
    return (
        f"{hosted} refused its key; answering with {local} instead. "
        f"Replace the key to use {hosted} again."
    )


def _timing_of(provider: Provider, fallback: StreamTiming) -> StreamTiming:
    """The answering provider's own timing marks, or ours when it keeps none."""
    timing = getattr(provider, "timing", None)
    return timing if isinstance(timing, StreamTiming) else fallback


class Announced:
    """A provider that says one sentence, once, before its first turn.

    The sentence for a model chosen for the person ("no key for openrouter, and
    qwen3-vl:2b is on this machine") has to reach them before the work starts, and
    `pair()` is not async: this is the one place a sentence can be said from inside
    the stream the brain already awaits.
    """

    def __init__(self, provider: Provider, sentence: str, tell: Callable[[str], Awaitable[None]]) -> None:
        self.provider = provider
        self.sentence = sentence
        self.tell = tell
        self.name = provider.name
        self.supports_images = bool(getattr(provider, "supports_images", False))
        self.supports_audio_in = bool(getattr(provider, "supports_audio_in", False))
        self._said = False

    @property
    def timing(self) -> StreamTiming:
        return _timing_of(self.provider, StreamTiming())

    async def _say(self) -> None:
        if not self._said:
            self._said = True
            await self.tell(self.sentence)

    async def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[Frame] = (),
        tools: Sequence[ToolSpec] = (),
        max_tokens: int = 800,
    ) -> AsyncIterator[str]:
        await self._say()
        async for text in self.provider.stream(messages, images=images, tools=tools, max_tokens=max_tokens):
            yield text

    async def stream_budgeted(
        self, messages: list[Message], *, images: Sequence[Frame], max_tokens: int, output_budget: TaskOutputBudget,
    ) -> AsyncIterator[str]:
        await self._say()
        async for text in output_budget.backend_stream(
            self.provider, messages, images=images, tools=(), max_tokens=max_tokens,
        ):
            yield text


class LocalFirst:
    """A local model with the hosted provider behind it.

    The handover happens before the first token and never after one: once a local
    reply has started, switching would send the brain two answers to one request.
    `tell` receives the sentence a person reads, once per handover.
    """

    supports_images = True
    supports_audio_in = False

    def __init__(
        self,
        local: Provider,
        hosted: Provider,
        *,
        budget: float,
        tell: Callable[[str], Awaitable[None]] | None = None,
    ) -> None:
        self.local = local
        self.hosted = hosted
        self.budget = budget
        self.tell = tell
        self.name = f"{local.name} then {hosted.name}"
        self._timing = StreamTiming()
        self.answering: Provider | None = None
        self.last_reason = ""

    @property
    def timing(self) -> StreamTiming:
        """The answering provider's own marks, read live.

        A provider starts a fresh `StreamTiming` when it streams, so a reference
        copied before the call would be the empty object left over from the
        provider that did not answer. Reading through to the answerer keeps the
        brain's latency marks on the reply that exists.
        """
        answerer = self.answering
        return self._timing if answerer is None else _timing_of(answerer, self._timing)

    async def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[Frame] = (),
        tools: Sequence[ToolSpec] = (),
        max_tokens: int = 800,
    ) -> AsyncIterator[str]:
        async with aclosing(self._stream(messages, images=images, tools=tools, max_tokens=max_tokens)) as stream:
            async for text in stream:
                yield text

    async def stream_budgeted(
        self, messages: list[Message], *, images: Sequence[Frame], max_tokens: int, output_budget: TaskOutputBudget,
    ) -> AsyncIterator[str]:
        async with aclosing(self._stream(
            messages, images=images, tools=(), max_tokens=max_tokens, output_budget=output_budget,
        )) as stream:
            async for text in stream:
                yield text

    async def _stream(
        self, messages: list[Message], *, images: Sequence[Frame], tools: Sequence[ToolSpec], max_tokens: int,
        output_budget: TaskOutputBudget | None = None,
    ) -> AsyncGenerator[str, None]:
        def attempt(provider: Provider) -> AsyncIterator[str]:
            if output_budget is not None:
                return output_budget.backend_stream(provider, messages, images=images, tools=tools, max_tokens=max_tokens)
            return provider.stream(messages, images=images, tools=tools, max_tokens=max_tokens)

        reason = ""
        first: str | None = None
        stream = attempt(self.local)
        try:
            async with asyncio.timeout(self.budget):
                first = await anext(stream)
        except StopAsyncIteration:
            reason = "unusable"
        except TimeoutError:
            reason = "timeout"
        except OutputBudgetExhausted:
            raise
        except (ProviderError, httpx.HTTPError, OSError):
            reason = "unavailable"
        if first is not None:
            self.answering = self.local
            try:
                yield first
                async for text in stream:
                    yield text
            finally:
                close = getattr(stream, "aclose", None)
                if close is not None:
                    await close()
            return
        self.last_reason = reason
        close = getattr(stream, "aclose", None)
        if close is not None:
            await close()
        if self.tell is not None:
            await self.tell(handover(self.local.name, reason, self.hosted.name))
        self.answering = self.hosted
        stream = attempt(self.hosted)
        head: str | None = None
        try:
            head = await anext(stream)
        except StopAsyncIteration:
            head = None
        except (ProviderError, httpx.HTTPError, OSError) as exc:
            close = getattr(stream, "aclose", None)
            if close is not None:
                await close()
            if not is_refusal(exc):
                raise
            # The key was refused. Remember it for the rest of the run, so the next turn
            # does not spend itself on the same 401, and answer with the model on this
            # machine rather than ending the task on a key the person can replace.
            mark_refused(self.hosted.name)
            self.last_reason = "refused"
            if self.tell is not None:
                await self.tell(refused_handover(self.hosted.name, self.local.name))
            self.answering = self.local
            local_stream = attempt(self.local)
            try:
                async for text in local_stream:
                    yield text
            finally:
                close = getattr(local_stream, "aclose", None)
                if close is not None:
                    await close()
            return
        try:
            if head is not None:
                yield head
                async for text in stream:
                    yield text
        finally:
            close = getattr(stream, "aclose", None)
            if close is not None:
                await close()


def machine_model(config: Config | None = None) -> Provider | None:
    """The model on this machine, or None, asked before any key has been refused.

    `choose()` cannot answer this while a key is present: a key that has not been tried
    yet looks usable. This asks the other question - is there a model here that could
    answer - so the provider is only wrapped in a fallback when a fallback exists.
    Nothing is started or downloaded by asking.
    """
    config = config or Config()
    if not getattr(config, "local_when_no_key", True):
        return None
    spec = str(getattr(config, "local_llm", "") or "").strip()
    if spec and split_spec(spec)[0] not in LOCAL_VENDORS:
        return None
    suggested = suggest(config)
    found = probe(spec or suggested.spec, config)
    if found.server != "ready":
        return None
    picked = model_on_machine(config, found, spec or suggested.spec)
    if not picked:
        return None
    try:
        return get_provider(picked, config)
    except ValueError:
        return None


class RefusedKeyFallback:
    """A hosted provider that hands a refused key back to the model on this machine.

    Invisible until the server refuses the key: until then every call goes straight
    through and the wrapper adds nothing to the turn. On a refusal it records it, so the
    next turn does not spend itself on the same 401, and answers this turn with the model
    already running here. With nothing local to answer it raises the refusal exactly as
    the bare provider would, because a missing local model is not a reason to pretend an
    answer exists.

    This is the case `choose()` cannot see coming: a key in the environment makes the
    hosted provider look usable, and the refusal only arrives on the first call.

    The model on this machine is looked for only when a key has actually been refused.
    Asking before that would be a local probe on every session start, and a live hosted
    key must never cost that: it is the rule `test_serve_local_model.py` holds, and it is
    also the reason nothing here is discovered until it is needed.
    """

    def __init__(
        self,
        hosted: Provider,
        config: Config,
        local: Provider | None = None,
        *,
        tell: Callable[[str], Awaitable[None]] | None = None,
    ) -> None:
        self.hosted = hosted
        self.config = config
        self.local = local
        self.tell = tell
        self.name = hosted.name
        self.supports_images = bool(getattr(hosted, "supports_images", True))
        self.supports_audio_in = bool(getattr(hosted, "supports_audio_in", False))
        self.answering: Provider | None = hosted
        self._timing = StreamTiming()

    @property
    def timing(self) -> StreamTiming:
        """The answering provider's own marks, read live, as `LocalFirst` does."""
        answerer = self.answering
        return self._timing if answerer is None else _timing_of(answerer, self._timing)

    async def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[Frame] = (),
        tools: Sequence[ToolSpec] = (),
        max_tokens: int = 800,
    ) -> AsyncIterator[str]:
        async with aclosing(self._stream(messages, images=images, tools=tools, max_tokens=max_tokens)) as stream:
            async for text in stream:
                yield text

    async def stream_budgeted(
        self, messages: list[Message], *, images: Sequence[Frame], max_tokens: int, output_budget: TaskOutputBudget,
    ) -> AsyncIterator[str]:
        async with aclosing(self._stream(
            messages, images=images, tools=(), max_tokens=max_tokens, output_budget=output_budget,
        )) as stream:
            async for text in stream:
                yield text

    async def _stream(
        self, messages: list[Message], *, images: Sequence[Frame], tools: Sequence[ToolSpec], max_tokens: int,
        output_budget: TaskOutputBudget | None = None,
    ) -> AsyncGenerator[str, None]:
        def attempt(provider: Provider) -> AsyncIterator[str]:
            if output_budget is not None:
                return output_budget.backend_stream(provider, messages, images=images, tools=tools, max_tokens=max_tokens)
            return provider.stream(messages, images=images, tools=tools, max_tokens=max_tokens)

        stream = attempt(self.hosted)
        head: str | None = None
        try:
            head = await anext(stream)
        except StopAsyncIteration:
            head = None
        except (ProviderError, httpx.HTTPError, OSError) as exc:
            close = getattr(stream, "aclose", None)
            if close is not None:
                await close()
            if not is_refusal(exc):
                raise
            mark_refused(self.hosted.name)
            local = self.local or machine_model(self.config)
            if local is None:
                # Nothing on this machine to answer: the refusal stands, exactly as
                # the bare provider would have raised it.
                raise
            self.local = local
            if self.tell is not None:
                await self.tell(refused_handover(self.hosted.name, local.name))
            self.answering = local
            local_stream = attempt(local)
            try:
                async for text in local_stream:
                    yield text
            finally:
                close = getattr(local_stream, "aclose", None)
                if close is not None:
                    await close()
            return
        try:
            if head is not None:
                yield head
                async for text in stream:
                    yield text
        finally:
            close = getattr(stream, "aclose", None)
            if close is not None:
                await close()


def pair(
    config: Config,
    hosted: Provider,
    *,
    tell: Callable[[str], Awaitable[None]] | None = None,
    state: LocalState | None = None,
) -> Provider:
    """`hosted` with the configured local model in front of it, or `hosted` alone.

    If no local model is selected, the provider comes back untouched. A session
    can then check that exact spec for its key without probing twice.

    A local model with nothing usable behind it comes back on its own, with no budget:
    a budget over a provider that cannot answer spends the wait on every turn and then
    fails on a missing key, instead of using the model that is on this machine.
    """
    choice = choose(config, state=state)
    if not choice.local:
        # No local model is chosen ahead of the hosted one, so nothing here can see a
        # refused key until the first call. The wrapper watches for exactly that, and it
        # looks for a model on this machine only once a key has been refused: asking now
        # would be a local probe while a hosted key looks live, which a live key must not
        # cost. With nothing local at that point, the refusal is raised as before.
        return RefusedKeyFallback(hosted, config, tell=tell)
    local = get_provider(choice.spec, config)
    from drishti import offline

    if offline.on(config) or not hosted_usable(config, hosted):
        # Offline means offline: no provider behind the local one, so there is
        # nothing for a slow or missing local model to hand the turn to. And a
        # hosted provider with no key is not a fallback - it raises at the first
        # call - so the local model stands alone there too.
        chosen: Provider = local
    else:
        budget = float(getattr(config, "local_first_token_s", 4.0) or 4.0)
        chosen = LocalFirst(local, hosted, budget=budget, tell=tell)
    if choice.sentence and tell is not None:
        return Announced(chosen, choice.sentence, tell)
    return chosen


def report(
    config: Config | None = None,
    *,
    measured: Device | None = None,
    state: LocalState | None = None,
) -> list[str]:
    """The lines `drishti local` prints: what this machine has, and what Drishti would use."""
    config = config or Config()
    measured = measured or device()
    suggestion = suggest(config, measured=measured)
    vendor, model = split_spec(suggestion.spec)
    if state is None:
        try:
            state = probe(suggestion.spec, config)
        except ValueError:
            state = LocalState("not a local backend", ())
    from drishti import offline

    lines = []
    if offline.on(config):
        # Said first, because it decides what every line after it means: the hosted
        # provider named in config is not called, and neither is anything else off
        # this machine.
        lines.append(
            "Offline: on (offline = true). Hosted providers and network features are refused; "
            "the model below answers, and nothing leaves this machine."
        )
    lines += [f"GPU: {measured.line}", f"suggests: {suggestion.line()}"]
    try:
        where = config.base_url(vendor)
    except ValueError as exc:
        where = f"an address config refuses ({exc})"
    if vendor == "ollama":
        server = f"Ollama: {state.server}, at {where}"
    else:
        server = f"llama.cpp: {state.server}, at {where}"
        loaded = llamacpp.loaded(where) if state.server == "ready" else None
        if loaded is not None and loaded.model_path:
            server += f", serving {loaded.line()}"
    if state.models:
        server += f", {len(state.models)} model(s): {', '.join(state.models[:6])}"
    lines.append(server)
    named = str(getattr(config, "local_llm", "") or "").strip()
    if state.server == "ready" and model:
        if state.has(model):
            lines.append(
                f"{model} is there. Drishti will use it."
                if named
                else f"{model} is there. Drishti will use it when local_llm names it."
            )
        else:
            get = " ".join(commands_for(suggestion.spec))
            lines.append(f"{model} is not there; run `{get}` once. drishti local never downloads it.")
    elif state.server in ("not running", "not installed") and vendor == "ollama":
        lines.append(platform_hints.ollama_install_hint())
    elif state.server.startswith("misconfigured"):
        lines.append(f"Fix the {vendor} base URL first: {state.server}")
    choice = choose(config, state=state)
    if str(getattr(config, "local_llm", "") or "").strip():
        lines.append(f"local_llm = {config.local_llm}: " + (choice.sentence or f"using {choice.spec}."))
    else:
        lines.append(f'local_llm is off. To use a local model, set local_llm = "{suggestion.spec}" in config.toml.')
    return lines
