"""The element walk runs in a helper process, and a fault in it kills the helper.

The Windows lane died three times inside one Win32 call with three different native
codes (0xc0000005, 0xc000001d, 0xc0000096), and a native fault is not an exception: no
`except` in the process can see it. So the walk moved out of the process that must
survive it, and these tests are about the two things that makes true:

* a helper that dies is a death the parent reports, with the exit code, and never an
  empty screen;
* the next step still runs, because the next read gets a fresh helper.

The child in these tests speaks the helper's protocol and dies with a real fault - an
access violation on Windows, SIGSEGV elsewhere - so what is being tested is the same
kind of death the product was crashing with, not a raised exception dressed as one. The
real helper over a real window is `tests/test_element_helper_windows.py`.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from drishti.structure import reader as seam
from drishti.structure.elements import Element
from drishti.structure.reader_process import (
    COOLDOWN_S,
    ELEMENT_HELPER_FLAG,
    MAX_DEATHS,
    ProcessReader,
    ReaderDied,
    WindowRef,
    exit_text,
    helper_argv,
)
from drishti.structure.uia_win import UiaTimeout

# A child that speaks the protocol. `mode` decides how it fails:
#   answer      - answers every read with one button
#   crash-once  - answers the second read, faults on the first
#   crash-always - faults on every read
#   crash-after-first-windows - answers the first window list and faults at once, so the
#                helper is already dead before the next request is written
#   sleep       - never answers a read
CHILD = """
import ctypes, json, os, sys, time

mode = sys.argv[1]
count_path = sys.argv[2]


def bump():
    n = 0
    if os.path.exists(count_path):
        n = int(open(count_path).read().strip() or 0)
    n += 1
    open(count_path, "w").write(str(n))
    return n


def answer(payload):
    sys.stdout.write(json.dumps(payload) + "\\n")
    sys.stdout.flush()


TABLE = {
    "ok": True,
    "v": 1,
    "elements": [
        {
            "eid": "button:Save",
            "role": "button",
            "name": "Save",
            "rect": [10, 10, 40, 20],
            "enabled": True,
            "actions": ["click"],
            "value": "",
            "depth": 1,
        }
    ],
    "skipped": 2,
    "errors": 1,
    "unnamed": 3,
    "cached": False,
}

for line in sys.stdin.buffer:
    request = json.loads(line)
    op = request.get("op")
    if op == "stop":
        break
    if op == "ping":
        answer({"ok": True, "v": 1, "pid": os.getpid(), "dpi": 2})
        continue
    if op == "windows":
        answer(
            {
                "ok": True,
                "v": 1,
                "windows": [
                    {"hwnd": 11, "title": "report.docx - Word", "rect": [0, 0, 900, 600], "foreground": True},
                    {"hwnd": 22, "title": "Notepad", "rect": [1, 2, 3, 4], "foreground": False},
                ],
            }
        )
        if mode == "crash-after-first-windows" and bump() == 1:
            ctypes.memset(1, 0, 8)  # a real fault, after the answer and before the next request
        continue
    if op == "read":
        seen = bump()
        if mode == "crash-always" or (mode == "crash-once" and seen == 1):
            ctypes.memset(1, 0, 8)  # a real fault: 0xc0000005 on Windows, SIGSEGV elsewhere
        if mode == "sleep":
            time.sleep(30)
        payload = dict(TABLE)
        if mode == "answer-old":
            payload.pop("unnamed", None)  # a helper from before the field existed
        answer(payload)
        continue
    answer({"ok": False, "v": 1, "kind": "error", "message": "no " + str(op)})
