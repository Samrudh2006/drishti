"""A stale target is read again before the click, and refused when it moved.

The cache in `structure/uia_watch` may hand a list up to three seconds old to a model,
because a repeat action against the same window should not pay for a second walk. It
may not hand one to a click. So an element line whose list is past the bound makes the
session read the window again first, and the line is compared against that read: if the
control moved, was renamed, or is gone, the line is refused and nothing is posted.

The test that matters here is `test_a_table_past_the_bound_is_read_again_and_a_moved_
control_is_refused`. Without the bound the newest list is the one the line was written
from, `controlguard.recheck` answers `same-read` (a list cannot disagree with itself),
and the line goes out to press a control that is no longer there. That is the click this
file exists to stop.

These run the real sink against a fake screen: the decision under test is the sink's,
and the screen is the only thing faked.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from drishti.clock import SessionClock
from drishti.elements import STALE_AFTER_S, ElementStore, parse_table
from drishti.engine.commands import Command
from drishti.engine.sink import ClientSink
from drishti.engine.types import Frame
from drishti.server.session import Session as RealSession


def element(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {"role": "AXButton", "title": "Send", "x": 40, "y": 60, "w": 80, "h": 30}
    base.update(over)
    return base


def table(*elements: dict[str, Any], name: str = "t_new", seq: int = 9) -> Any:
    rows = []
    for i, el in enumerate(elements, 1):
        row: dict[str, Any] = {"n": el.get("n", i), "role": el.get("role", "AXButton")}
        row.update({key: el[key] for key in ("x", "y", "w", "h")})
        for key in ("title", "label", "id", "dialog", "ancestor"):
            if key in el:
                row[key] = el[key]
        if el.get("enabled") is False:
            row["enabled"] = False
        rows.append(row)
    return parse_table({"table": name, "frame_seq": seq, "frame": [1000, 800], "elements": rows})


class Ring:
    def newest(self) -> Frame:
        return self.frame


class Screen:
    """A session with a fake window: the real bound, the real sink, one stubbed read.

    `lists` is what each read of the window hands back, in order. `None` is a read that
    did not happen - the reader is gone, or the window closed mid-read.
    """

    list_for_action = RealSession.list_for_action

    def __init__(self, lists: list[Any]) -> None:
        self.clock = SessionClock()
        self.mode = "background"
        self.local = False
        self.cmd_id = "c_000000000009"
        self.sent_cmd_id: str | None = None
        self.frame = Frame(jpeg=b"", width=1000, height=800, t=0.0, meta={"display": 0, "windows": 1})
        self.ring = Ring()
        self.ring.frame = self.frame
        self.state: dict[str, Any] = {"frontmost_app": "Notepad"}
        self.target_app = None
        self.elements = ElementStore()
        self.lists = lists
        self.read_calls = 0
        self.acted: list[tuple[float, str, str]] = []
        self.action_times: list[dict[str, Any]] = []
        self.posted_lines: list[str] = []
        self.last_scroll: tuple[float, int, int] | None = None
        self.emitted: list[tuple[str, dict[str, Any]]] = []
        self.requests: list[tuple[str, str, int, dict[str, Any]]] = []
        self.labels: list[str] = []

    # -- the one thing faked: reading the window
    def refresh_elements(self, *, force: bool = False) -> None:
        self.read_calls += 1
        found = self.lists[min(self.read_calls - 1, len(self.lists) - 1)]
        if found is not None:
            self.elements.put(found)

    async def emit(self, kind: str, **data: Any) -> None:
        self.emitted.append((kind, data))

    async def request(self, cmd_id: str, kind: str, timeout: int, **payload: Any) -> dict[str, Any] | None:
        self.requests.append((cmd_id, kind, timeout, payload))
        return {"ok": True, "at": 5.0}

    async def label(self, text: str) -> None:
        self.labels.append(text)

    def validate_mode(self, mode: str) -> None:
        pass

    def scripted_ok(self, mode: str) -> bool:
        return False

    async def publish_tasks(self) -> None:
        pass


def line_for(session: Screen, el: dict[str, Any] | None = None) -> Command:
    """The line the model would write for the control it saw at #1, and the list it saw."""
    seen = table(el or element(), name="t_seen", seq=7)
    session.elements.put(seen)
    return Command(
        "el_press",
        {"el": 1, "element": dict(el or element(), role="AXButton", w=80, h=30), "table": "t_seen"},
        "press #1",
    )


def age_past_the_bound(session: Screen) -> None:
    """Make the list the line was written from old, without any event saying so."""
    latest = session.elements.latest
    assert latest is not None
    latest.t -= STALE_AFTER_S + 0.5


