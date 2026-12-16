"""Skills: a repeatable job as a directory, not as model improvisation.

A skill is a folder with a `SKILL.md` that carries a name, the phrases that
should select it, and the fixed steps to run. Optional scripts sit next to it.
The brain matches a request to a skill, and the skill's steps run instead of the
model inventing a plan.

Format (ours, deliberately small):

    ---
    name: make-a-deck
    when: make a presentation, deck, slides, ppt
    steps:
      - make a presentation about {topic}
      - open the file
    ---
    Anything below the front matter is guidance for the model, not executed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,48}$")
STOPWORDS = frozenset(
    "a an the me my i to of for on in and please can you could would with about".split()
)


def _words(text: str) -> set[str]:
    return {word for word in re.findall(r"[a-z0-9]+", text.lower()) if word not in STOPWORDS}


class SkillError(ValueError):
    """A skill directory that cannot be used, with the reason named."""


@dataclass(frozen=True)
class Skill:
    name: str
    when: tuple[str, ...]
    steps: tuple[str, ...]
    body: str
    path: Path
    scripts: tuple[Path, ...] = ()
    needs: tuple[str, ...] = ()

    def matches(self, request: str) -> int:
        """Score the request against the trigger phrases.

        A phrase that appears whole scores highest. Otherwise its content words
        are compared with the request's, so "make me a deck" still finds a skill
        that says "make a deck" - people do not repeat the trigger verbatim.
        """
        words = _words(request)
        text = request.lower()
        score = 0.0
        for phrase in self.when:
            phrase = phrase.strip().lower()
            content = _words(phrase)
            if not content:
                continue
            if phrase in text:
                score += 3.0 + len(content)
                continue
            overlap = len(content & words) / float(len(content))
            if overlap >= 0.6:
                score += overlap * len(content)
        return int(round(score * 10))

    def expand(self, **values: str) -> list[str]:
        """Fill {placeholders} in the steps. Missing ones are left visible, not blank."""
        out: list[str] = []
        for step in self.steps:
            rendered = step
            for key, value in values.items():
                rendered = rendered.replace("{" + key + "}", str(value))
            out.append(rendered)
        return out

    @property
    def unresolved(self) -> list[str]:
        found: set[str] = set()
        for step in self.steps:
            found.update(re.findall(r"\{([a-z_]+)\}", step))
        return sorted(found)


def _parse_front_matter(text: str, path: Path) -> tuple[dict[str, object], str]:
    if not text.startswith("---"):
        raise SkillError(f"{path}: SKILL.md must start with --- front matter")
    parts = text.split("---", 2)
    if len(parts) < 3:
        raise SkillError(f"{path}: front matter is not closed with ---")
    raw, body = parts[1], parts[2]
    data: dict[str, object] = {}
    current_list: list[str] | None = None
    for line in raw.splitlines():
        if not line.strip():
            continue
        if line.lstrip().startswith("- "):
            if current_list is None:
                raise SkillError(f"{path}: list item without a key")
            current_list.append(line.lstrip()[2:].strip())
            continue
        if ":" not in line:
            raise SkillError(f"{path}: expected 'key: value', got {line.strip()!r}")
        key, value = line.split(":", 1)
        key, value = key.strip(), value.strip()
        if value:
            data[key] = value
            current_list = None
        else:
            current_list = []
            data[key] = current_list
    return data, body.strip()


def load_skill(path: Path) -> Skill:
    """One skill directory: SKILL.md plus any scripts beside it."""
    doc = path / "SKILL.md"
    if not doc.is_file():
        raise SkillError(f"{path}: no SKILL.md")
    data, body = _parse_front_matter(doc.read_text(encoding="utf-8"), doc)
    name = str(data.get("name") or path.name).strip()
    if not NAME_RE.match(name):
        raise SkillError(f"{doc}: name {name!r} must be lower-case letters, digits and dashes")
    when_raw = data.get("when") or ""
    when = tuple(part.strip() for part in str(when_raw).split(",") if part.strip())
    steps_raw = data.get("steps") or []
    if not isinstance(steps_raw, list) or not steps_raw:
        raise SkillError(f"{doc}: needs at least one step")
    steps = tuple(str(step).strip() for step in steps_raw if str(step).strip())
    scripts = tuple(sorted(p for p in path.iterdir() if p.is_file() and p.name != "SKILL.md"))
    needs_raw = data.get("needs") or ""
    needs = tuple(part.strip() for part in str(needs_raw).split(",") if part.strip())
    return Skill(name=name, when=when, steps=steps, body=body, path=path, scripts=scripts, needs=needs)


def load_skills(root: Path) -> list[Skill]:
    """Every skill under `root`, skipping directories that are not skills."""
    if not root.exists():
        return []
    skills: list[Skill] = []
    for child in sorted(root.iterdir()):
        if child.is_dir() and (child / "SKILL.md").is_file():
            skills.append(load_skill(child))
    return skills


def match(request: str, skills: Iterable[Skill]) -> Skill | None:
    """The best-matching skill, or None. Ties go to the longer name match, then name order."""
    scored = [(skill.matches(request), skill) for skill in skills]
    scored = [(score, skill) for score, skill in scored if score > 0]
    if not scored:
        return None
    scored.sort(key=lambda pair: (-pair[0], pair[1].name))
    return scored[0][1]


@dataclass
class SkillRun:
    skill: Skill
    steps: list[str] = field(default_factory=list)
    results: list[str] = field(default_factory=list)
