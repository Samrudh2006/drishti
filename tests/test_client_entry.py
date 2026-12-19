"""The packaged client offers what the machine can do, and arms its deadline first."""

from __future__ import annotations

import asyncio
import json
import sys
from typing import Any

import pytest

from drishti.client.app import Client
from drishti.client.dispatch import Dispatcher, desktop_actor


def test_the_factory_answers_for_this_platform(monkeypatch: pytest.MonkeyPatch) -> None:
    assert desktop_actor("linux") is None
    assert desktop_actor("darwin") is None
    monkeypatch.setattr(sys, "platform", "linux")
    assert desktop_actor() is None


def test_a_client_with_an_actor_offers_drive() -> None:
    """The test that would have caught the packaged exe refusing to start."""
    actor = object()  # what the actor does with a command is tested elsewhere
    client = Client("ws://127.0.0.1:1/v1/session", mode="drive", dispatcher=Dispatcher(actor=actor))
    assert client.modes() == ["dry-run", "drive"], client.modes()


def test_a_client_with_no_actor_offers_only_dry_run() -> None:
    client = Client("ws://127.0.0.1:1/v1/session", mode="dry-run", dispatcher=Dispatcher(actor=None))
    assert client.modes() == ["dry-run"], client.modes()


def test_forgetting_the_dispatcher_asks_the_factory_instead_of_downgrading(monkeypatch: pytest.MonkeyPatch) -> None:
    """The default is the real one, so no caller can silently lose drive."""
    from drishti.client import dispatch as dispatch_module

    monkeypatch.setattr(dispatch_module, "desktop_actor", lambda platform=None: object())
    client = Client("ws://127.0.0.1:1/v1/session", mode="drive")
    assert "drive" in client.modes(), client.modes()


def test_a_client_built_without_a_dispatcher_still_starts_off_windows() -> None:
    """Not being Windows is not a reason to refuse to start; it is a reason to say dry-run."""
    if sys.platform == "win32":
        pytest.skip(
            "this asserts the answer off Windows: a Windows box has a desktop, so a client "
            "built there offers drive and the assertion cannot apply"
        )
    client = Client("ws://127.0.0.1:1/v1/session", mode="drive")
    assert client.modes() == ["dry-run"], client.modes()
    assert client.dispatcher.actor is None


def test_the_deadline_is_armed_once_and_can_be_armed_before_open() -> None:
    """Armed in the entry point, so nothing that raises before run() outlives it."""
    client = Client("ws://127.0.0.1:1/v1/session", mode="drive", seconds=1)
    first = client.arm_deadline()
    try:
        second = client.arm_deadline()
        assert first is second, "a second arm must not start a second timer"
    finally:
        first.cancel()


def test_the_entry_point_builds_a_dispatcher_and_arms_before_running(monkeypatch: pytest.MonkeyPatch) -> None:
    """main() hands the client a dispatcher and arms the deadline before run()."""
    from drishti.client import __main__ as entry

    seen: dict[str, Any] = {}

    class FakeClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            seen["dispatcher"] = kwargs.get("dispatcher")
            seen["armed"] = False

        def arm_deadline(self) -> None:
            seen["armed"] = True

        async def run(self) -> Any:
            seen["ran"] = True
            # The entry point takes its exit code from the report, so a stand-in has
            # to answer the way a real one does.
            return type("Report", (), {"session": {"brain": "a brain"}, "exit_code": 0})()

    monkeypatch.setattr("drishti.client.app.Client", FakeClient)

    class FakeIcon:
        """A stand-in for the pill, because this test is about the entry point.

        Without this the test opened a real Win32 window: `main` builds the icon before
        it does anything else, and on the Windows runner `pill/win.py:402` raised an
        access violation inside `CreateWindowEx` on a session with no desktop. That is the
        native abort that killed windows-313 at 13% of the suite, with the whole run's
        output lost - the faulthandler dump names this test as the frame it died in.
        """

        def route(self, **_kwargs: Any) -> "FakeIcon":
            return self

        def set_mode(self, _mode: str) -> None:
            pass

        def refuse(self, _reason: str) -> None:
            pass

        def close(self) -> None:
            pass

    monkeypatch.setattr(entry, "_open_icon", lambda **_kwargs: FakeIcon())
    code = entry.main(["--url", "ws://127.0.0.1:1/v1/session", "--mode", "drive", "--seconds", "1"])
    assert code == 0
    assert isinstance(seen.get("dispatcher"), Dispatcher), seen
    assert seen["armed"] is True, "the deadline has to be armed before run()"
    assert seen["ran"] is True


