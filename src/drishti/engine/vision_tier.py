"""On-demand vision tier routing.

Ordinary turns use the fast non-thinking text/element planner with no screenshot.
A screenshot is sent to the vision model only when the UIA tree yields zero useful
elements or when the previous action failed verification.
"""

from __future__ import annotations

from dataclasses import dataclass

from .model_defaults import DEFAULT_SPEC, VISION_SPEC


@dataclass(frozen=True)
class TierChoice:
    use_vision: bool
    send_screenshot: bool
    spec: str
    reason: str


def needs_vision(*, useful_elements: int, verification_failed: bool) -> bool:
    return useful_elements <= 0 or bool(verification_failed)


def choose_tier(
    *,
    useful_elements: int,
    verification_failed: bool,
    text_spec: str = DEFAULT_SPEC,
    vision_spec: str = VISION_SPEC,
) -> TierChoice:
    if useful_elements <= 0:
        return TierChoice(
            use_vision=True,
            send_screenshot=True,
            spec=vision_spec,
            reason="no useful UIA elements",
        )
    if verification_failed:
        return TierChoice(
            use_vision=True,
            send_screenshot=True,
            spec=vision_spec,
            reason="previous action failed verification",
        )
    return TierChoice(
        use_vision=False,
        send_screenshot=False,
        spec=text_spec,
        reason="UIA elements available",
    )