"""


def child(tmp_path: Path, mode: str) -> list[str]:
    script = tmp_path / "helper_child.py"
    script.write_text(CHILD, encoding="utf-8")
    return [sys.executable, str(script), mode, str(tmp_path / "reads.txt")]


def test_the_parent_asks_a_process_and_gets_the_same_table(tmp_path: Path) -> None:
    """The transport returns the same `Element` list the in-process reader returned."""
    asked: list[dict[str, Any]] = []
    reader = ProcessReader(argv=child(tmp_path, "answer"), on_death=asked.append)

    windows = reader.windows()
    assert [w.hwnd for w in windows] == [11, 22]
    assert isinstance(windows[0], WindowRef)
    assert windows[0].NativeWindowHandle == 11, "the session's cache key reads this name"

    front = reader.window()
    assert front.hwnd == 11, "the window in front is the one flagged foreground"

    named = reader.window("notepad")
    assert named.hwnd == 22, "a title match is case-insensitive, as it always was"

    found = reader.read(front)
    assert [element.name for element in found] == ["Save"]
    assert isinstance(found[0], Element)
    assert found[0].actions == frozenset({"click"})
    assert reader.skipped == 2 and reader.errors == 1, "the counters still mean what they meant"
    assert reader.unnamed == 3, (
        "the helper's count of controls with no words has to survive the boundary: it is the "
        "number a session needs to say a window publishes no names instead of calling the "
        "control absent"
    )
    assert asked == [], "a helper that answers is not a death"
    pump = reader._pump_thread
    assert pump is not None and pump.is_alive()
    reader.close()
    assert not pump.is_alive() and reader._pump_thread is None


def test_an_answer_from_a_helper_without_the_unnamed_count_reads_as_zero(tmp_path: Path) -> None:
    """A helper older than the field is not an error: absent means none counted, not a raise."""
    reader = ProcessReader(argv=child(tmp_path, "answer-old"))
    try:
        reader.read(reader.window())
        assert reader.unnamed == 0
    finally:
        reader.close()


def test_a_helper_that_dies_is_a_death_and_not_an_empty_screen(tmp_path: Path) -> None:
    """The one distinction this whole change exists for, tested from the parent's side.

    The helper is made to fault after it answers the window list and before the read is
    written, and the test waits for the process to be gone before it asks. It used to
    fault *during* the read, which put the helper's fault and the parent's answer timeout
    in a race: on a loaded runner the timeout won and this test failed with
    `UiaTimeout: the window did not answer within 3.00s` where a death was expected -
    linux (3.13) at 18:29 and linux (3.12) at 18:50 on 22 December, both on commits that
    change two markdown files. A death that has already happened cannot be raced.
    """
    deaths: list[dict[str, Any]] = []
    reader = ProcessReader(argv=child(tmp_path, "crash-after-first-windows"), on_death=deaths.append)
    try:
        root = reader.window()
        pump = reader._pump_thread
        # Not `is_alive()`: the helper faults the moment it has answered the window
        # list, so on a loaded runner the pump is already gone by the time this line
        # runs, and macos at 3bfd82a4 failed here with `<Thread(element-helper, stopped
        # daemon)> ... and False`. A liveness check at an arbitrary instant is a race
        # dressed as an assertion. What this test is for is the death below, which is
        # asserted from the process's own exit code and the reader's report.
        assert pump is not None, "a window list came back with no pump behind it"
        process = reader._process
        assert process is not None
        assert process.wait(timeout=30) != 0, "the helper did not fault after answering the window list"
        with pytest.raises(ReaderDied) as died:
            reader.read(root)
        assert not pump.is_alive(), "restarting a helper cannot leave its old pump behind"
        assert died.value.exit_code is not None, "a death without its exit code is half a report"
        assert "the element reader process" in str(died.value)
        assert "runs without them" in str(died.value), "the sentence has to say what it means for the step"
        assert deaths and deaths[0]["exit_code"] == died.value.exit_code
        assert deaths[0]["sentence"] == str(died.value)

        # The next step still runs: a fresh helper, and a table.
        again = reader.read(reader.window())
        assert [element.name for element in again] == ["Save"]
    finally:
        reader.close()


def test_a_helper_that_died_before_its_answer_is_a_death_not_a_silent_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A dead helper reported as "did not answer" is the same fault as not found.

    On a loaded 3.13 runner the answer never reached the queue and the timeout branch won
    the race, so a process that had already exited was reported as a window that stayed
    silent. This reproduces that race without a loaded machine: the child has exited and
    the answer queue is empty.
    """
    import queue as queue_module

    class Pipe:
        def write(self, _data: bytes) -> None:
            return None

        def flush(self) -> None:
            return None

        def close(self) -> None:
            return None

    class Exited:
        stdin = Pipe()

        def poll(self) -> int:
            return 9

        def wait(self, timeout: float | None = None) -> int:
            return 9

        def kill(self) -> None:
            return None

    reader = ProcessReader(argv=child(tmp_path, "crash-once"), timeout_s=0.05)
    try:
        monkeypatch.setattr(reader, "_ensure", lambda _op: (Exited(), queue_module.Queue()))
        with pytest.raises(ReaderDied) as died:
            reader._ask("read", hwnd=1)
        assert died.value.exit_code == 9, "the exit code is what says which death this was"
        assert "stopped answering" in str(died.value)
    finally:
        reader.close()


