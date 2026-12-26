"""Parity: our client sink against the vendored one, command by command.

Each case runs both sinks against the same fake session and the same frame and
compares three things: the result (error, posted time, the client's clock), what
the client was sent, and what the session was told. A sink that posts the right
error but the wrong message is not parity.
"""

from __future__ import annotations

import asyncio
from io import BytesIO
from typing import Any

import pytest
from PIL import Image

from drishti.engine.sink import CLIPBOARD_NOTICE, ClientSink
from drishti.clock import SessionClock
from drishti.engine.commands import Command
from drishti.server.dispatch import WireSink
from drishti.engine.types import Frame

STALE_AFTER_S = 1.5

# `reply=None` cannot mean silence: FakeSession's default is a successful ack. This
# sentinel is the client that posts nothing back at all.
SILENT = object()


def image(width: int = 200, height: int = 120, colour: tuple[int, int, int] = (10, 10, 10)) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (width, height), colour).save(buffer, "PNG")
    return buffer.getvalue()


def frame(t: float = 0.0, jpeg: bytes | None = None, width: int = 200, height: int = 120) -> Frame:
    return Frame(jpeg=jpeg or image(width, height), width=width, height=height, t=t, meta={"display": 0})


class Ring:
    def __init__(self, newest: Frame) -> None:
        self.newest_frame = newest

    def newest(self) -> Frame:
        return self.newest_frame


class FakeSession:
    """What the sink is allowed to touch on a session, and nothing else."""

    def __init__(self, *, mode: str = "background", local: bool = False, reply: dict[str, Any] | None = None) -> None:
        self.clock = SessionClock()
        self.mode = mode
        self.local = local
        self.cmd_id = "c_000000000007"
        self.sent_cmd_id: str | None = None
        self.ring = Ring(frame())
        self.acted: list[tuple[float, str, str]] = []
        self.action_times: list[dict[str, Any]] = []
        self.last_scroll: tuple[float, int, int] | None = None
        self.emitted: list[tuple[str, dict[str, Any]]] = []
        self.requests: list[tuple[str, str, int, dict[str, Any]]] = []
        self.labels: list[str] = []
        self.published = 0
        self._reply = SILENT if reply is SILENT else (reply if reply is not None else {"ok": True, "at": 5.0})

    async def emit(self, kind: str, **data: Any) -> None:
        self.emitted.append((kind, data))

    async def request(self, cmd_id: str, kind: str, timeout: int, **payload: Any) -> Any:
        self.requests.append((cmd_id, kind, timeout, payload))
        return None if self._reply is SILENT else self._reply

    async def label(self, text: str) -> None:
        self.labels.append(text)

    def validate_mode(self, mode: str) -> None:
        if mode not in ("background", "dry-run", "guide", "drive"):
            raise ValueError(f"bad mode {mode}")

    def scripted_ok(self, mode: str) -> bool:
        return mode == "dry-run"

    async def publish_tasks(self) -> None:
        self.published += 1


def cmd(verb: str, raw: str | None = None, **args: Any) -> Command:
    return Command(verb=verb, args=args, raw=raw or f"{verb} {' '.join(str(v) for v in args.values())}".strip())


def run(sink: Any, command: Command, picture: Frame) -> tuple[Any, FakeSession]:
    result = asyncio.run(sink.execute(command, picture))
    return result, sink.s


