"""A model that cannot see is never handed a frame.

`supports_images` was declared on every adapter and read by nobody: the loop passed
`images=list(frames)` to whatever provider it had. For a hosted model that is right. For
a local one it was a silent lie - a text-only model given a screenshot answers about the
text it was given and ignores the picture, which reads as a model that is bad at the job
rather than one that was never shown it. And the CPU tier of the local table named
exactly such a model, so the tier recommended to every laptop with no discrete GPU was a
model that could not do the thing the product exists for.

So the question is asked in one place, `provider.base.sees_images`, and the loop uses
`images_for` to answer it. These tests hold both halves down: the answer per provider,
and the fact that the loop asks.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from drishti.engine import local_llm
from drishti.engine.provider.base import VISION_FAMILIES, images_for, model_sees, sees_images
from drishti.engine.types import Frame


class Fake:
    """A provider with a name and a declaration, which is all the gate reads."""

    def __init__(self, name: str, supports_images: bool = True) -> None:
        self.name = name
        self.supports_images = supports_images


def frame() -> Frame:
    return Frame(jpeg=b"jpeg", width=100, height=80, t=0.0)


def test_a_text_only_local_model_is_not_handed_a_frame() -> None:
    model = Fake("ollama:qwen3:4b")
    assert sees_images(model) is False
    assert images_for(model, [frame()]) == [], "a text-only model was handed a screenshot"


def test_a_vision_local_model_is_handed_the_frame() -> None:
    for name in ("ollama:qwen3-vl:2b", "ollama:qwen3-vl:8b", "ollama:llava:13b", "llamacpp:qwen2.5-vl-7b"):
        assert sees_images(Fake(name)) is True, name
        assert len(images_for(Fake(name), [frame()])) == 1, name


def test_a_hosted_model_keeps_its_own_declaration() -> None:
    assert sees_images(Fake("openai:gpt-6.1-terra")) is True
    assert sees_images(Fake("openai:gpt-6.1-terra", supports_images=False)) is False


def test_a_local_model_with_a_hosted_one_behind_it_is_not_blinded() -> None:
    """The handover provider may see; dropping the frame would blind the half that can."""
    assert sees_images(Fake("ollama:qwen3:4b then openai:gpt-6.1-terra")) is True


def test_a_name_that_is_not_a_known_vision_family_is_a_no() -> None:
    assert model_sees("qwen3:4b") is False
    assert model_sees("llama3.1:8b") is False
    assert model_sees("someorg/some-new-vl-model:7b") is False, "an unknown family was treated as able to see"
    assert model_sees("qwen/qwen3-vl-8b") is True, "the family is matched after the org prefix"
    assert model_sees("gemma3:1b") is False, "Gemma 3's 1B has no vision encoder"
    assert model_sees("gemma3:12b") is True


def test_the_extra_images_are_dropped_with_the_frames() -> None:
    assert images_for(Fake("ollama:qwen3:4b"), [frame()], [frame()]) == []
    assert len(images_for(Fake("ollama:qwen3-vl:2b"), [frame()], [frame()])) == 2


def test_every_tier_names_a_model_that_can_see() -> None:
    """The tier table cannot drift back to recommending a blind model."""
    for tier in local_llm.TIERS:
        assert tier.vision is True, tier.key
        for model in tier.models:
            assert model_sees(model), f"tier {tier.key} recommends {model}, which cannot read a picture"


def test_the_cpu_tier_is_a_vision_model_and_qwen3_4b_is_gone() -> None:
    cpu = local_llm.tier_for(None)
    assert cpu.key == "cpu"
    assert all(model_sees(model) for model in cpu.models), cpu.models
    assert "qwen3:4b" not in cpu.models, "the text-only model is back in the CPU tier"


def test_the_loop_asks_the_gate_rather_than_passing_every_frame() -> None:
    """A source check: the one line that builds the images must go through `images_for`."""
    source = (Path(__file__).resolve().parents[1] / "src" / "drishti" / "brain" / "loop.py").read_text(encoding="utf-8")
    assert "images = images_for(" in source, "the loop builds its own image list again"
    assert "images = list(frames) + self.extra_images" not in source


def test_a_provider_without_the_attribute_is_treated_as_blind() -> None:
    class Bare:
        name = "ollama:whatever"

    assert sees_images(Bare()) is False, "an unknown provider was handed frames"


def test_the_family_list_is_the_one_the_comment_names() -> None:
    """The tuple is the contract; a family added here is a model family that can see."""
    assert "qwen3-vl" in VISION_FAMILIES
    assert all(isinstance(name, str) and name for name in VISION_FAMILIES)


def test_a_frame_the_gate_dropped_is_reported_once_per_turn() -> None:
    """The sentence a person reads, and the log line a run is read from."""
    source = (Path(__file__).resolve().parents[1] / "src" / "drishti" / "brain" / "loop.py").read_text(encoding="utf-8")
    assert "cannot read pictures" in source
    assert '"no-vision"' in source


def _unused(_value: Any) -> None:  # keeps the Frame import meaningful for a future edit
    return None


def test_our_engines_planner_call_asks_the_gate_too() -> None:
    """The same question, on the engine this build runs by default.

    Measured on a real llama-server serving Qwen3-0.6B-Instruct Q4_K_M: the vendored
    loop dropped the frame, our engine passed it, and every turn came back HTTP 500
    "image input is not supported" - four retries, no plan, and a task that stopped
    with "the model server kept failing" while the model itself was answering in
    0.26 s. The gate existed and this call site did not ask it.
    """
    from drishti.engine.adapter import OurBrain

    seen: list[list[Frame]] = []

    class Budget:
        def stream(self, provider: Any, messages: Any, images: Any, max_tokens: int) -> Any:
            seen.append(list(images))
            return iter(())

    class Ring:
        def latest(self, count: int) -> list[Frame]:
            return [frame()]

    class Config:
        max_tokens = 100

    for name, expect in (("llamacpp:local", 0), ("llamacpp:qwen2.5-vl-7b", 1)):
        brain = object.__new__(OurBrain)
        brain.provider = Fake(name)
        brain.ring = Ring()
        brain.cfg = Config()
        brain._output_budget = Budget()
        list(brain._planner_call([]))
        assert len(seen[-1]) == expect, f"{name} was handed {len(seen[-1])} frame(s)"


def test_an_openai_compatible_server_on_this_machine_is_a_local_model() -> None:
    """`openai-compatible:` pointed at loopback is the same model as `llamacpp:`.

    The vendor name alone said "hosted", so a text-only GGUF served by llama-server
    through the compatible path was handed the screenshot and answered HTTP 500 on
    every turn. A compatible URL that is not loopback keeps its own declaration: that
    one may be somebody else's server, and its model may well see.
    """

    class Served(Fake):
        def __init__(self, name: str, base_url: str) -> None:
            super().__init__(name)
            self.base_url = base_url

    local = Served("openai-compatible:local", "http://127.0.0.1:8099/v1")
    assert sees_images(local) is False
    assert images_for(local, [frame()]) == []
    assert sees_images(Served("openai-compatible:qwen2.5-vl-7b", "http://127.0.0.1:8099/v1")) is True
    hosted = Served("openai-compatible:local", "https://api.example.com/v1")
    assert sees_images(hosted) is True, "a hosted compatible endpoint keeps its own declaration"