def test_a_helper_that_stops_answering_is_killed_and_says_so(tmp_path: Path) -> None:
    reader = ProcessReader(argv=child(tmp_path, "sleep"), timeout_s=0.4)
    try:
        root = reader.window()
        pump = reader._pump_thread
        assert pump is not None and pump.is_alive()
        with pytest.raises(UiaTimeout):
            reader.read(root)
        assert not pump.is_alive() and reader._pump_thread is None
        assert reader.timed_out is True
        assert reader.degraded() is True, "a wedged helper is not asked again at once"
        assert reader._process is None, "the wedged process was killed rather than abandoned"
    finally:
        reader.close()


def test_a_fault_loop_stops_after_the_cap(tmp_path: Path) -> None:
    """Three deaths, then no new process: a fault loop costs three and stops."""
    deaths: list[dict[str, Any]] = []
    reader = ProcessReader(argv=child(tmp_path, "crash-always"), on_death=deaths.append)
    try:
        for _ in range(MAX_DEATHS):
            with pytest.raises(ReaderDied):
                reader.read(reader.window())
        with pytest.raises(ReaderDied) as stopped:
            reader.read(reader.window())
        assert "is not being started again" in str(stopped.value)
        assert f"{COOLDOWN_S:.0f}s" in str(stopped.value), "the window says how long it is"
        assert reader.starts == MAX_DEATHS, f"the cap let {reader.starts} processes start"
        assert len(deaths) == MAX_DEATHS
        assert reader.degraded() is True
    finally:
        reader.close()


def test_a_dead_helper_is_never_an_empty_list(tmp_path: Path) -> None:
    """`[]` is a claim that the screen has no controls. A death makes no such claim."""
    reader = ProcessReader(argv=child(tmp_path, "crash-always"))
    try:
        with pytest.raises(ReaderDied):
            reader.read()
    finally:
        reader.close()


def test_a_frozen_build_starts_itself_with_the_private_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert helper_argv() == [sys.executable, ELEMENT_HELPER_FLAG]


