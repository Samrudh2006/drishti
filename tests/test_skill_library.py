"""The skills that ship: each one is a real job, its phrases select it and nothing else,
and its steps are lines the engine can actually read.

Four rules, from the four bars a skill has to clear: a real task, expressible in the verbs
that exist, a refusal where the screen is not what it expects, and a stop before anything
that commits the person.
"""

from __future__ import annotations

import importlib
from pathlib import Path

from drishti.engine.commands import VERBS, Rejected, parse_line
from drishti.intelligence import covers
from drishti.skills import CAPABILITIES, load_skills, match

ROOT = Path(__file__).resolve().parents[1] / "skills"
SKILLS = load_skills(ROOT)


def test_the_library_loads_and_every_name_matches_its_folder() -> None:
    assert len(SKILLS) >= 25, f"only {len(SKILLS)} skills"
    for skill in SKILLS:
        assert skill.path.name == skill.name
        assert len(skill.steps) >= 4, f"{skill.name}: fewer than four steps is a verb demo, not a job"
        assert skill.when, f"{skill.name}: no trigger phrases, so it can never be matched"
        for need in skill.needs:
            assert need in CAPABILITIES, f"{skill.name}: needs {need!r}, which this build does not declare"


def test_every_skill_says_what_it_does_not_handle() -> None:
    for skill in SKILLS:
        assert "## Does not handle" in skill.body, f"{skill.name}: no refusal section"


def test_a_step_that_starts_with_a_verb_parses() -> None:
    """The planner turns a step into a line, so a step written as a command has to be one.

    A capitalised sentence is prose by the grammar's own rule, and a step that starts with
    a word that is not a verb is guidance. Everything else is a line, and a line the
    grammar refuses is a step that quietly does nothing.
    """
    for skill in SKILLS:
        for step in skill.steps:
            word = step.split(" ", 1)[0].lower()
            if word not in VERBS or step[:1].isupper():
                continue
            parsed = parse_line(step)
            assert not isinstance(parsed, Rejected), f"{skill.name}: {step!r} -> {parsed.reason}"


def test_every_trigger_phrase_selects_its_own_skill() -> None:
    for skill in SKILLS:
        for phrase in skill.when:
            assert covers(skill, phrase), f"{skill.name}: {phrase!r} does not cover itself"
            found = match(phrase, SKILLS)
            assert found is not None and found.name == skill.name, (
                f"{phrase!r} selects {getattr(found, 'name', None)} instead of {skill.name}"
            )


def test_no_trigger_phrase_selects_two_skills() -> None:
    for skill in SKILLS:
        for phrase in skill.when:
            for other in SKILLS:
                if other.name == skill.name:
                    continue
                assert not covers(other, phrase), f"{phrase!r} also covers {other.name}"

# What actually supplies each capability a skill may declare. A `needs:` line is a claim
# about the product, so it is checked against the product: the module and the function that
# would do the work, imported, rather than a name on a list.
SUPPLIED = {
    "screen": ("drishti.capture.backends", "make_backend"),
    "camera": ("drishti.vision", "use_camera"),
    "browser": ("drishti.browser", "available"),
    "ffmpeg": ("drishti.video", "have_ffmpeg"),
    "media": ("drishti.media", "parse"),
}


def test_every_declared_need_is_something_this_build_supplies() -> None:
    """A skill that declares a capability nothing feeds is worse than no skill.

    That is what `inbox-on-autopilot` was: `needs: gmail`, a call into a triage with no
    messages behind it, and a product that looked like it could read mail.

    The check is an import, not a list of allowed names, on purpose: a list of names rots
    into a rubber stamp, because the list and the product drift and nobody notices which
    one moved. A table of imports fails the moment the capability is deleted, which is
    exactly when a person wants it to fail.
    """
    for skill in SKILLS:
        for need in skill.needs:
            if need == "none":
                continue
            if need == "files":
                assert {"read", "write", "run"} <= VERBS, "the file verbs are gone"
                continue
            assert need in SUPPLIED, (
                f"{skill.name} declares needs: {need}, and nothing in this build supplies it"
            )
            module, attribute = SUPPLIED[need]
            assert hasattr(importlib.import_module(module), attribute), f"{need}: {module}.{attribute} is gone"


def test_no_skill_declares_a_mailbox_this_build_does_not_have() -> None:
    """`gmail` is a capability name with nothing behind it: capabilities.PROVIDERS is empty
    and `open "mail"` opens Gmail in the browser. `inbox-on-autopilot` declared it and was
    retired for it; this keeps its twin out of the library."""
    assert "gmail" not in SUPPLIED
    for skill in SKILLS:
        assert "gmail" not in skill.needs, f"{skill.name} declares a mailbox this build does not have"


def test_the_retired_skill_is_gone() -> None:
    """inbox-on-autopilot declared a mailbox this build does not have and called a triage
    with no messages behind it. A skill that cannot work is worse than no skill."""
    assert "inbox-on-autopilot" not in {skill.name for skill in SKILLS}
    assert "mail-brief" in {skill.name for skill in SKILLS}


def test_the_skills_page_names_the_jobs_a_skill_cannot_do_yet() -> None:
    """The four gaps are the honest half of the page, so a test keeps them on it."""
    page = (ROOT.parent / "docs" / "SKILLS-AND-LEARNING.md").read_text(encoding="utf-8")
    for claim in ("twenty-five", "capture-to-file", "append mode", "ten seconds", "receipts"):
        assert claim in page, f"the skills page no longer names the gap: {claim}"
