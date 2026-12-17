"""A name cannot miss by 26 px: the element table reaching the model, and the order."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from drishti.client.ax import actionable, table_payload
from drishti.engine.context import build_context, system_prompt
from drishti.engine.gate import Frame


def element(role: str, title: str, x: int, y: int, w: int = 40, h: int = 20) -> Any:
    return SimpleNamespace(role=role, title=title, x=x, y=y, w=w, h=h)


def test_the_payload_carries_the_elements_in_the_frame_the_model_sees() -> None:
    """Screen pixels in, frame pixels out: 960,540 on the screen is 640,360 in the frame."""
    frame = Frame(width=1280, height=720, t=0.0)
    display = SimpleNamespace(width_pt=1920, height_pt=1080)
    payload = table_payload(
        [element("button", "Local preview", 940, 530, 40, 20)],
        frame=frame,
        display=display,
        frame_seq=7,
        table_id="uia-7",
    )
    assert payload["frame"] == [1280, 720]
    assert payload["frame_seq"] == 7
    assert payload["table"] == "uia-7"
    got = payload["elements"][0]
    assert got["role"] == "button" and got["title"] == "Local preview"
    # The centre of that button in frame space: (940+20, 530+10) / 1.5 = (640, 360).
    from drishti.engine.framespace import to_frame

    assert to_frame(940 + 20, 530 + 10, frame, display) == (640, 360)


def test_an_element_outside_the_frame_is_not_sent() -> None:
    frame = Frame(width=1280, height=720, t=0.0)
    display = SimpleNamespace(width_pt=1920, height_pt=1080)
    payload = table_payload(
        [element("button", "Off screen", 4000, 4000)],
        frame=frame,
        display=display,
        frame_seq=1,
        table_id="t",
    )
    assert payload["elements"] == []


def test_an_element_with_no_box_is_not_sent() -> None:
    frame = Frame(width=640, height=360, t=0.0)
    payload = table_payload(
        [SimpleNamespace(role="button", title="Ghost"), element("button", "Real", 10, 10)],
        frame=frame,
        display=None,
        frame_seq=1,
        table_id="t",
    )
    assert [e["title"] for e in payload["elements"]] == ["Real"]
    assert payload["elements"][0]["n"] == 1


def test_actionable_roles_come_first_and_order_is_kept_inside_each_group() -> None:
    items = [
        element("pane", "", 0, 0),
        element("button", "One", 0, 0),
        element("text", "Some words", 0, 0),
        element("checkbox", "Two", 0, 0),
    ]
    ordered = actionable(items)
    assert [e.role for e in ordered] == ["button", "checkbox", "pane", "text"]


def test_with_a_table_the_prompt_offers_names_first() -> None:
    """What the model is told when a table exists: use the name, coordinates are the fallback."""
    prompt = system_prompt(elements=True)
    assert "Prefer these over coordinates whenever the element you need is in the list" in prompt
    assert "Use coordinates only for things the list does not have" in prompt

    frame = Frame(width=1280, height=720, t=1.0)
    message = build_context(
        task="turn on the local preview switch",
        frame=frame,
        turn=1,
        max_turns=10,
        held="",
        confirmed=[],
        feedback=[],
        elements=['#1 button "Local preview" @640,360'],
    )
    assert "Elements (accessibility" in message
    assert '#1 button "Local preview" @640,360' in message


def test_without_a_table_the_model_is_not_told_it_has_names() -> None:
    """The measured case: no table, so the prompt must not promise element commands."""
    prompt = system_prompt(elements=False)
    assert "Prefer these over coordinates" not in prompt
    assert "Element commands" not in prompt

    frame = Frame(width=1280, height=720, t=1.0)
    message = build_context(
        task="turn on the local preview switch",
        frame=frame,
        turn=1,
        max_turns=10,
        held="",
        confirmed=[],
        feedback=[],
        elements=None,
    )
    assert "Elements (accessibility" not in message
    assert "Screenshot: 1280x720 px" in message


def test_the_adapter_renders_the_name_and_the_centre() -> None:
    """The line the model reads, from the adapter itself: #N checkbox "Local preview" @1131,102."""
    from drishti.engine.adapter import OurBrain
    from drishti.engine.gate import Frame

    brain = OurBrain(provider=None, decider=None, ring=None, executor=None, gate=None, clock=None)
    brain.elements = {
        3: {"role": "checkbox", "title": "Local preview", "x": 1100, "y": 88, "w": 62, "h": 28, "enabled": True}
    }
    lines = brain._element_lines(Frame(width=1280, height=720, t=0.0), "pixels")
    assert lines == ['#3 checkbox "Local preview" @1131,102'], lines


def test_the_adapter_and_the_table_agree() -> None:
    """One renderer: the adapter's dict path and the store's lines() say the same thing."""
    from drishti.elements import ElementTable
    from drishti.engine.adapter import OurBrain
    from drishti.engine.gate import Frame

    table = ElementTable(
        elements={3: {"role": "checkbox", "title": "Local preview", "x": 1100, "y": 88, "w": 62, "h": 28}},
        width=1280,
        height=720,
        table="t",
        frame_seq=1,
    )
    brain = OurBrain(provider=None, decider=None, ring=None, executor=None, gate=None, clock=None)
    brain.elements = table
    frame = Frame(width=1280, height=720, t=0.0)
    assert brain._element_lines(frame, "pixels") == table.lines(space="pixels")