def compare(
    make_cmd: Any,
    picture: Frame,
    *,
    session_kwargs: dict[str, Any] | None = None,
    scripted: bool = False,
    same_error: bool = True,
) -> tuple[Any, FakeSession]:
    """Run both sinks on the same input and fail on any difference.

    `same_error=False` is for the one place the two are meant to differ: a line the
    client never answered. Ours says `sent_without_acknowledgement`, which the shipped
    loop reads as "it may have run" and stops on; the vendored sink still folds that
    into "no acknowledgement", which the vendored loop reads as a failure. The two are
    held apart here, deliberately, and `test_a_silent_client_is_unknown_not_a_refusal`
    pins each side's words - the difference is the fix, not an oversight.
    """
    kwargs = dict(session_kwargs or {})
    theirs = WireSink(FakeSession(**kwargs), scripted=scripted)
    ours = ClientSink(FakeSession(**kwargs), scripted=scripted)
    their_result, their_session = run(theirs, make_cmd(), picture)
    our_result, our_session = run(ours, make_cmd(), picture)

    if same_error:
        assert our_result.error == their_result.error
    assert our_result.posted_client_t == their_result.posted_client_t
    assert (our_result.posted_t is None) == (their_result.posted_t is None)
    assert our_session.emitted == their_session.emitted
    assert our_session.requests == their_session.requests
    assert our_session.labels == their_session.labels
    assert our_session.published == their_session.published
    assert our_session.sent_cmd_id == their_session.sent_cmd_id
    assert our_session.last_scroll == their_session.last_scroll
    assert [(v, r) for _, v, r in our_session.acted] == [(v, r) for _, v, r in their_session.acted]
    assert [t["line"] for t in our_session.action_times] == [t["line"] for t in their_session.action_times]
    return our_result, our_session


def test_a_click_posts_the_same_message() -> None:
    result, session = compare(lambda: cmd("click", "click 100 60", x=100, y=60), frame())
    assert result.error is None
    sent = session.requests[0][3]["cmds"][0]
    assert sent["target"] == {"x": 100, "y": 60, "display": 0}
    assert sent["line"] == "click 100 60"


def test_say_is_emitted_and_also_posted() -> None:
    """The client draws the line, so it goes out on the wire as well as the socket."""
    _, session = compare(lambda: cmd("say", "say hello", text="hello"), frame())
    assert session.emitted == [("say", {"text": "hello"})]
    assert len(session.requests) == 1


def test_task_republishes_the_list() -> None:
    _, session = compare(lambda: cmd("task", "task"), frame())
    assert session.published == 1


def test_the_ink_line_says_the_rect_it_emitted(capsys: pytest.CaptureFixture[str]) -> None:
    """The line a wrong-place run needs: the rect that was planned, on stderr.

    Ink appeared in the wrong place on one head and not on the ones either side
    of it, and the four numbers that tell page space from frame space were in no
    log at all. This is that line, fired through the real sink rather than
    assumed: a log line nobody has seen fire is a line in the wrong branch of an
    if.
    """
    ours = ClientSink(FakeSession())
    run(ours, cmd("inspect", "inspect 12 34 56 78", x=12, y=34, w=56, h=78), frame())
    err = capsys.readouterr().err
    assert "ink: emitted rect" in err, err
    for n in ("12", "34", "56", "78"):
        assert n in err, err


def test_inspect_draws_ink_and_still_posts() -> None:
    _, session = compare(lambda: cmd("inspect", "inspect 0 0 10 10", x=0, y=0, w=10, h=10), frame())
    assert session.emitted[0][0] == "ink.draw"
    assert session.requests


def test_a_stale_frame_stops_the_click() -> None:
    old = frame(t=0.0)
    new = frame(t=0.1, jpeg=image(200, 120, colour=(240, 240, 240)))

    def make() -> Any:
        return cmd("click", "click 100 60", x=100, y=60)

    theirs = WireSink(FakeSession(), scripted=False)
    ours = ClientSink(FakeSession(), scripted=False)
    theirs.s.ring = Ring(new)
    ours.s.ring = Ring(new)
    theirs.s.clock.now = lambda: 99.0  # type: ignore[method-assign]
    ours.s.clock.now = lambda: 99.0  # type: ignore[method-assign]
    their_result, _ = run(theirs, make(), old)
    our_result, our_session = run(ours, make(), old)
    assert our_result.error == their_result.error
    assert str(our_result.error).split(":")[0] == "stale_target", our_result.error
    assert our_session.requests == []


