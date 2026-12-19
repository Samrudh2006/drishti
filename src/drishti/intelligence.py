"""What this machine knows about the job in front of it: a skill that covers it, and
what has gone wrong here before.

Two things make an agent better at the second attempt than the first, and neither is
the model: a skill (a fixed sequence for a job that has one) and a lesson (a failure
this machine has already had, with what to do instead). Both are files on this
machine, both are read per task, and this module is the one place that turns them into
the few lines the planner is given.

Why it is not in the prompt module: `brain/prompt.py` and `engine/context.py` are pure
text builders and are held to each other by characterization tests. They take the
lines; this decides which lines, from what is on disk.

What a skill line is: the matched skill's steps, in order, as the plan to follow. It is
not a replay - replay is `drishti do` and `skillrun` - so a skill with a recording still
gets its steps named here rather than its clicks replayed under a different request.

What a lesson line is: `lessons.Lessons`, rendered. Only the app in front is read, so a
lesson learned in Notepad never reaches a task in Excel.

Neither can change a rule. The prompt says so, and the gate, the confirmations and the
modes never read this module at all.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Iterable

from .lessons import Lessons
from .skills import Skill, content_words, load_skills, match
from .workmemory import Memory

# A skill has to actually match before its steps become the plan. `skills.match` scores
# partial word overlap, which is right for `drishti do` (a person asking for a skill and
# getting the nearest one is a better answer than "nothing found") and wrong here: a
# two-thirds overlap put the form-reading skill on "what is the weather", and a plan
# that reads a receipt in a weather window is worse than no plan at all. So a skill's
# steps are named to the planner only when a trigger phrase is in the request whole, or
# when every content word of a phrase is. The engine still matches loosely everywhere
# else.

# How much of a skill the prompt carries. A skill longer than this still matches; the
# planner is told the first steps and that there are more.
MAX_STEPS = 6
MAX_LESSONS = 4


def roots(data_dir: str | Path = "") -> list[Path]:
    """Where skills are read from, most specific first.

    1. `DRISHTI_SKILLS`, for a person who keeps their skills somewhere of their own;
    2. `<data_dir>/skills`, where `drishti skills --import-from` puts an imported one -
       it survives an update, which a folder inside the install does not;
    3. the skills that ship with the build (beside the package, which is the repo root
       in a source checkout and the bundle root in a frozen build);
    4. `./skills`, the folder every command in this repo already defaults to.
    """
    found: list[Path] = []
    env = os.environ.get("DRISHTI_SKILLS", "").strip()
    if env:
        found.append(Path(env).expanduser())
    if str(data_dir or "").strip():
        found.append(Path(str(data_dir)).expanduser() / "skills")
    here = Path(__file__).resolve()
    for base in (here.parent.parent, here.parents[2] if len(here.parents) > 2 else None):
        if base is not None:
            found.append(base / "skills")
    bundle = getattr(sys, "_MEIPASS", "")
    if bundle:
        found.append(Path(bundle) / "skills")
    # An installed build gets the library through the wheel's data-files, which land
    # under the environment's prefix rather than beside the package. Without this line
    # `drishti skills` listed nothing in a build that shipped all twenty-five.
    found.append(Path(sys.prefix) / "skills")
    found.append(Path.cwd() / "skills")
    out: list[Path] = []
    seen: set[str] = set()
    for path in found:
        try:
            key = str(path.resolve())
        except OSError:
            continue
        if key in seen or not path.is_dir():
            continue
        seen.add(key)
        out.append(path)
    return out


def user_root(data_dir: str | Path = "") -> Path:
    """Where a skill the person imports is kept: `<data_dir>/skills`.

    Not inside the install: an update replaces the install folder, and a skill someone
    wrote or imported should survive that. The shipped skills are read from beside the
    package, and a skill in this folder replaces one of them by name.
    """
    base = str(data_dir or "").strip() or str(Path.home() / ".drishti")
    return Path(base).expanduser() / "skills"


def catalogue(data_dir: str | Path = "", *, roots_: Iterable[Path] | None = None) -> list[Skill]:
    """Every skill this machine can see, one per name.

    The first root wins for a name, so a skill the person imported or edited replaces
    the one that shipped with the build instead of sitting beside it and matching by
    whichever happened to load first.
    """
    by_name: dict[str, Skill] = {}
    for root in roots_ if roots_ is not None else roots(data_dir):
        for skill in load_skills(Path(root)):
            by_name.setdefault(skill.name, skill)
    return [by_name[name] for name in sorted(by_name)]


def _content(text: str) -> set[str]:
    # `skills.content_words` rather than a pattern here: a Telugu trigger phrase has to
    # compare as words, and a word pattern drops the marks that make up a Telugu letter.
    return set(content_words(text))


def covers(skill: Skill, task: str) -> bool:
    """Whether one of the skill's own trigger phrases is in the task, or all of its
    content words are. This is the gate on naming a skill's steps as the plan."""
    said = task.lower()
    words = _content(task)
    for phrase in skill.when:
        phrase = phrase.strip().lower()
        content = _content(phrase)
        if not content:
            continue
        if phrase in said or content <= words:
            return True
    return False


