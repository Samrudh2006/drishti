"""Compiled UIA skills replay deterministically with zero model calls in under 1 second."""

from __future__ import annotations

from drishti.engine.uia_skill import SkillStep, compile_skill, replay_skill
from drishti.structure.elements import Element, Rect


def _notepad() -> list[Element]:
    return [
        Element(eid="", role="document", name="Text editor", rect=Rect(166, 227, 686, 486)),
        Element(eid="", role="button", name="Headings", rect=Rect(373, 194, 57, 32)),
    ]


def test_compile_and_replay_zero_model_calls_under_one_second() -> None:
    skill = compile_skill(
        "notepad-hello",
        [
            SkillStep(kind="click_name", target="Text editor"),
            SkillStep(kind="type_text", value="hello"),
        ],
    )
    executed: list[tuple[str, object]] = []

    def executor(kind: str, payload: object) -> None:
        executed.append((kind, payload))

    res = replay_skill(skill, elements_provider=_notepad, executor=executor)
    assert res.ok is True
    assert res.model_calls == 0
    assert res.elapsed_ms < 1000
    assert executed == [("click", (509, 470)), ("type", "hello")]


def test_replay_refuses_when_target_control_missing() -> None:
    skill = compile_skill("click-save", [SkillStep(kind="click_name", target="Save")])
    executed: list[tuple[str, object]] = []
    res = replay_skill(skill, elements_provider=_notepad, executor=lambda k, p: executed.append((k, p)))
    assert res.ok is False
    assert res.model_calls == 0
    assert executed == []
    assert "save" in res.reason.lower()