def test_from_source_the_helper_is_a_module(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delattr(sys, "frozen", raising=False)
    assert helper_argv() == [sys.executable, "-m", "drishti.structure.win_helper"]


def test_the_parent_and_the_helper_agree_on_the_flag() -> None:
    from drishti.structure import win_helper

    assert win_helper.FLAG == ELEMENT_HELPER_FLAG


def test_an_exit_code_reads_as_a_fault_when_it_is_one() -> None:
    assert exit_text(0xC0000005) == "0xC0000005 (access violation)"
    assert exit_text(0xC000001D) == "0xC000001D (illegal instruction)"
    assert exit_text(-11) == "killed by signal 11"
    assert exit_text(3) == "3"
    assert "could not be read" in exit_text(None)


def test_the_helper_answers_ping_and_refuses_what_it_does_not_know() -> None:
    import io

    from drishti.structure import win_helper

    requests = io.BytesIO(b'{"op":"ping"}\n{"op":"no-such-thing"}\n{"op":"stop"}\n')
    answers = io.BytesIO()
    assert win_helper.serve(requests, answers) == 0
    lines = [json.loads(line) for line in answers.getvalue().splitlines()]
    assert lines[0]["ok"] is True and lines[0]["v"] == win_helper.VERSION
    assert lines[1]["ok"] is False and "no 'no-such-thing'" in lines[1]["message"]


def test_the_fault_seam_kills_the_helper_itself() -> None:
    """The seam a test uses to fault the real helper: it must be a real death.

    Run as the module a parent starts, with the seam set, and check the process ended the
    way a native fault ends it rather than the way a raised error does.
    """
    import os
    import subprocess

    env = {
        **os.environ,
        "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"),
        "DRISHTI_ELEMENT_HELPER_FAULT": "access-violation",
    }
    completed = subprocess.run(  # noqa: S603 - fixed argv, no shell
        [sys.executable, "-m", "drishti.structure.win_helper"],
        input=b'{"op":"read","hwnd":0}\n',
        capture_output=True,
        env=env,
        timeout=60,
    )
    assert completed.returncode != 0, "the seam did not fault the helper"
    assert completed.stdout == b"", "a faulted read must not return a table"
    if sys.platform == "win32":
        assert completed.returncode in (0xC0000005, -1073741819), completed.stderr
        assert b"Windows fatal exception: access violation" in completed.stderr
    else:
        assert completed.returncode == -11, f"expected SIGSEGV, got {completed.returncode}"
        assert b"Fatal Python error: Segmentation fault" in completed.stderr


def test_the_seam_is_off_unless_it_is_set(tmp_path: Path) -> None:
    """A helper started the way the product starts it reads, and does not fault."""
    import os
    import subprocess

    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
    env.pop("DRISHTI_ELEMENT_HELPER_FAULT", None)
    completed = subprocess.run(  # noqa: S603 - fixed argv, no shell
        [sys.executable, "-m", "drishti.structure.win_helper"],
        input=b'{"op":"ping"}\n{"op":"stop"}\n',
        capture_output=True,
        env=env,
        timeout=60,
    )
    assert completed.returncode == 0
    first = json.loads(completed.stdout.splitlines()[0])
    assert first["ok"] is True


# -- the seam in the product ------------------------------------------------


def test_windows_reads_go_through_the_shared_helper(monkeypatch: pytest.MonkeyPatch) -> None:
    """`read_elements()` on Windows asks the helper, and a fake client still does not."""
    asked: list[Any] = []

    class FakeReader:
        def window(self, title_contains: str = "") -> WindowRef:
            asked.append(("window", title_contains))
            return WindowRef(11, "report.docx - Word")

        def read(
            self, root: Any = None, *, max_depth: int | None = None, max_elements: int | None = None
        ) -> list[Element]:
            asked.append(("read", getattr(root, "hwnd", 0)))
            return [Element(eid="button:Save", role="button", name="Save")]

    monkeypatch.setattr(seam.sys, "platform", "win32")
    monkeypatch.setattr(seam, "_SHARED", FakeReader())
    found = seam.read_elements(title_contains="report")
    assert [element.name for element in found] == ["Save"]
    assert asked == [("window", "report"), ("read", 11)]


def test_a_client_handed_in_is_read_here_and_not_in_a_process(monkeypatch: pytest.MonkeyPatch) -> None:
    """A fake UI Automation client cannot cross a process boundary, so it does not try."""
    monkeypatch.setattr(seam.sys, "platform", "win32")

    def refuse() -> Any:
        raise AssertionError("a fake client was sent to the helper process")

    monkeypatch.setattr(seam, "shared_reader", refuse)
    from drishti.structure import uia_win

    class Control:
        ControlTypeName = "ButtonControl"
        Name = "Save"
        AutomationId = ""
        IsEnabled = True
        IsOffscreen = False
        BoundingRectangle = SimpleNamespace(left=0, top=0, right=10, bottom=10)

        def GetChildren(self) -> list[Any]:
            return []

        def GetValuePattern(self) -> Any:
            raise RuntimeError("no value pattern")

    class Auto:
        def GetForegroundControl(self) -> Any:
            return Control()

    assert [element.name for element in seam.read_elements(Auto())] == ["Save"]
    assert uia_win is not None


