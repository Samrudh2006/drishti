"""Draft skills, and the review mode they run in until they are accepted once.

A skill that was drafted by inspecting an app - or recorded from one run - has not
earned the right to run unattended. It says so with a `draft: true` line, and while
that line is there the skill runs in review: every step is shown before it happens,
and a step only happens after a yes. One full accepted run removes the draft, which
is the smallest honest definition of "he accepted it once".

Nothing here decides what a step means. It decides who is asked, in what order, and
what happens when the answer is no.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .skills import Skill, SkillError

DRAFT_KEY = "draft"


def is_draft(skill: Skill) -> bool:
    """A skill is a draft while its front matter says so, or a DRAFT file sits beside it."""
    if (skill.path / "DRAFT").is_file():
        return True
    raw = (skill.path / "SKILL.md").read_text(encoding="utf-8")
    match = re.search(r"^draft:\s*(true|yes|1)\s*$", raw, re.IGNORECASE | re.MULTILINE)
    return bool(match)


@dataclass
class Review:
    """What happened while reviewing: every step, its answer, and the result."""

    steps: list[str] = field(default_factory=list)
    asked: list[str] = field(default_factory=list)
    ran: list[str] = field(default_factory=list)
    refused: list[str] = field(default_factory=list)
    completed: bool = False

    def render(self) -> str:
        lines = [f"reviewing {len(self.steps)} step{'s' if len(self.steps) != 1 else ''}"]
        for step in self.steps:
            if step in self.refused:
                lines.append(f"  [no]  {step}")
            elif step in self.ran:
                lines.append(f"  [did] {step}")
            else:
                lines.append(f"  [ ]   {step}")
        return "\n".join(lines)


def run_review(
    skill: Skill,
    *,
    ask: Callable[[str], bool],
    execute: Callable[[str], tuple[bool, str]],
    values: dict[str, str] | None = None,
) -> Review:
    """Run a draft skill one step at a time, asking before each.

    A no stops the run and leaves the rest unasked: a review that keeps asking after
    a no is not a review, it is a nag.
    """
    steps = skill.expand(**(values or {}))
    review = Review(steps=steps)
    for step in steps:
        review.asked.append(step)
        if not ask(step):
            review.refused.append(step)
            return review
        ok, _detail = execute(step)
        if not ok:
            # A failed step ends the review: the draft needs fixing before it can be
            # accepted, and pretending the run was fine would defeat the point.
            return review
        review.ran.append(step)
    review.completed = True
    return review


def accept(skill: Skill, review: Review) -> Skill:
    """Mark a draft accepted, but only after a review that actually ran every step."""
    if not review.completed or review.refused:
        raise SkillError(
            "a draft is only accepted after one full run in review, with no step refused"
        )
    if len(review.ran) != len(review.steps):
        raise SkillError("a draft is only accepted after every step has run")
    doc = skill.path / "SKILL.md"
    text = doc.read_text(encoding="utf-8")
    text = re.sub(r"^draft:\s*(true|yes|1)\s*$\n?", "", text, flags=re.IGNORECASE | re.MULTILINE)
    doc.write_text(text, encoding="utf-8")
    (skill.path / "DRAFT").unlink(missing_ok=True)
    return skill


def mark_draft(skill: Skill, *, why: str = "") -> Path:
    """Mark a skill as a draft: the line in the front matter, and a marker file."""
    doc = skill.path / "SKILL.md"
    text = doc.read_text(encoding="utf-8")
    if not re.search(r"^draft:", text, re.MULTILINE):
        head, rest = text.split("---", 2)[1], text.split("---", 2)[2]
        text = f"---{head}draft: true\n---{rest}"
        doc.write_text(text, encoding="utf-8")
    marker = skill.path / "DRAFT"
    marker.write_text(why or "drafted, not yet accepted\n", encoding="utf-8")
    return marker


def gate(skill: Skill, *, ask: Callable[[str], bool], execute: Callable[[str], tuple[bool, str]]) -> Review | None:
    """Review a draft, or return None when the skill is not a draft (run it normally)."""
    if not is_draft(skill):
        return None
    return run_review(skill, ask=ask, execute=execute)