def test_a_windows_desktop_that_cannot_be_driven_is_none_and_says_why(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A Windows session with no desktop to drive is a dry-run client, not a crash."""
    import types

    stub = types.ModuleType("drishti.actor")

    def no_display() -> None:
        raise RuntimeError("no display")

    stub.DesktopActor = no_display  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "drishti.actor", stub)
    monkeypatch.setattr(sys, "platform", "win32")
    assert desktop_actor() is None
    assert "cannot drive this desktop: RuntimeError: no display" in capsys.readouterr().out


def test_the_entry_point_reports_a_failed_session_instead_of_dying(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An unhandled exception in a windowed build shows a dialog nobody dismisses.

    A runner watched the exe for 120 s after it had already failed, which is a
    hang, not a crash. It now says what happened and exits 1.
    """
    from drishti.client import __main__ as entry

    class FailingClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def arm_deadline(self) -> None:
            pass

        async def run(self) -> Any:
            raise RuntimeError("127.0.0.1 isn't a valid URI")

    monkeypatch.setattr("drishti.client.app.Client", FailingClient)
    code = entry.main(["--url", "127.0.0.1", "--mode", "drive", "--seconds", "1"])
    assert code == 1
    out = capsys.readouterr().out
    # What the sentence must say, not the wording it used to have. It pinned
    # "RuntimeError: " until the class name was deliberately removed from every
    # sentence a person reads: a stale assertion, the same fault as the bare-run guard.
    assert "the session ended early" in out, out
    assert "127.0.0.1 isn't a valid URI" in out, out
    assert "RuntimeError" not in out and "Traceback" not in out, out


class _Posts:
    """An actor that can post window messages, which is what Background mode needs."""

    posts_input = True


def _sent_session_create(
    monkeypatch: pytest.MonkeyPatch, mode: str, target_app: str = "", actor: Any = None
) -> dict[str, Any]:
    import websockets

    sent: list[dict[str, Any]] = []

    class Socket:
        async def send(self, payload: str) -> None:
            sent.append(json.loads(payload))

        async def recv(self) -> str:
            return json.dumps({"type": "session.created", "data": {"brain": "a brain"}})

        async def close(self) -> None:
            pass

    async def connect(*args: Any, **kwargs: Any) -> Socket:
        return Socket()

    monkeypatch.setattr(websockets, "connect", connect)
    client = Client(
        "ws://127.0.0.1:1/v1/session",
        mode=mode,
        dispatcher=Dispatcher(actor=_Posts() if actor is None else actor),
        target_app=target_app,
    )
    asyncio.run(client.open())
    return dict(sent[0]["data"])


def test_a_drive_client_grants_drive_consent(monkeypatch: pytest.MonkeyPatch) -> None:
    """The brain refuses a drive session without consent, so the app must carry it.

    Without this the client opened a socket and was closed with 1008 "invalid
    session.create or missing consent": it could offer drive and still never
    drive, which is the same class of bug as offering no drive at all.
    """
    create = _sent_session_create(monkeypatch, "drive")
    assert create["mode"] == "drive"
    assert create["drive_consent"] is True


def test_a_dry_run_client_does_not_claim_drive_consent(monkeypatch: pytest.MonkeyPatch) -> None:
    create = _sent_session_create(monkeypatch, "dry-run")
    assert create["mode"] == "dry-run"
    assert create["drive_consent"] is False


def test_a_declared_target_app_offers_background_and_says_which_app(monkeypatch: pytest.MonkeyPatch) -> None:
    """The brain hands a scripted model input only in background mode for one app.

    Without a declared app the check's client was offered drive, was refused every
    line, and exited 0 having done nothing: a green exit code on an empty run.
    """
    client = Client(
        "ws://127.0.0.1:1/v1/session",
        mode="background",
        dispatcher=Dispatcher(actor=_Posts()),
        target_app="Notepad",
    )
    assert client.modes() == ["dry-run", "drive", "background"], client.modes()
    create = _sent_session_create(monkeypatch, "background", target_app="Notepad")
    assert create["mode"] == "background"
    assert create["target_app"] == "Notepad"


def test_background_is_not_offered_by_a_client_that_cannot_post(monkeypatch: pytest.MonkeyPatch) -> None:
    """A declared app is not enough: the client has to have a way to act in it.

    Offering Background to a client whose only input path is SendInput would promise
    the person their pointer stays theirs and then take it. The mode is offered when
    both halves exist, and the refusal is a sentence rather than a silent takeover.
    """
    client = Client(
        "ws://127.0.0.1:1/v1/session",
        mode="drive",
        dispatcher=Dispatcher(actor=object()),
        target_app="Notepad",
    )
    assert "background" not in client.modes(), client.modes()
    # And the session is refused in words rather than opened with a mode it cannot do.
    from drishti.client import trouble

    with pytest.raises(trouble.Refused):
        _sent_session_create(monkeypatch, "background", target_app="Notepad", actor=object())


def test_without_a_declared_app_background_is_not_offered() -> None:
    client = Client("ws://127.0.0.1:1/v1/session", mode="drive", dispatcher=Dispatcher(actor=object()))
    assert "background" not in client.modes(), client.modes()


class _RecordingSocket:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send(self, payload: str) -> None:
        self.sent.append(json.loads(payload))


def test_a_confirmation_with_nobody_to_ask_is_refused() -> None:
    """The shipped client used to answer every confirmation with its own yes.

    With a real person behind it that is a build that clicks on his screen without
    him, so with no one to ask the answer is no and the report records the ask.
    """
    client = Client("ws://127.0.0.1:1/v1/session", mode="dry-run")
    socket = _RecordingSocket()
    client._ws = socket  # type: ignore[assignment]
    asyncio.run(client._handle({"type": "confirm.request", "data": {"confirm_id": "k1", "summary": "send it"}}))
    # A refusal carries no evidence, because nothing was answered: the field says so
    # rather than leaving the brain to guess.
    assert socket.sent[-1]["data"] == {"confirm_id": "k1", "approved": False, "evidence": None}
    assert client.report.confirms == [{"confirm_id": "k1", "summary": "send it"}]


def test_a_confirmation_goes_to_the_person_when_there_is_one() -> None:
    asked: list[dict[str, Any]] = []

    async def on_confirm(data: dict[str, Any]) -> bool:
        asked.append(data)
        return True

    client = Client("ws://127.0.0.1:1/v1/session", mode="dry-run", on_confirm=on_confirm)
    socket = _RecordingSocket()
    client._ws = socket  # type: ignore[assignment]
    asyncio.run(client._handle({"type": "confirm.request", "data": {"confirm_id": "k2"}}))
    assert asked == [{"confirm_id": "k2"}]
    assert socket.sent[-1]["data"]["approved"] is True


def test_a_first_run_shows_the_icon_and_does_not_open_the_page_by_itself(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The first thing a person sees after installing is the eye, not a page.

    He installed a desktop agent and got a web page, and concluded the app was broken -
    "only looking like static image". The pill is what a first run shows; setup is what
    the pill offers when it is pressed. So the surface must not open on launch, and the
    route that opens it on a press must still be registered.
    """
    from drishti.client import __main__ as entry

    seen: dict[str, Any] = {"routed": [], "opened": 0}

    class FakeIcon:
        def route(self, **kwargs: Any) -> "FakeIcon":
            seen["routed"].append(kwargs)
            return self

        def set_mode(self, mode: str) -> None:
            seen["mode"] = mode

        def refuse(self, reason: str) -> None:
            seen["refused"] = reason

        def close(self) -> None:
            seen["closed"] = True

    class FakePage:
        def url(self) -> str:
            return "http://127.0.0.1:1/s/x/"

        def stop(self) -> None:
            seen["stopped"] = True

    class FakeClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def arm_deadline(self) -> None:
            pass

        async def run(self) -> Any:
            return type("Report", (), {"session": {"brain": "a brain"}, "exit_code": 0, "done_titles": []})()

    def opened(*_args: Any, **_kwargs: Any) -> Any:
        seen["opened"] += 1
        return None

    monkeypatch.setattr("drishti.client.app.Client", FakeClient)
    monkeypatch.setattr(entry, "_open_icon", lambda **_kwargs: FakeIcon())
    monkeypatch.setattr(entry, "_open_setup", lambda *_args, **_kwargs: FakePage())
    monkeypatch.setattr(entry, "_open_setup_surface", opened)
    monkeypatch.setattr(entry, "_is_installed", lambda: True)
    monkeypatch.setattr("drishti.client.setup.seen", lambda: False)
    code = entry.main(["--url", "ws://127.0.0.1:1/v1/session", "--mode", "drive", "--seconds", "1", "--no-spawn"])
    assert code == 0
    assert seen["opened"] == 0, "a first run opened the setup page by itself"
    assert any("open_setup" in kwargs for kwargs in seen["routed"]), (
        "the icon has no way to open setup, so the page can never be reached: " + repr(seen["routed"])
    )