def test_studio_does_not_host_the_brain_in_process() -> None:
    """The condition that earns Studio its exemption, asserted rather than assumed.

    `test_only_the_helper_reads_another_programs_window` lets `studio.py` read window
    titles because a UI Automation fault there cannot take the brain down: Studio starts
    the brain as a child process (`python -m drishti run`), it does not import it. That is
    the half that has to keep holding, so it is checked: no engine loop, no engine
    session, no server session, and the run is started through a subprocess.
    """
    source = (Path(__file__).resolve().parents[1] / "src" / "drishti" / "studio.py").read_text(encoding="utf-8")
    hosted = [
        name
        for name in ("engine.loop", "engine.session", "server.session", "EngineLoop", "SessionOurBrain", "OurBrain")
        if name in source
    ]
    assert hosted == [], (
        "studio.py hosts the brain in-process (" + ", ".join(hosted) + "), so its window-read "
        "exemption no longer holds: route its list_windows calls through the helper instead"
    )
    assert "subprocess.Popen" in source and '"drishti"' in source, (
        "studio.py no longer starts the brain as a child process, which is the reason it may read windows itself"
    )


def test_only_the_helper_reads_another_programs_window() -> None:
    """The rule this change exists to make true, checked where a reviewer would look.

    `list_windows`, the UI Automation walk and the focused-field read are the calls that
    read another program's window. Only the helper runs them; every other module asks the
    helper. A second import of one of them is how the crash comes back.
    """
    root = Path(__file__).resolve().parents[1] / "src" / "drishti"
    allowed = {
        "structure/uia_win.py",  # the walk, which runs in the helper
        "structure/win_helper.py",  # the helper itself
        "structure/reader.py",  # the seam, which may name a reader to route to it
        "structure/uia_watch.py",  # the event watcher the walk's cache is built from
        # Studio lists window titles to show the person a picker, and that is safe for
        # one reason: it is a separate process that starts the brain with
        # `python -m drishti run`, so a UI Automation fault in Studio cannot take the
        # brain down with it. The rule this test exists for is that the process which
        # has to survive such a fault never loads the window reader, and Studio is not
        # that process - proved by the test below rather than by this comment. If Studio
        # ever hosts the brain in-process, the exemption stops being true and these two
        # imports have to move onto the helper path.
        "studio.py",
    }
    names = ("list_windows", "UiaReader", "read_elements", "_windows", "_focused_control")
    offenders: list[str] = []
    for path in sorted(root.rglob("*.py")):
        relative = path.relative_to(root).as_posix()
        if relative in allowed:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            stripped = line.strip()
            if not stripped.startswith(("from ", "import ")):
                continue
            if "uia_win" not in stripped and "win_windows" not in stripped:
                continue
            if any(name in stripped for name in names):
                offenders.append(f"{relative}:{number}: {stripped}")
    assert offenders == [], (
        "these imports read another program's window, so the process that has to survive "
        "a UI Automation fault would load UI Automation too; only the helper may. Each "
        "line is file:line: the import that has to move onto the helper path:\n" + "\n".join(offenders)
    )


def test_the_watch_and_the_handoff_ask_the_helper_for_the_window_list() -> None:
    """The two callers that were still reading titles in this process, pinned by name."""
    root = Path(__file__).resolve().parents[1] / "src" / "drishti"
    for name in ("engine/watch.py", "engine/handoff.py"):
        text = (root / name).read_text(encoding="utf-8")
        assert "windows_now" in text, f"{name} reads the window list without the helper"


# -- what the product does with a death ------------------------------------


