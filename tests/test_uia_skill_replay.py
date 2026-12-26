"""Compiled UIA skills replay deterministically with zero model calls in under 1 second."""

from __future__ import annotations

from drishti.engine.uia_skill import SkillStep, compile_skill, replay_skill
from drishti.structure.elements import Element, Rect


def _moves(seq: dict[str, int]):  # type: ignore[no-untyped-def]
    """A screen that answers with a frame captured after the action."""

    def wait(after: int) -> bool:
        seq["now"] = after + 1
        return True

    return wait


def _frozen(_after: int) -> bool:
    return False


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

    seq = {"now": 1}

    res = replay_skill(
        skill,
        elements_provider=_notepad,
        executor=executor,
        frame_seq=lambda: seq["now"],
        wait_for_newer=_moves(seq),
    )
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


def test_the_replay_waits_for_a_frame_captured_after_each_step() -> None:
    """Two actions, one wait: the second was recorded against the screen the first made."""
    skill = compile_skill(
        "notepad-hello",
        [SkillStep(kind="click_name", target="Text editor"), SkillStep(kind="type_text", value="hello")],
    )
    seq = {"now": 1}
    asked: list[int] = []

    def wait(after: int) -> bool:
        asked.append(after)
        seq["now"] = after + 1
        return True

    res = replay_skill(
        skill,
        elements_provider=_notepad,
        executor=lambda k, p: None,
        frame_seq=lambda: seq["now"],
        wait_for_newer=wait,
    )
    assert res.ok is True, res.reason
    assert asked == [1], asked


def test_a_screen_that_never_moves_stops_the_replay_and_names_the_step() -> None:
    skill = compile_skill(
        "notepad-hello",
        [SkillStep(kind="click_name", target="Text editor"), SkillStep(kind="type_text", value="hello")],
    )
    executed: list[tuple[str, object]] = []
    res = replay_skill(
        skill,
        elements_provider=_notepad,
        executor=lambda k, p: executed.append((k, p)),
        frame_seq=lambda: 1,
        wait_for_newer=_frozen,
    )
    assert res.ok is False
    assert executed == [("click", (509, 470))], "the second step ran on the same picture"
    assert "step 2" in res.reason and "type 'hello'" in res.reason, res.reason
    assert "did not move after step 1" in res.reason, res.reason


def test_a_caller_with_no_wait_stops_rather_than_replaying_blind() -> None:
    """The honest default: a replay that cannot see the screen does not act twice on it."""
    skill = compile_skill(
        "notepad-hello",
        [SkillStep(kind="click_name", target="Text editor"), SkillStep(kind="type_text", value="hello")],
    )
    executed: list[tuple[str, object]] = []
    res = replay_skill(skill, elements_provider=_notepad, executor=lambda k, p: executed.append((k, p)))
    assert res.ok is False
    assert executed == [("click", (509, 470))], executed
    assert "step 2" in res.reason and "same picture" in res.reason, res.reason


def test_one_step_needs_no_wait_at_all() -> None:
    skill = compile_skill("click-save", [SkillStep(kind="click_name", target="Headings")])
    res = replay_skill(skill, elements_provider=_notepad, executor=lambda k, p: None)
    assert res.ok is True, res.reason