def test_a_copy_sends_the_region_and_says_so_once() -> None:
    def make() -> Any:
        return cmd("copy", "copy 20 20 80 40", x=20, y=20, w=80, h=40)

    _, session = compare(make, frame())
    assert session.requests[0][3]["cmds"][0]["image"]["width"] == 80
    assert session.emitted == [("say", {"text": CLIPBOARD_NOTICE})]


def test_a_copy_of_nothing_is_refused() -> None:
    _, session = compare(lambda: cmd("copy", "copy 500 500 10 10", x=500, y=500, w=10, h=10), frame())
    assert session.requests == []
    assert session.emitted == []


ELEMENT = {"x": 40, "y": 20, "w": 60, "h": 30}


def test_an_element_command_needs_a_table() -> None:
    _, session = compare(lambda: cmd("el_press", "el_press 3 12", element=ELEMENT, el=3), frame())
    assert session.requests == []


def test_an_element_command_sends_the_table_and_the_number() -> None:
    table = {"app": "Notepad", "rows": []}
    result, session = compare(lambda: cmd("el_press", "el_press 3 12", element=ELEMENT, table=table, el=3), frame())
    assert result.error is None
    # The box travels with the line: the client presses the centre of the box the brain
    # checked, so the payload carries the box as well as the table and the number. Both
    # sinks post this same message, which is what this file exists to hold.
    assert session.requests[0][3]["cmds"][0]["element"] == {**ELEMENT, "table": table, "n": 3}


def test_an_ax_only_line_says_so() -> None:
    table = {"app": "Notepad", "rows": []}
    _, session = compare(
        lambda: cmd("el_focus", "el_focus 3 12", element=ELEMENT, table=table, el=3, ax_only=True), frame()
    )
    assert session.requests[0][3]["cmds"][0]["ax_only"] is True


def test_a_stop_while_the_label_goes_out_posts_nothing() -> None:
    theirs = WireSink(FakeSession())
    ours = ClientSink(FakeSession())
    theirs.stopping = lambda: True
    ours.stopping = lambda: True
    command = cmd("click", "click 100 60", x=100, y=60)
    their_result, their_session = run(theirs, command, frame())
    our_result, our_session = run(ours, command, frame())
    assert our_result.error == their_result.error
    assert our_session.requests == their_session.requests == []


def test_guide_mode_refuses_to_act() -> None:
    _, session = compare(lambda: cmd("click", "click 100 60", x=100, y=60), frame(), session_kwargs={"mode": "guide"})
    assert session.requests == []


def test_a_scripted_planner_never_leaves_dry_run() -> None:
    _, session = compare(
        lambda: cmd("click", "click 100 60", x=100, y=60), frame(), session_kwargs={"mode": "background"}, scripted=True
    )
    assert session.requests == []


def test_a_refusal_carries_the_client_reason() -> None:
    result, session = compare(
        lambda: cmd("click", "click 100 60", x=100, y=60),
        frame(),
        session_kwargs={"reply": {"ok": False, "error": "no_target_app: nothing focused"}},
    )
    assert result.error == "no_target_app: nothing focused"
    assert session.acted == []


def error_from(sink_cls: Any, reply: Any) -> Any:
    """The error one sink reports for a click the client answers with `reply`.

    Built here rather than through `compare`, because `compare` names our sink
    `theirs` and the vendored one `ours` (the names predate the split), and the whole
    point of these two cases is which sink said what.
    """
    return asyncio.run(
        sink_cls(FakeSession(reply=reply)).execute(cmd("click", "click 100 60", x=100, y=60), frame())
    ).error


@pytest.mark.parametrize("reply", [{}, {"ok": False}])
def test_an_answer_that_says_no_is_a_refusal(reply: dict[str, Any]) -> None:
    """The client answered, and the answer was not ok: a refusal, not silence.

    Both sinks say so now. Until this change the engine's sink folded an answer that
    said no together with no answer at all, and the two are not the same fact: a refusal
    means the line did not run, silence means it may have.
    """
    assert error_from(WireSink, reply) == "refused by the app"
    assert error_from(ClientSink, reply) == "refused by the app"


