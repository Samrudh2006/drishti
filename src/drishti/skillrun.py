"""Running a skill: fixed steps first, the model only at a gap.

A skill is the cheap path: if the request matches one and the skill has a
recording, the steps replay exactly as recorded. The model is consulted at two
places only - a value the recording left out, and a target the screen no longer
shows. That is the whole design: determinism where the work is known, judgement
where it is not.

A skill with no recording falls back to its written steps, which are a plan for
the model rather than a recording of one, and says so in the result.
"""

from __future__ import annotations

import time

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .record import Recording, ReplayResult, Step, replay
from .record import Selector
from .skills import Skill, load_skills, match

Resolve = Callable[[Selector, str], bool]
Execute = Callable[[Step, str], None]
Ask = Callable[[str], str]


@dataclass
class SkillOutcome:
    ok: bool
    skill: str = ""
    matched: bool = False
    recorded: bool = False
    done: list[str] = field(default_factory=list)
    asked: list[str] = field(default_factory=list)
    reason: str = ""
    fallback_steps: list[str] = field(default_factory=list)
    question: str = ""

    def summary(self) -> str:
        if not self.matched:
            return "no skill matched; the model plans this one"
        if not self.recorded:
            return f"{self.skill}: no recording, so the written steps are the plan"
        if self.ok:
            return f"{self.skill}: replayed {len(self.done)} step(s)" + (f", asked {len(self.asked)} time(s)" if self.asked else "")
        return f"{self.skill}: stopped at step {len(self.done) + 1}: {self.reason}"


def run_skill(
    request: str,
    *,
    root: str | Path = "skills",
    resolve: Resolve | None = None,
    execute: Execute | None = None,
    ask: Ask | None = None,
    skills: list[Skill] | None = None,
    camera: Any = None,
    language: str = "en",
    camera_approved: bool = False,
) -> SkillOutcome:
    """Match the request, then replay the skill's recording if it has one."""
    folder = Path(root)
    catalogue = skills if skills is not None else (load_skills(folder) if folder.is_dir() else [])
    found = match(request, catalogue)
    if found is None:
        return SkillOutcome(ok=False, matched=False, reason="no skill matched")
    if "camera" in found.needs:
        # A skill that needs the lens asks first, in the user's language. It never
        # opens it on its own, whatever the skill says it does.
        from .vision import Camera, use_camera

        if camera is None:
            return SkillOutcome(
                ok=False,
                matched=True,
                skill=found.name,
                reason="this skill needs the camera and no camera is available here",
                question=use_camera(Camera(), reason=found.name, language=language).question,
            )
        granted = use_camera(camera, reason=found.name, language=language, approved=camera_approved)
        if not granted.ok:
            return SkillOutcome(
                ok=False,
                matched=True,
                skill=found.name,
                reason="the camera is off",
                question=granted.question,
            )
    recording = Recording.load(found.path)
    if recording is None:
        return SkillOutcome(
            ok=False,
            matched=True,
            recorded=False,
            skill=found.name,
            fallback_steps=list(found.expand()),
        )
    if resolve is None or execute is None:
        return SkillOutcome(
            ok=False,
            matched=True,
            recorded=True,
            skill=found.name,
            reason="this machine cannot resolve or carry out steps, so the recording was not replayed",
        )
    result: ReplayResult = replay(recording, resolve=resolve, execute=execute, ask=ask)
    return SkillOutcome(
        ok=result.ok,
        matched=True,
        recorded=True,
        skill=found.name,
        done=result.done,
        asked=result.asked,
        reason=result.reason,
    )


def skills_summary(root: str | Path = "skills") -> list[dict[str, object]]:
    """What each skill is, and whether it has a recording: for `drishti skills`."""
    folder = Path(root)
    if not folder.is_dir():
        return []
    out: list[dict[str, object]] = []
    for skill in load_skills(folder):
        recording = Recording.load(skill.path)
        out.append(
            {
                "name": skill.name,
                "when": list(skill.when),
                "steps": list(skill.steps),
                "recorded": recording is not None,
                "recorded_steps": len(recording.steps) if recording is not None else 0,
                "uses_points": recording.uses_points if recording is not None else False,
            }
        )
    return out


def browser_steps(page: Any, recording: Recording) -> tuple[Resolve, Execute]:
    """Resolve and carry out DOM steps on a live page.

    This is what makes a recorded browser task replay for real: the selectors in
    the recording are DOM selectors, so the page itself can confirm each target
    exists, and the click and the keystrokes go through the browser's own input
    path - no window focus, no coordinates.
    """

    def resolve(selector: Selector, value: str) -> bool:
        if not selector.dom:
            return False
        # Asked until a deadline, not once: a replay opens the page and then looks for a
        # control the page may still be building, and answering "not there" at that
        # moment stops a routine on a page that is only slow.
        from drishti.browser.cdp import wait_for_box

        return wait_for_box(page, selector.dom) is not None

    def execute(step: Step, value: str) -> None:
        if step.kind == "open":
            page.navigate(step.value)
            return
        if step.kind == "wait":
            time.sleep(max(0, int(value or "0")) / 1000.0)
            return
        if not step.selector.dom:
            raise RuntimeError(f"{step.kind} step has no DOM selector, and this page cannot take it")
        if step.kind == "click":
            page.click(step.selector.dom)
        elif step.kind == "type":
            page.type_text(step.selector.dom, value)
        elif step.kind == "key":
            page.focus(step.selector.dom)
            page.send("Input.dispatchKeyEvent", {"type": "keyDown", "key": value, "code": value})
            page.send("Input.dispatchKeyEvent", {"type": "keyUp", "key": value, "code": value})
        else:
            raise RuntimeError(f"this executor cannot {step.kind}")

    return resolve, execute


def recorded_url(recording: Recording) -> str:
    """The page a recording starts from, if it starts from one."""
    for step in recording.steps:
        if step.kind == "open" and step.value.startswith(("http://", "https://", "data:", "file://")):
            return step.value
    return ""