def test_a_death_is_one_journal_line_with_the_exit_code(tmp_path: Path) -> None:
    """What a person reading `drishti journal` finds after the walk's process died.

    The line carries the code, the sentence and the restart count, says nothing was sent,
    and is written with a verb `drishti undo` passes over - a read is not an action, so an
    undo must not stop on a death and leave the click before it standing.
    """
    from drishti.engine.journal import Journal, records
    from drishti.engine.reader_death import LINE, record
    from drishti.engine.undo import SILENT, entries

    death = {
        "sentence": "the element reader process stopped answering while reading the screen "
        "(0xC0000005 (access violation)), so the controls on the screen could not be read and this "
        "step runs without them",
        "op": "read",
        "exit_code": 0xC0000005,
        "exit_text": "0xC0000005 (access violation)",
        "deaths": 1,
        "cooldown_s": 0.0,
    }
    written = record(tmp_path, death)
    assert written is not None
    assert Journal(tmp_path / "journal.jsonl").verify() is None, "the chain did not follow"

    lines = list(records(tmp_path / "journal.jsonl"))
    assert len(lines) == 1, lines
    assert lines[0]["line"] == LINE
    assert lines[0]["sent"] is False and lines[0]["verified"] is False
    assert lines[0]["action"]["verb"] == "inspect"
    assert lines[0]["action"]["exit_code"] == 0xC0000005
    assert lines[0]["action"]["exit_text"] == "0xC0000005 (access violation)"
    assert "access violation" in lines[0]["detail"]

    assert "inspect" in SILENT, "undo would stop on a death instead of passing over it"
    assert [entry.verb for entry in entries(lines)] == ["inspect"]


def test_a_death_with_nowhere_to_write_it_is_still_a_death(tmp_path: Path) -> None:
    from drishti.engine.reader_death import record

    assert record("", {"sentence": "died"}) is None
    assert not (tmp_path / "journal.jsonl").exists()


class Store:
    """The element store the session publishes into, as far as this test needs it."""

    def __init__(self) -> None:
        self.payload: dict[str, Any] | None = None
        self.note = ""

    def receive(self, payload: dict[str, Any]) -> None:
        self.payload = payload

    @property
    def count(self) -> int:
        return len((self.payload or {}).get("elements") or [])


def test_a_dead_reader_leaves_the_session_with_an_unread_screen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The plan path and the action path are told the screen was not read.

    `elements_unread` is the flag the product already raises for a read that did not
    happen, and it is what makes the person hear "I could not read the screen" instead of
    "I could not find Save". A death has to arrive there, and it has to publish no table.
    """
    if sys.version_info < (3, 11):
        pytest.skip("the served session needs Python 3.11+ (enum.StrEnum); this box runs an older one")
    from drishti.server.session import Session

    class DeadReader:
        def __init__(self, **kwargs: Any) -> None:
            self.on_death = kwargs.get("on_death")

        def window(self, title_contains: str = "") -> WindowRef:
            return WindowRef(11, "report.docx - Word", (0, 0, 900, 600), True)

        def read(self, root: Any = None, **kwargs: Any) -> list[Any]:
            died = ReaderDied(
                "the element reader process stopped answering while reading the screen "
                "(0xC0000005 (access violation)), so the controls on the screen could not be read "
                "and this step runs without them",
                exit_code=0xC0000005,
                deaths=1,
            )
            if callable(self.on_death):
                self.on_death(died.record(op="read"))
            raise died

    monkeypatch.setattr(seam, "make_reader", lambda **kwargs: DeadReader(**kwargs))

    session = object.__new__(Session)
    session.ws = None
    session.local = True
    session.same_machine = True
    session.platform = "windows"
    session.cfg = SimpleNamespace(runs_dir=str(tmp_path))
    session.displays = {0: SimpleNamespace(display_id=0, width_pt=1000.0, height_pt=800.0, scale=1.0, origin=[0, 0])}
    session.elements = Store()
    frame = SimpleNamespace(width=1000, height=800, jpeg=b"", t=1.0, seq=7, display=0, meta={"windows": 1})
    session.ring = SimpleNamespace(newest=lambda: frame)

    Session.refresh_elements(session)

    assert session.elements_unread is True, "a dead reader was not reported as a screen nobody read"
    assert session.elements.payload is None, "a dead reader published a table it did not have"

    from drishti.engine.journal import records

    lines = list(records(tmp_path / "journal.jsonl"))
    assert len(lines) == 1, lines
    assert lines[0]["action"]["verb"] == "inspect"
    assert lines[0]["action"]["exit_code"] == 0xC0000005


def test_the_read_back_after_typing_asks_the_helper(monkeypatch: pytest.MonkeyPatch) -> None:
    """`focused_value()` with no client of its own is the helper's read, not this process's."""
    from drishti.structure import uia_win

    asked: list[str] = []

    class FakeReader:
        def focused_value(self) -> str | None:
            asked.append("focused_value")
            return "the code 4471"

    monkeypatch.setattr(seam.sys, "platform", "win32")
    monkeypatch.setattr(seam, "_SHARED", FakeReader())
    assert uia_win.focused_value() == "the code 4471"
    assert asked == ["focused_value"]


def test_the_focused_field_is_read_out_of_process(monkeypatch: pytest.MonkeyPatch) -> None:
    """Undo's read of the field the caret is in: asked of the helper on Windows."""
    from drishti.engine import focusfield

    class FakeReader:
        def field(self) -> dict[str, Any]:
            return {"text": "hello", "caret": 5}

        def focused(self) -> int | None:
            return 4242

    monkeypatch.setattr(seam.sys, "platform", "win32")
    monkeypatch.setattr(seam, "_SHARED", FakeReader())
    field = focusfield.read()
    assert field is not None and field.text == "hello" and field.caret == 5
    assert focusfield.focused_control() == 4242


