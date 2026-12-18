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
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,48}$")
# Words that say how a request is phrased rather than what it is about: "make me a
# deck" is "make a deck" with two of them in it. The Tenglish ones are the possessives
# and particles that every second sentence carries - "naa mail chudu" is "mail chudu".
# The imperative itself stays a content word on purpose: "paata vey" is play the song
# and "paata aapesi" is stop it, and dropping the verb would make the two one request.
STOPWORDS = frozenset(
    "a an the me my i to of for on in and please can you could would with about".split()
) | frozenset("na naa aa ee oka lo ki ku ni nu tho ra mawa anta ani".split())


def _tokens(text: str) -> list[str]:
    """The words of a request, lower case, in any script, in order.

    Written out rather than left to a pattern because a Telugu letter is a letter plus
    its marks, and a word pattern does not match a combining mark: it split "రిపోర్ట్"
    into pieces, so a Telugu trigger phrase could never be compared as words at all.
    """
    normalised = unicodedata.normalize("NFC", text or "").lower()
    words: list[str] = []
    current: list[str] = []
    for character in normalised:
        if character.isalnum() or unicodedata.category(character).startswith("M"):
            current.append(character)
        elif current:
            words.append("".join(current))
            current = []
    if current:
        words.append("".join(current))
    return words


def content_words(text: str) -> list[str]:
    """The words that carry the subject: `_tokens` without the stopwords."""
    return [word for word in _tokens(text) if word not in STOPWORDS]


def _words(text: str) -> set[str]:
    return set(content_words(text))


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


# The capabilities a skill may declare it needs. A skill that names something else
# still loads: the list is a check, not a gate, because an outside skill may need a
# tool this build does not have yet and saying so is better than refusing the folder.
CAPABILITIES = frozenset(
    {"screen", "camera", "gmail", "ffmpeg", "browser", "media", "files", "none"}
)

# Step forms a tool path may take. Anything else is free text for the brain.
_STEP_FORMS = ("tool:", "python:", "shell:", "http:")


def warnings_for(skill: Skill) -> list[str]:
    """Everything odd about a skill, without refusing it."""
    notes: list[str] = []
    for need in skill.needs:
        if need not in CAPABILITIES:
            notes.append(f"{skill.name}: needs {need!r}, which this build does not declare")
    if not skill.when:
        notes.append(f"{skill.name}: no 'when' phrases, so it can never be matched")
    if any(not step.strip() for step in skill.steps):
        notes.append(f"{skill.name}: an empty step")
    return notes


def tool_paths(skill: Skill) -> list[str]:
    """The declared tool paths in a skill's steps, in order."""
    found: list[str] = []
    for step in skill.steps:
        for form in _STEP_FORMS:
            if step.lower().startswith(form):
                found.append(step[len(form) :].strip())
    return found


def import_skill(source: Path, root: Path, *, overwrite: bool = False) -> Skill:
    """Bring an outside skill folder in: validate it, then copy it under the root.

    Nothing about the folder is assumed to be ours. It needs a SKILL.md with a name
    and at least one step; everything else is optional. A skill that cannot be
    loaded is not copied at all, so a broken import cannot leave half a skill in the
    tree.
    """
    source = Path(source)
    if not source.is_dir():
        raise SkillError(f"{source}: not a folder")
    candidate = load_skill(source) if (source / "SKILL.md").is_file() else None
    if candidate is None:
        raise SkillError(f"{source}: no SKILL.md")
    target = Path(root) / candidate.name
    if target.exists() and not overwrite:
        raise SkillError(f"{target} already exists; pass overwrite to replace it")
    target.mkdir(parents=True, exist_ok=True)
    for item in source.iterdir():
        if item.is_file():
            (target / item.name).write_bytes(item.read_bytes())
        elif item.is_dir():
            for nested in item.rglob("*"):
                if nested.is_file():
                    destination = target / nested.relative_to(source)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    destination.write_bytes(nested.read_bytes())
    return load_skill(target)


@dataclass
class SkillRun:
    skill: Skill
    steps: list[str] = field(default_factory=list)
    results: list[str] = field(default_factory=list)
