"""Deterministic UIA record-and-replay skills: zero model calls, sub-second replay."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, Sequence

from drishti.structure.elements import Element, refuse_missing_control


@dataclass(frozen=True)
class SkillStep:
    kind: str  # "click_name" | "type_text" | "press_key"
    target: str = ""
    value: str = ""


@dataclass(frozen=True)
class UiaSkill:
    name: str
    steps: tuple[SkillStep, ...]


@dataclass(frozen=True)
class ReplayResult:
    ok: bool
    model_calls: int
    elapsed_ms: float
    steps_run: int
    reason: str = ""


def compile_skill(name: str, steps: Sequence[SkillStep]) -> UiaSkill:
    cleaned = name.strip()
    if not cleaned:
        raise ValueError("skill name must not be empty")
    return UiaSkill(name=cleaned, steps=tuple(steps))


def _find_actionable(target: str, elements: Sequence[Element]) -> Element | None:
    needle = target.strip().casefold()
    for el in elements:
        if el.rect is None or el.rect.is_empty():
            continue
        if not el.supported():
            continue
        label = el.label()
        if label and needle in label.casefold():
            return el
    return None


def _about(step: SkillStep) -> str:
    """What a step was about to do, in the words a person reads in a stopped run."""
    if step.kind == "click_name":
        return f'click "{step.target}"'
    if step.kind == "type_text":
        return f"type {step.value!r}"
    if step.kind == "press_key":
        return f"press {step.value}"
    return f"{step.kind} {step.target}".strip()


def replay_skill(
    skill: UiaSkill,
    *,
    elements_provider: Callable[[], Sequence[Element]],
    executor: Callable[[str, object], None],
    frame_seq: Callable[[], int] | None = None,
    wait_for_newer: Callable[[int], bool] | None = None,
) -> ReplayResult:
    """Replay a recorded skill, one action at a time, on a screen that moved.

    Every step but the last waits for a frame captured after the action it just ran,
    because the next step was recorded against the screen that action produced. Acting
    without that wait is how one recording presses two things on the same picture.

    A caller that cannot say when a newer frame arrived does not replay blind: the run
    stops after the first step and says which step it stopped at and what it was about
    to do. A replay that cannot see the screen is a replay that cannot be checked.
    """
    t0 = time.perf_counter()
    ran = 0
    for index, step in enumerate(skill.steps, 1):
        if step.kind == "click_name":
            elements = elements_provider()
            refusal = refuse_missing_control(step.target, elements)
            if refusal is not None:
                return ReplayResult(
                    ok=False,
                    model_calls=0,
                    elapsed_ms=(time.perf_counter() - t0) * 1000.0,
                    steps_run=ran,
                    reason=refusal,
                )
            el = _find_actionable(step.target, elements)
            if el is None or el.rect is None:
                return ReplayResult(
                    ok=False,
                    model_calls=0,
                    elapsed_ms=(time.perf_counter() - t0) * 1000.0,
                    steps_run=ran,
                    reason=f'refused: no control named "{step.target}" in the current element tree',
                )
            executor("click", el.rect.center)
            ran += 1
        elif step.kind == "type_text":
            executor("type", step.value)
            ran += 1
        elif step.kind == "press_key":
            executor("press", step.value)
            ran += 1
        else:
            return ReplayResult(
                ok=False,
                model_calls=0,
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
                steps_run=ran,
                reason=f"unsupported skill step kind: {step.kind!r}",
            )
        if index < len(skill.steps):
            nxt = skill.steps[index]
            if frame_seq is None or wait_for_newer is None:
                return ReplayResult(
                    ok=False,
                    model_calls=0,
                    elapsed_ms=(time.perf_counter() - t0) * 1000.0,
                    steps_run=ran,
                    reason=(
                        f"stopped after step {index} ({_about(step)}): nothing can say the screen moved, "
                        f"so step {index + 1} ({_about(nxt)}) would act on the same picture"
                    ),
                )
            if not wait_for_newer(frame_seq()):
                return ReplayResult(
                    ok=False,
                    model_calls=0,
                    elapsed_ms=(time.perf_counter() - t0) * 1000.0,
                    steps_run=ran,
                    reason=(
                        f"stopped at step {index + 1} ({_about(nxt)}): the screen did not move after "
                        f"step {index} ({_about(step)}), so the next step would act on the same picture"
                    ),
                )
    return ReplayResult(
        ok=True,
        model_calls=0,
        elapsed_ms=(time.perf_counter() - t0) * 1000.0,
        steps_run=ran,
    )
