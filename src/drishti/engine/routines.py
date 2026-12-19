"""Portable steps from an acknowledged task. Never serialize a raw command or AX value."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from drishti.engine.commands import MUTATING, Command, command_element, element_dialog, element_name, parse_line, quote
from drishti.decide.local import readings
from drishti.elements import ACTIONABLE, ElementTable
from drishti.redact import redact
from drishti.engine.safety import SENSITIVE_FIELD, SafetyGate, fast_name_ok
from drishti.structure import ladder

MAX_STEPS = 40


def _public_line(value: Any, limit: int) -> bool:
    return (
        isinstance(value, str)
        and 0 < len(value) <= limit
        and bool(value.strip())
        and value.isprintable()
        and redact(value) == value
    )


def _search_field(el: dict[str, Any]) -> bool:
    # Unknown focus, a dialog, or a credential-like alias rules out recording
    # the whole task, including its request. Check again against the live field.
    return SafetyGate.fast_field(el) and (el["role"] == "AXSearchField" or "search" in element_name(el).casefold())


def _word(request: str, index: int | None) -> str:
    words = request.split()
    if type(index) is not int or not 1 <= index <= len(words):
        raise ValueError("invalid routine word")
    word = words[index - 1]
    if len(word) > 40 or not word.isalpha() or not fast_name_ok(word):
        raise ValueError("not a plain search term")
    return word


def _valid_goal(request: str, target: str) -> bool:
    return (
        _public_line(request, 512)
        and _public_line(target, 256)
        and not any(SENSITIVE_FIELD.search(r) for r in readings(request))
    )


@dataclass(frozen=True)
class Step:
    action: str
    role: str = ""
    label: str = ""
    word: int | None = None

    def payload(self) -> dict[str, Any]:
        if self.action == "plan" and not self.role:
            return {"action": "plan"}
        result: dict[str, Any] = dict(action=self.action, role=self.role, label=self.label)
        if self.word is not None:
            result["word"] = self.word
        return result

    @classmethod
    def read(cls, data: dict[str, Any], request: str) -> Step:
        if data == {"action": "plan"}:
            return cls("plan")
        if not isinstance(data, dict):
            raise ValueError("invalid routine step")
        action, role, label = data.get("action"), data.get("role"), data.get("label")
        if action not in ("press", "focus", "type", "plan") or not isinstance(role, str) or role not in ACTIONABLE:
            raise ValueError("invalid routine action or role")
        if not _public_line(label, 200):
            raise ValueError("invalid routine label")
        word: int | None = data.get("word")
        step = cls(action, str(role), str(label), word)
        if action == "type":
            if not _search_field({"role": role, "title": label}):
                raise ValueError("not a search field")
            _word(request, step.word)
        elif "word" in data:
            raise ValueError("unexpected routine word")
        if data != step.payload():
            raise ValueError("unexpected routine field")
        return step

    def recover(self, table: ElementTable, request: str = "") -> ladder.Answer:
        """The control this step names, resolved by the ladder rather than by exact name.

        The recorded role is kept: a recovery may find a control that was renamed, never
        a different kind of control. A question (``ask``) is returned to the caller, so a
        routine that cannot be certain says so instead of acting on a guess.
        """
        if self.action == "plan" or table.truncated:
            return ladder.Answer(ladder.NONE, question="this step names no control")
        answer = ladder.resolve(ladder.rows_of(table), self.label, roles=frozenset({ladder.role_name(self.role)}))
        if answer.state != ladder.FOUND or answer.row is None:
            return answer
        el = ladder.element_for(answer.row, table)
        if el.get("enabled") is False or element_dialog(el):
            # A routine never presses into a dialog or a greyed-out control: the step was
            # recorded outside one, and the frame it would land in is not the frame the
            # person approved.
            return ladder.Answer(
                ladder.ASK,
                answer.rung,
                candidates=(answer.row,),
                question=f"{answer.row.describe()} cannot be pressed in this frame",
            )
        if self.action == "type" and not _search_field(el):
            return ladder.Answer(ladder.NONE, answer.rung, question="the recovered control is not a search field")
        return answer

    def resolve(self, table: ElementTable, request: str) -> Command | None:
        """Rebuild an element command for exactly one enabled target in this frame."""
        answer = self.recover(table, request)
        if answer.state != ladder.FOUND or answer.row is None:
            return None
        n = answer.row.number
        line = f"{self.action} #{n}"
        if self.action == "type":
            line += " " + quote(_word(request, self.word))
        cmd = parse_line(line, width=table.width, height=table.height, elements=table)
        return cmd if isinstance(cmd, Command) else None


@dataclass(frozen=True)
class Routine:
    request: str
    target: str
    steps: tuple[Step, ...]

    def payload(self) -> dict[str, Any]:
        return dict(request=self.request, target=self.target, steps=[step.payload() for step in self.steps])

    @classmethod
    def read(cls, data: dict[str, Any]) -> Routine:
        if not isinstance(data, dict) or set(data) != {"request", "target", "steps"}:
            raise ValueError("invalid routine")
        request, target, steps = data["request"], data["target"], data["steps"]
        if not _valid_goal(request, target) or not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS:
            raise ValueError("invalid routine")
        return cls(request, target, tuple(Step.read(step, request) for step in steps))


@dataclass
class Recording:
    request: str
    target: str
    steps: list[Step] = field(default_factory=list)
    eligible: bool = True

    def acknowledge(self, cmd: Command, hit: dict[str, Any] | None = None) -> None:
        if not self.eligible or cmd.verb not in MUTATING:
            return
        if len(self.steps) >= MAX_STEPS or cmd.verb == "type" or "dictation_id" in cmd.args:
            self.eligible = False  # do not save a partial task or typing into unknown focus
            return
        el = command_element(cmd)
        action = cmd.verb.removeprefix("el_") if el else "plan"
        if hit is not None:
            el = hit
        if cmd.verb == "click" and cmd.args["button"] == "left" and cmd.args["count"] == 1:
            el, action = hit, "press"
        word = None
        if cmd.verb == "el_type":
            # Refer to a word the user supplied. Never copy the model's typed text.
            try:
                if not el or not _search_field(el):
                    self.eligible = False
                    return
                word = self.request.split().index(cmd.args["text"]) + 1
                _word(self.request, word)
            except ValueError:
                self.eligible = False
                return
        if not el or el["role"] not in ACTIONABLE or not element_name(el) or element_dialog(el):
            self.steps.append(Step("plan"))  # never reuse bare coordinates or key sequences
        else:
            self.steps.append(Step(action, el["role"], element_name(el), word))

    def candidate(self, status: str) -> Routine | None:
        if status != "done" or not self.eligible or not self.steps or not _valid_goal(self.request, self.target):
            return None
        if not all(_public_line(s.label, 200) for s in self.steps if s.role):
            return None
        return Routine(self.request, self.target, tuple(self.steps))
