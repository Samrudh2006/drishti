"""OpenRouter free-tier models that can actually see a screen.

Only IDs ending in `:free` belong here. Anything else can silently bill, and
this build is not allowed to spend. Verified against
https://openrouter.ai/api/v1/models on 2026-12-16: every entry below reported
prompt 0 and completion 0, and listed image in its input modalities.

Free tiers rate-limit. When one does, fall back to the local model; never to a
paid model.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class FreeModel:
    id: str
    context: int
    inputs: tuple[str, ...]
    note: str

    @property
    def sees_images(self) -> bool:
        return "image" in self.inputs

    @property
    def sees_audio(self) -> bool:
        return "audio" in self.inputs


FREE_VISION_MODELS: tuple[FreeModel, ...] = (
    FreeModel(
        "google/gemma-4-31b-it:free",
        262_144,
        ("image", "text", "video"),
        "best general pick for screen frames: largest of the Gemma pair, vision native",
    ),
    FreeModel(
        "nvidia/nemotron-3.5-super-vl:free",
        1_000_000,
        ("text", "image", "video"),
        "very long context, useful when the control list is big",
    ),
    FreeModel(
        "google/gemma-4-26b-a4b-it:free",
        262_144,
        ("image", "text", "video"),
        "lighter and usually faster than the 31b; good default when rate limited",
    ),
    FreeModel(
        "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
        256_000,
        ("text", "audio", "image", "video"),
        "takes audio too, but it is a reasoning model, so it is slower per step",
    ),
    FreeModel(
        "meta/muse-ember-1.1:free",
        1_048_576,
        ("text", "image", "video", "file", "audio"),
        "widest input support; least proven on UI grounding, try last",
    ),
)


def vision_model_ids() -> list[str]:
    return [model.id for model in FREE_VISION_MODELS if model.sees_images]


def pick(prefer: str | None = None) -> str:
    """The free model to put in config, or the caller's choice if it is free and sees images."""
    if prefer:
        wanted = prefer.strip()
        if not wanted.endswith(":free"):
            raise ValueError(f"{wanted!r} is not a :free model; this build does not spend")
        for model in FREE_VISION_MODELS:
            if model.id == wanted and model.sees_images:
                return wanted
        raise ValueError(f"{wanted!r} is not in the verified free vision list")
    return FREE_VISION_MODELS[0].id


def config_block(model: str | None = None, *, local_fallback: str = "ollama:qwen3-vl:8b") -> str:
    """The provider block to paste into the brain config."""
    chosen = pick(model)
    return (
        "# OpenRouter free tier only. No paid fallback, ever.\n"
        "[provider]\n"
        f'brain = "openrouter:{chosen}"\n'
        f'fallback = "{local_fallback}"\n'
        'on_rate_limit = "fallback"   # never "retry_paid"\n'
    )