def press(session: Screen, command: Command) -> Any:
    return asyncio.run(ClientSink(session).execute(command, session.frame))


# ------------------------------------------------------ the click that must not happen


def test_a_table_past_the_bound_is_read_again_and_a_moved_control_is_refused() -> None:
    session = Screen([table(element(x=500), name="t_now", seq=11)])
    command = line_for(session)
    age_past_the_bound(session)
    result = press(session, command)
    assert result.error is not None, "a control that moved while the list sat still was pressed"
    assert result.error.startswith("control_changed (moved)"), result.error
    assert session.read_calls == 1, "the window was not read again before the line was used"
    assert session.requests == [], "the line reached the client anyway"


def test_a_table_past_the_bound_whose_control_is_gone_refuses_the_line() -> None:
    session = Screen([table(element(n=2, title="Cancel"), name="t_now", seq=11)])
    command = line_for(session)
    age_past_the_bound(session)
    result = press(session, command)
    assert result.error is not None and result.error.startswith("control_changed (gone)"), result.error
    assert session.requests == []


def test_a_table_past_the_bound_that_could_not_be_read_again_refuses_the_line() -> None:
    """No read, no list, no click: the old list is not a second opinion."""
    session = Screen([None])
    command = line_for(session)
    age_past_the_bound(session)
    result = press(session, command)
    assert result.error is not None
    assert result.error.startswith("stale_target"), result.error
    assert "3s" in result.error
    assert session.requests == [], "the line was sent with nothing to check it against"


def test_a_table_past_the_bound_that_did_not_change_still_goes_out() -> None:
    session = Screen([table(element(), name="t_now", seq=11)])
    command = line_for(session)
    age_past_the_bound(session)
    result = press(session, command)
    assert result.error is None, result.error
    assert session.read_calls == 1, "the line went out without the read the bound asks for"
    assert session.requests and session.requests[0][3]["cmds"][0]["element"]["n"] == 1


# ------------------------------------------------------------ the speed it buys


def test_a_table_inside_the_bound_is_not_read_again() -> None:
    session = Screen([table(element(x=500), name="t_now", seq=11)])
    command = line_for(session)
    result = press(session, command)
    assert result.error is None, "a young list was refused"
    assert session.read_calls == 0, "a repeat action inside the bound paid for a second walk"
    assert session.requests


def test_a_young_list_still_refuses_a_control_that_moved() -> None:
    """The bound is about age. A newer list inside it is still compared, as before."""
    session = Screen([])
    command = line_for(session)
    session.elements.put(table(element(x=500), name="t_now", seq=11))
    result = press(session, command)
    assert result.error is not None and "control_changed" in result.error
    assert session.requests == []


def test_a_session_with_no_element_store_behaves_as_it_did() -> None:
    """A harness, or a client that never sent a table: nothing here is stale."""
    session = Screen([])
    command = line_for(session)
    session.elements = None  # type: ignore[assignment]
    result = press(session, command)
    assert result.error is None, result.error
    assert session.requests


@pytest.mark.parametrize("age", [0.0, STALE_AFTER_S - 0.1, STALE_AFTER_S + 0.1])
def test_the_read_happens_exactly_when_the_bound_is_passed(age: float) -> None:
    session = Screen([table(element(), name="t_now", seq=11)])
    command = line_for(session)
    latest = session.elements.latest
    assert latest is not None
    latest.t -= age
    result = press(session, command)
    assert result.error is None, result.error
    assert session.read_calls == (1 if age > STALE_AFTER_S else 0)


# --------------------------------------- which read the control was checked against


def test_a_line_checked_against_a_read_taken_now_says_so() -> None:
    """An element line is allowed past the frame-age bound because this read happened.

    The outcome has to carry which guard was applied: a control compared with a list
    read at the moment of the action is a different fact from a control compared with
    the list the model was shown, and the person reading the log can only tell them
    apart if the result says which one it was.
    """
    session = Screen([table(element(), name="t_now", seq=11)])
    command = line_for(session)
    age_past_the_bound(session)
    result = press(session, command)
    assert result.error is None, result.error
    assert result.observed.get("control_check") == (
        "checked against a read taken now, because the list was past its bound"
    ), result.observed


def test_a_line_checked_against_the_list_it_was_written_from_says_that_instead() -> None:
    session = Screen([])
    command = line_for(session)
    result = press(session, command)
    assert result.error is None, result.error
    assert result.observed.get("control_check") == "checked against the list the model was shown", result.observed