def test_the_cli_turns_itself_into_the_helper(monkeypatch: pytest.MonkeyPatch) -> None:
    """The private flag a frozen build starts its child with, dispatched before argparse.

    A frozen build has no `python -m`, so the child is the same executable with this flag;
    `cli.main` has to answer it before it parses a command line that does not contain one.
    """
    if sys.version_info < (3, 11):
        pytest.skip("the command line needs Python 3.11+; this box runs an older one")
    from drishti import cli
    from drishti.structure import win_helper

    called: list[str] = []
    monkeypatch.setattr(win_helper, "main", lambda: called.append("helper") or 7)
    assert cli.main([ELEMENT_HELPER_FLAG]) == 7
    assert called == ["helper"]


def test_closing_a_reader_leaves_no_pump_thread_behind(tmp_path: Path) -> None:
    """`close()` must end the thread that reads the helper's answers, not just the process.

    That thread is a daemon blocked in `readline` until the pipe ends, so a reader that is
    closed while it lives hands the next test a live thread - which is what the dump of run
    50519195143 shows, a `reader_process._pump` thread alive while an unrelated client test
    was in flight. The suite closes the shared helper after every test for that reason
    (tests/conftest.py), and this is the property that makes closing it mean something.
    """
    import threading
    import time

    reader = ProcessReader(argv=child(tmp_path, "answer"))
    reader.read(reader.window())
    assert [t for t in threading.enumerate() if t.name == "element-helper"], "the pump thread never started"
    reader.close()
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        if not [t for t in threading.enumerate() if t.name == "element-helper" and t.is_alive()]:
            return
        time.sleep(0.02)
    raise AssertionError("a pump thread was still running five seconds after close()")


def test_a_dumped_title_is_a_title_and_not_a_bound_method() -> None:
    """`dump_now` hands this reader a title string, and it used to be read as a window.

    `getattr("Notepad", "title", "")` is the bound `str.title` method, so the helper was
    asked for a window whose title contains "<built-in method title of str object ...>",
    found none, and the failure printed that repr. The reader now takes a `str` as the
    title it is, and this pins the argument that actually reaches the helper.
    """
    from drishti.structure.reader_process import ProcessReader

    asked: dict[str, object] = {}

    class Recorder(ProcessReader):
        def __init__(self) -> None:  # no process, no socket
            pass

        def _ask(self, action: str, **fields: object) -> dict[str, object]:
            asked["action"] = action
            asked.update(fields)
            return {"elements": [], "seq": 0, "frame": None}

    Recorder().dump("/tmp/does-not-matter.json", "Notepad")

    assert asked["action"] == "dump"
    assert asked["title"] == "Notepad", "a title string must reach the helper as a title"
    assert "built-in method" not in str(asked["title"])