def skill_lines(task: str, skills: list[Skill] | None) -> list[str]:
    """The plan a skill already holds for this task, or nothing."""
    if not task or not skills:
        return []
    found = match(task, skills)
    if found is None or not covers(found, task):
        return []
    steps = found.expand()
    shown = steps[:MAX_STEPS]
    numbered = "; ".join(f"{index}) {step}" for index, step in enumerate(shown, 1))
    more = f" (and {len(steps) - len(shown)} more step(s) after these)" if len(steps) > len(shown) else ""
    return [
        f"A skill on this machine covers this task: {found.name}. Follow its steps in order: {numbered}{more}. "
        "If a step cannot be done, say which one and stop; do not improvise around it."
    ]


def lesson_lines(app: str | None, lessons: Lessons | None, limit: int = MAX_LESSONS) -> list[str]:
    """What this machine has already got wrong in `app`."""
    if lessons is None or not app:
        return []
    try:
        return lessons.lines(app, limit)
    except Exception:  # a broken file is no lessons, never a failed task
        return []


def work_lines(app: str | None, work: Memory | None) -> list[str]:
    """What the person corrected in this app last time, if anything.

    One line, and only when there is a correction to carry: a record of work that went
    quietly is not a reason to tell the planner anything. The line is the person's own
    words when they gave them, and the stop itself when they did not.
    """
    if work is None or not app:
        return []
    try:
        line = work.correction_line(app)
    except Exception:  # a broken file is no memory, never a failed task
        return []
    return [line] if line.strip() else []


def brief(
    *,
    task: str = "",
    app: str | None = None,
    lessons: Lessons | None = None,
    skills: list[Skill] | None = None,
    work: Memory | None = None,
    skill_limit: int = 1,
    lesson_limit: int = MAX_LESSONS,
) -> list[str]:
    """The lines the planner gets about this task, in order: the skill, the lessons,
    then what the person corrected last time."""
    lines: list[str] = []
    lines.extend(skill_lines(task, skills)[: max(0, skill_limit)])
    lines.extend(lesson_lines(app, lessons, lesson_limit))
    lines.extend(work_lines(app, work))
    return [line for line in lines if line.strip()]


def open_memory(data_dir: str | Path = "") -> Memory | None:
    """The work memory for a data folder, or None when there is no folder to keep it in."""
    if not str(data_dir or "").strip():
        return None
    return Memory.in_data_dir(str(data_dir))


def open_lessons(data_dir: str | Path = "") -> Lessons | None:
    """The lessons store for a data folder, or None when there is no folder to keep it in."""
    if not str(data_dir or "").strip():
        return None
    return Lessons.in_data_dir(str(data_dir))


def open_skills(data_dir: str | Path = "") -> list[Skill]:
    """Every skill this machine can see; [] when there are none or a folder is unreadable."""
    try:
        return catalogue(data_dir)
    except Exception:
        return []


def describe(data_dir: str | Path = "") -> dict[str, Any]:
    """What is on disk, for `drishti skills` and `drishti lessons` to print honestly."""
    store = open_lessons(data_dir)
    work = open_memory(data_dir)
    return {
        "roots": [str(path) for path in roots(data_dir)],
        "skills": [skill.name for skill in open_skills(data_dir)],
        "lessons": store.summary() if store is not None else [],
        "work": work.summary() if work is not None else {},
    }