def test_a_silent_client_is_unknown_not_a_refusal() -> None:
    """Posted and never answered: it may have run, and only that is said."""
    from drishti.brain.loop import NO_ACKNOWLEDGEMENT

    assert error_from(WireSink, SILENT) == NO_ACKNOWLEDGEMENT
    # The engine's sink used to answer "no acknowledgement" here, which every caller
    # treats as a failure - so a slow ack sent the line again. It is the same outcome as
    # the wire sink's now.
    assert error_from(ClientSink, SILENT) == NO_ACKNOWLEDGEMENT


def test_an_ack_without_a_client_time_reports_none() -> None:
    result, _ = compare(
        lambda: cmd("click", "click 100 60", x=100, y=60), frame(), session_kwargs={"reply": {"ok": True}}
    )
    assert result.posted_client_t is None


def test_the_session_builds_our_sink_by_default_and_the_vendored_one_when_named(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from drishti.engine.select import sink_class
    from drishti.server.dispatch import WireSink as VendoredSink

    monkeypatch.delenv("DRISHTI_ENGINE", raising=False)
    assert sink_class() is ClientSink, "the default is ours now"
    assert sink_class("vendored") is VendoredSink
    assert sink_class("ours") is ClientSink
    # A name that cannot be read is the default, not the vendored sink: a typo must
    # not quietly select the engine without the done check.
    assert sink_class("nonsense") is ClientSink


def test_a_say_with_no_client_is_an_error_not_a_silence() -> None:
    """No websocket means the line cannot land, so the task hears it now.

    The vendored sink emits into a socket that is not there and carries on, which
    is how a task can finish with nothing on screen and no error anywhere.
    """
    session = FakeSession()
    session.ws = None
    sink = ClientSink(session)
    result = asyncio.run(sink.execute(cmd("say", "say hello", text="hello"), frame()))
    assert result.error is not None
    assert "no client" in result.error
    assert session.emitted == []
    assert session.requests == []


def test_the_vendored_sink_loses_the_same_line() -> None:
    """The divergence, pinned: the same input is silent upstream and an error here."""
    session = FakeSession()
    session.ws = None
    result = asyncio.run(WireSink(session).execute(cmd("say", "say hello", text="hello"), frame()))
    assert result.error is None
    assert session.emitted == [("say", {"text": "hello"})]


def test_a_say_with_a_client_attached_still_goes_out() -> None:
    session = FakeSession()
    session.ws = object()
    result = asyncio.run(ClientSink(session).execute(cmd("say", "say hello", text="hello"), frame()))
    assert result.error is None
    assert session.emitted == [("say", {"text": "hello"})]
    assert len(session.requests) == 1


# -- the application's own answer, on the result ----------------------------


def test_a_typed_field_that_was_read_back_gives_the_result_a_witness() -> None:
    """`ExecResult.witness` is where the vendored loop reads it, so the sink must fill it.

    Until 20 December the field did not exist: `brain/loop.py` read
    `getattr(res, "witness", "")` from a result that never had one, so `drishti run` could
    not end a task on a confirmed action however well the action had landed.
    """
    reply = {"ok": True, "at": 5.0, "observed": {"text": "hello"}}
    result, _session = run(ClientSink(FakeSession(reply=reply)), cmd("type", text="hello"), frame())
    assert result.witness == "the field shows the text", result


def test_a_field_holding_something_else_is_not_a_witness() -> None:
    """A read that came back and disagreed is an answer, and not one that confirms."""
    reply = {"ok": True, "at": 5.0, "observed": {"text": "something the person typed"}}
    result, _session = run(ClientSink(FakeSession(reply=reply)), cmd("type", text="hello"), frame())
    assert result.witness == "", result


def test_a_field_that_was_not_read_is_not_a_witness() -> None:
    """No read is the absence of an answer, which is what `unverified` is for."""
    reply = {"ok": True, "at": 5.0, "observed": {}}
    result, _session = run(ClientSink(FakeSession(reply=reply)), cmd("type", text="hello"), frame())
    assert result.witness == "", result
