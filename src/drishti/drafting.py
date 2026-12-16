"""Drafting a skill from an app's own structure.

"Reverse engineer any app" is too big a claim. What is honest and useful: read the
structure the app already publishes - the accessibility tree, or the DOM - list the
controls with their roles and names, pick the likely entry points for a job, and
write a **draft** skill whose steps name elements rather than points, with the values
left as gaps. Then it runs in review until it is accepted once.

That is a reviewable draft built from what the app actually exposes. Nothing here
claims to understand arbitrary software, and when the structure is thin the draft
says so instead of inventing steps.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

from .skills import NAME_RE, Skill, SkillError, load_skill
from .structure.elements import Element

# Roles that mean "you type here".
EDITABLE = ("edit", "textbox", "searchbox", "combobox", "textfield")
# Roles that mean "this does something when pressed".
PRESSABLE = ("button", "link", "menuitem", "tab", "checkbox", "radio", "switch")
# Roles that only carry text.
TEXTUAL = ("text", "statictext", "heading", "paragraph", "label")

# Words that make a control look like the way into a job.
_SEARCH = ("search", "find", "query", "filter", "look up", "searchbox")
_SUBMIT = ("search", "go", "submit", "send", "continue", "next", "apply", "run", "open")


@dataclass(frozen=True)
class Control:
    """One control, as the structure reported it."""

    role: str
    name: str
    value: str = ""
    enabled: bool = True

    def label(self) -> str:
        return f"{self.role} {self.name!r}" if self.name else f"{self.role} (no name)"

    def step(self, action: str, value_gap: str = "") -> str:
        """A step that names this control, never its coordinates."""
        if value_gap:
            return f"{action} the {self.role} named {self.name!r} with {value_gap}"
        return f"{action} the {self.role} named {self.name!r}"


@dataclass
class Inspection:
    """What the structure gave us: the controls, and the likely way in."""

    app: str = ""
    source: str = ""
    controls: list[Control] = field(default_factory=list)
    entry_points: list[Control] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def by_role(self, *roles: str) -> list[Control]:
        wanted = {role.lower() for role in roles}
        return [control for control in self.controls if control.role.lower() in wanted]

    def render(self) -> str:
        lines = [f"{self.app or self.source or 'this screen'}: {len(self.controls)} controls"]
        for control in self.controls[:40]:
            mark = " *" if control in self.entry_points else "  "
            lines.append(f"{mark} {control.label()}")
        for note in self.notes:
            lines.append(f"note: {note}")
        return "\n".join(lines)


def inspect(elements: Sequence[Element], *, app: str = "", source: str = "") -> Inspection:
    """Read the structure: the controls, and the entry points for a job."""
    controls: list[Control] = []
    seen: set[tuple[str, str]] = set()
    for element in elements:
        role = (element.role or "").strip().lower()
        name = " ".join((element.name or "").split())
        if not role:
            continue
        if (role, name) in seen:
            continue
        seen.add((role, name))
        controls.append(
            Control(role=role, name=name, value=element.value or "", enabled=element.enabled)
        )

    notes: list[str] = []
    if not controls:
        notes.append("the structure gave no controls, so no skill can be drafted from it")

    editable = [control for control in controls if control.role in EDITABLE]
    pressable = [control for control in controls if control.role in PRESSABLE]

    entry: list[Control] = []
    search_field = next(
        (control for control in editable if any(word in control.name.lower() for word in _SEARCH)),
        None,
    )
    if search_field is not None:
        entry.append(search_field)
        submit = next(
            (
                control
                for control in pressable
                if any(word == control.name.lower().strip() for word in _SUBMIT)
            ),
            None,
        )
        if submit is not None:
            entry.append(submit)
        else:
            notes.append("there is a search field but no obvious button to submit it")
    elif editable:
        entry.append(editable[0])
        if len(editable) > 1:
            notes.append(f"{len(editable)} fields to fill; the draft names them in order")
    elif pressable:
        entry.append(pressable[0])
        notes.append("no field to type in, so the draft starts by pressing the first control")
    else:
        notes.append("nothing editable or pressable was found, only text")

    return Inspection(app=app, source=source, controls=controls, entry_points=entry, notes=notes)


def steps_for(inspection: Inspection) -> list[str]:
    """The draft's steps: what to do, in order, naming elements and leaving gaps."""
    steps: list[str] = []
    for control in inspection.entry_points:
        if control.role in EDITABLE:
            steps.append(control.step("type into", "{" + _gap_name(control) + "}"))
            if control.value:
                steps[-1] += f" (it currently shows {control.value!r})"
        else:
            steps.append(control.step("press"))
    steps.append("read the result that appears and say it in one line")
    if not inspection.entry_points:
        steps = ["look at the screen and say what is on it"]
    return steps


def _gap_name(control: Control) -> str:
    """A gap name the model can fill: `search_field`, `email_field`."""
    base = re.sub(r"[^a-z0-9]+", "_", control.name.lower()).strip("_")
    return f"{base or control.role}_value"


def draft_skill(
    inspection: Inspection,
    folder: Path,
    *,
    name: str,
    when: Sequence[str],
    notes: str = "",
) -> Skill:
    """Write a draft skill folder: SKILL.md with draft: true, and replay.json.

    The replay names elements, not points, so it survives a window moving; the values
    stay as `{gaps}` for the model to fill, so a draft cannot silently invent one.
    """
    if not NAME_RE.match(name):
        raise SkillError(f"name {name!r} must be lower-case letters, digits and dashes")
    if not when:
        raise SkillError("a skill needs at least one 'when' phrase or it can never be matched")
    steps = steps_for(inspection)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)

    when_line = ", ".join(phrase.strip() for phrase in when if phrase.strip())
    body = [
        "---",
        f"name: {name}",
        f"when: {when_line}",
        f"needs: {_needs(inspection)}",
        "draft: true",
        "steps:",
        *[f"  - {step}" for step in steps],
        "---",
        f"# {name.replace('-', ' ').capitalize()} (draft)",
        "",
        f"Drafted by reading the structure of {inspection.app or inspection.source or 'a screen'} "
        f"on {len(inspection.controls)} controls. It runs in review until it is accepted once.",
        "",
        "## What the structure showed",
        "",
        inspection.render(),
        "",
        "## Still to decide",
        "",
        *[f"- {note}" for note in inspection.notes],
        "- whether the steps above are the job you actually want, and what each gap should be",
        "",
    ]
    if notes:
        body += [notes, ""]
    (folder / "SKILL.md").write_text("\n".join(body), encoding="utf-8")

    replay = {
        "source": inspection.source,
        "app": inspection.app,
        "draft": True,
        "steps": [
            {
                "do": step.split(" the ")[0],
                "target": _target_of(step),
                "gap": _gap_of(step),
            }
            for step in steps
        ],
    }
    (folder / "replay.json").write_text(json.dumps(replay, indent=1) + "\n", encoding="utf-8")
    (folder / "DRAFT").write_text("drafted from structure, not yet accepted\n", encoding="utf-8")
    return load_skill(folder)


def _target_of(step: str) -> str:
    match = re.search(r"named '([^']*)'", step)
    return match.group(1) if match else ""


def _gap_of(step: str) -> str:
    match = re.search(r"\{([a-z0-9_]+)\}", step)
    return match.group(1) if match else ""


def _needs(inspection: Inspection) -> str:
    return "browser" if inspection.source.startswith(("http", "data:", "file:")) else "screen"
