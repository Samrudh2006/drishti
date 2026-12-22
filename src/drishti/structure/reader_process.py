"""The element reader's parent half: it asks a helper process and never touches a window.

`win_helper.py` says why the walk moved out of this process. This is the side the brain
and the client hold: the same two questions the in-process reader answered - which window
is in front, and what is in it - asked over a pipe, answered with the same `Element`
list, so nothing downstream knows the walk is somewhere else.

Four rules, each of them a way this stays honest:

* A helper is started when it is first asked something, not at import: a session that
  never reads a screen never pays for a process.
* A helper that dies is restarted, and a helper that keeps dying is not: after
  `MAX_DEATHS` deaths in a row with no successful read between them, no new process is
  started for `COOLDOWN_S`, and every read in that window raises with the reason and the
  length of the window. A fault loop costs three processes and then stops.
* A dead helper is never an empty screen. `read` raises `ReaderDied`; it does not return
  `[]`. The product already tells an empty table from a read that did not happen, and a
  reader that swallowed this would break exactly that distinction.
* A read that does not answer is killed, not abandoned. The helper is a process, so the
  wedged call inside it goes with it, and the next read gets a fresh one instead of
  queueing behind a call that may never return.

The death carries what a person reading the log needs: the raw exit code, the same code
in hex with the fault named when it is one, how many deaths in a row, and one sentence
saying what the failure means for the step.
"""

from __future__ import annotations

import json
import queue
import subprocess
import sys
import threading
import time

from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, NoReturn, Sequence

from .elements import Element, tree_from_json
from .uia_win import UiaTimeout, UiaUnavailable

# How long a death gets to be recorded after a timeout, before the timeout is the answer.
# The child can be reaped between the timeout and the check, and the pump can be a few
# milliseconds behind it; on a loaded runner that gap made a death read as a slow window.
DEATH_GRACE_S = 0.5

__all__ = [
    "COOLDOWN_S",
    "ELEMENT_HELPER_FLAG",
    "MAX_DEATHS",
    "ProcessReader",
    "ReaderDied",
    "READ_TIMEOUT_S",
    "WindowRef",
    "exit_text",
    "helper_argv",
    "helper_log_path",
]

# The private flag that turns a frozen executable into the helper. It is the same name
# `win_helper.FLAG` carries; it is repeated here so importing this module does not import
# the helper's own imports, and a test checks the two are one string.
ELEMENT_HELPER_FLAG = "--drishti-elements"
VERSION = 1

# Long enough for a walk of a real window on a busy machine, short enough that a person
# waiting for a task is not left waiting on a provider that will never answer.
READ_TIMEOUT_S = 3.0

# Three deaths in a row, then a minute of not trying. A fault loop costs three processes
# and stops; a provider that recovers is believed again without restarting the product.
MAX_DEATHS = 3
COOLDOWN_S = 60.0

# How long a helper gets to leave on its own before it is killed.
STOP_GRACE_S = 2.0

# Extra time the first request gets. Starting a helper pays for an interpreter and, on
# Windows, for UI Automation's own import; charging that to the read's deadline would turn
# a slow first read on a cold machine into a timeout and a minute of not trying.
STARTUP_GRACE_S = 5.0

# The exit codes a native fault leaves behind, so the log says "access violation" rather
# than a number a reader has to look up.
FAULTS = {
    0xC0000005: "access violation",
    0xC000001D: "illegal instruction",
    0xC0000096: "privileged instruction",
    0xC00000FD: "stack overflow",
    0xC0000409: "stack buffer overrun",
    0xC000013A: "control-C",
    0x80000003: "breakpoint",
}


def helper_argv() -> list[str]:
    """How to start the helper: a module from source, a private flag when frozen.

    A frozen build has no `python -m` to run, and `sys.executable` is the bundle itself,
    so the child is the same file the person downloaded - the shape
    `packaging/bundle_entry.py` already uses to start the brain it carries.
    """
    if getattr(sys, "frozen", False):
        return [sys.executable, ELEMENT_HELPER_FLAG]
    return [sys.executable, "-m", "drishti.structure.win_helper"]


def exit_text(code: int | None) -> str:
    """An exit code as a person reads it: the number, and the fault when it is one."""
    if code is None:
        return "an exit code that could not be read"
    if code < 0:
        return f"killed by signal {-code}"
    if code >= 0x80000000:
        named = FAULTS.get(code)
        return f"0x{code:08X} ({named})" if named else f"0x{code:08X}"
    return str(code)


def helper_log_path() -> Path:
    """Where a helper's stderr goes: the dump of a native fault, kept on disk.

    A crash's faulthandler output is the only evidence of what the fault was, and a
    packaged build has no console to lose it to. It sits beside the rest of Drishti's own
    files, one file per install, appended to across runs.
    """
    from ..config import ensure_config_dir
    from ..private_dir import ensure_private

    folder = ensure_config_dir()
    try:
        ensure_private(folder)
    except OSError:
        pass
    return folder / "element-helper.log"


@dataclass(frozen=True)
class WindowRef:
    """A window named by its handle, as the helper reported it.

    The in-process reader handed back a UI Automation control; a control cannot cross a
    process boundary, and it should not: everything the callers do with the window is ask
    for its handle. `NativeWindowHandle` is spelled the way `session._window_key` and
    `UiaReader._cached_root` read it, so the cache key is the same string it was.
    """

    hwnd: int
    title: str
    rect: tuple[int, int, int, int] = (0, 0, 0, 0)
    foreground: bool = False

    @property
    def NativeWindowHandle(self) -> int:
        return self.hwnd


class ReaderDied(RuntimeError):
    """The element reader's process died, and the screen could not be read.

    Carries the exit code so a caller can log or record it, and says in one sentence what
    the failure means for the step rather than only what happened to a process.
    """

    def __init__(self, message: str, *, exit_code: int | None = None, deaths: int = 0, cooldown_s: float = 0.0) -> None:
        super().__init__(message)
        self.exit_code = exit_code
        self.deaths = deaths
        self.cooldown_s = cooldown_s

    def record(self, *, op: str) -> dict[str, Any]:
        """The death as a record a journal line or a log can be written from."""
        return {
            "sentence": str(self),
            "op": op,
            "exit_code": self.exit_code,
            "exit_text": exit_text(self.exit_code),
            "deaths": self.deaths,
            "cooldown_s": self.cooldown_s,
        }


class ProcessReader:
    """A reader whose walk happens in another process, asked over a pipe.

    `spawn` and `clock` are injectable so a test can watch the process handling without a
    Windows desktop, and `argv` so a test can point the same transport at a scripted
    child that speaks the protocol and dies on purpose.
    """

    def __init__(
        self,
        *,
        argv: Sequence[str] | None = None,
        timeout_s: float = READ_TIMEOUT_S,
        log_path: Path | str | None = None,
        on_death: Callable[[dict[str, Any]], None] | None = None,
        spawn: Callable[..., Any] | None = None,
        clock: Callable[[], float] = time.monotonic,
        max_deaths: int = MAX_DEATHS,
        cooldown_s: float = COOLDOWN_S,
    ) -> None:
        self.argv = list(argv) if argv else None
        self.timeout_s = float(timeout_s)
        self.log_path = Path(log_path) if log_path else None
        self.on_death = on_death
        self._spawn = spawn or subprocess.Popen
        self._clock = clock
        self.max_deaths = max(1, int(max_deaths))
        self.cooldown_s = float(cooldown_s)
        self._lock = threading.RLock()
        self._process: Any = None
        self._pump_thread: threading.Thread | None = None
        self._answers: queue.Queue[bytes | None] = queue.Queue()
        self._log: Any = None
        self._death_times: list[float] = []
        self._exhausted_until = 0.0
        self._degraded_until = 0.0
        # What the last answer said, in the names the in-process reader used, so a caller
        # that logged `reader.skipped` still logs a number.
        self.skipped = 0
        self.errors = 0
        # How many of the elements it returned carry no words at all. The helper has always
        # answered this and the parent used to drop it, so a session on Windows could not
        # report the one thing a window whose toolkit publishes no names needs said.
        self.unnamed = 0
        self.cached_read = False
        self.timed_out = False
        self.starts = 0

    # -- what a caller asks ------------------------------------------------

    def degraded(self) -> bool:
        """Whether asking again now would only cost the same wait or the same fault."""
        with self._lock:
            now = self._clock()
            return now < self._exhausted_until or now < self._degraded_until

    def windows(self) -> list[WindowRef]:
        """Every window a person could be looking at, in the order Windows lists them."""
        answer = self._ask("windows")
        found: list[WindowRef] = []
        for raw in answer.get("windows") or []:
            if not isinstance(raw, dict):
                continue
            found.append(
                WindowRef(
                    hwnd=int(raw.get("hwnd") or 0),
                    title=str(raw.get("title") or ""),
                    rect=_rect_of(raw.get("rect")),
                    foreground=bool(raw.get("foreground")),
                )
            )
        return found

    def window(self, title_contains: str = "") -> WindowRef:
        """The window to read: the one in front, or the first whose title matches.

        The same rule the in-process reader applied, answered by the helper because the
        window list is the same call that faulted: the parent does not enumerate.
        """
        found = self.windows()
        if title_contains:
            for window in found:
                if title_contains.lower() in window.title.lower():
                    return window
            raise UiaUnavailable(f"no window title contains {title_contains!r}")
        for window in found:
            if window.foreground:
                return window
        if found:
            return found[0]
        raise UiaUnavailable("no window is in front")

    def read(
        self,
        root: Any = None,
        *,
        max_depth: int | None = None,
        max_elements: int | None = None,
    ) -> list[Element]:
        """The window's elements. Raises when the read did not happen; never returns []."""
        fields: dict[str, Any] = {"hwnd": int(getattr(root, "hwnd", 0) or 0)}
        if max_depth:
            fields["max_depth"] = int(max_depth)
        if max_elements:
            fields["max_elements"] = int(max_elements)
        answer = self._ask("read", **fields)
        self.skipped = int(answer.get("skipped") or 0)
        self.errors = int(answer.get("errors") or 0)
        self.unnamed = int(answer.get("unnamed") or 0)
        self.cached_read = bool(answer.get("cached"))
        return tree_from_json(answer)

    def dump(self, path: str, root: Any = None) -> dict[str, Any]:
        """Read a window and write it as JSON, the way `UiaReader.dump` did.

        `root` is a window this reader returned, or the text of a title to match. The two
        callers differ: `reader.dump_now` has a title string and the window object is a
        round trip away, so a plain `str` here means "the title contains this".

        A `str` used to be read with `getattr(root, "title", "")`, and on a string that
        attribute is the bound `str.title` method. So the helper was asked for a window
        whose title contains "<built-in method title of str object at 0x...>", found none,
        and the error printed that repr instead of saying the argument was wrong. A value
        that is the right shape and the wrong thing, reported as a value.
        """
        title = root if isinstance(root, str) else str(getattr(root, "title", "") or "")
        return self._ask("dump", path=str(path), title=title)

    def field(self) -> dict[str, Any] | None:
        """The focused field's text and caret, or None when nothing here can read one."""
        answer = self._ask("field")
        field = answer.get("field")
        return dict(field) if isinstance(field, dict) else None

    def focused(self) -> int | None:
        """The focused control's handle, or None when there is nothing to name."""
        answer = self._ask("focused")
        hwnd = answer.get("hwnd")
        return int(hwnd) if hwnd else None

    def invoke(self, name: str, title_contains: str = "") -> tuple[bool, str]:
        """Ask the named control to press itself, through the helper that can reach it.

        The call lives in the helper for the same reason the walk does: a provider that
        faults takes a process down, and this one must survive it.
        """
        answer = self._ask("invoke", name=str(name), title=str(title_contains))
        return bool(answer.get("invoked")), str(answer.get("why") or "")

    def invoke_at(self, x: int, y: int) -> tuple[bool, str]:
        """Ask the control under a screen point to press itself.

        The point is where the line's own box centre was, so the control this reaches is
        the one the table measured, in whichever window is really there - no name to
        match and no foreground window assumed.
        """
        answer = self._ask("invoke_at", x=int(x), y=int(y))
        return bool(answer.get("invoked")), str(answer.get("why") or "")

    def focused_value(self) -> str | None:
        """What the focused control holds, or None when it cannot say."""
        answer = self._ask("focused_value")
        value = answer.get("value")
        return value if isinstance(value, str) else None

    def ping(self) -> dict[str, Any]:
        """That the helper is up, and what it set before reading anything."""
        return self._ask("ping")

    # -- the process -------------------------------------------------------

    def close(self) -> None:
        """Stop the helper. Idempotent, and never raises."""
        with self._lock:
            process = self._process
            if process is not None:
                with suppress(Exception):
                    if process.stdin is not None:
                        process.stdin.write(b'{"op":"stop"}\n')
                        process.stdin.close()
                self._retire(process, wait_first=True)
            else:
                self._join_pump()
            log, self._log = self._log, None
            if log is not None:
                with suppress(Exception):
                    log.close()

    def _ask(self, op: str, **fields: Any) -> dict[str, Any]:
        with self._lock:
            now = self._clock()
            if now < self._exhausted_until:
                raise ReaderDied(self._exhausted_sentence(), deaths=len(self._death_times), cooldown_s=self.cooldown_s)
            if now < self._degraded_until:
                raise UiaTimeout(
                    f"the element reader is not being asked again for {self._degraded_until - now:.0f}s: "
                    "its last read did not answer"
                )
            started_before = self.starts
            deaths_before = len(self._death_times)
            process, answers = self._ensure(op)
            deadline = self.timeout_s + (STARTUP_GRACE_S if self.starts != started_before else 0.0)
            payload = json.dumps({"op": op, "v": VERSION, **fields}).encode("utf-8") + b"\n"
            try:
                stdin = process.stdin
                if stdin is None:
                    raise BrokenPipeError("the element reader has no pipe to write to")
                stdin.write(payload)
                stdin.flush()
            except (BrokenPipeError, OSError):
                self._died(process, op, "stopped taking requests")
            try:
                raw = answers.get(timeout=deadline)
            except queue.Empty:
                # A helper that died while this answer was pending is a death, not a window
                # that stayed silent. The pump records the death and the answer queue stays
                # empty, so on a loaded machine the timeout won the race and a dead helper
                # was reported as "the window did not answer within 3.00s" - the one
                # distinction this module exists to make, lost. Asked before the timeout is
                # reported, and never after a successful answer, so a slow window is still
                # a slow window.
                if not (process.poll() is not None or len(self._death_times) > deaths_before):
                    # The child can be reaped between the timeout and this check, and the
                    # pump can be a few milliseconds behind it: on a loaded runner that
                    # gap made a death read as a slow window (test_a_helper_that_dies_is_a
                    # _death_and_not_an_empty_screen, linux (3.13) of run 76a7d2a0). A
                    # death is asked for again over a bounded grace before the timeout is
                    # the answer, and the grace is short enough that a slow window is still
                    # reported as slow.
                    grace_end = time.monotonic() + DEATH_GRACE_S
                    while time.monotonic() < grace_end:
                        if process.poll() is not None or len(self._death_times) > deaths_before:
                            break
                        time.sleep(0.01)
                if process.poll() is not None or len(self._death_times) > deaths_before:
                    self._died(process, op, "stopped answering")
                self._retire(process)
                self.timed_out = True
                self._degraded_until = self._clock() + self.cooldown_s
                raise UiaTimeout(f"the window did not answer within {self.timeout_s:.2f}s") from None
            if raw is None:
                self._died(process, op, "stopped answering")
            try:
                answer = json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                raise RuntimeError(
                    f"the element reader answered something that is not a table: {raw[:120]!r}"
                ) from None
            if not isinstance(answer, dict):
                raise RuntimeError("the element reader answered something that is not a table")
            if answer.get("ok"):
                return answer
            kind = str(answer.get("kind") or "")
            message = str(answer.get("message") or f"the element reader refused {op}")
            if kind == "timeout":
                raise UiaTimeout(message)
            if kind == "unavailable":
                raise UiaUnavailable(message)
            raise RuntimeError(message)

    def _ensure(self, op: str) -> tuple[Any, queue.Queue[bytes | None]]:
        """The live helper, starting one if there is none.

        A process that died while nothing was being asked of it is a death too: it is
        counted, recorded and announced exactly like one that died mid-read, because the
        next read would otherwise be handed a process that is already gone.
        """
        if self._process is not None:
            code = self._process.poll()
            if code is None:
                return self._process, self._answers
            self._died(self._process, op, "died while nothing was being asked of it")
        if self._pump_thread is not None and self._pump_thread.is_alive():
            raise UiaUnavailable("the previous element reader has not released its pipe")
        argv = self.argv or helper_argv()
        self._process = self._spawn(
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self._stderr(),
            close_fds=True,
        )
        self.starts += 1
        self._answers = queue.Queue()
        pump = threading.Thread(
            target=self._pump, args=(self._process, self._answers), name="element-helper", daemon=True
        )
        try:
            pump.start()
        except BaseException:
            process = self._process
            self._retire(process)
            with suppress(Exception):
                if process.stdout is not None:
                    process.stdout.close()
            raise
        self._pump_thread = pump
        return self._process, self._answers

    def _stderr(self) -> Any:
        """Where the helper's own words go: a file, so a fault's dump outlives the run."""
        if self.log_path is None:
            return subprocess.DEVNULL
        if self._log is None:
            try:
                self.log_path.parent.mkdir(parents=True, exist_ok=True)
                self._log = open(self.log_path, "ab")
            except OSError:
                return subprocess.DEVNULL
        return self._log

    @staticmethod
    def _pump(process: Any, answers: queue.Queue[bytes | None]) -> None:
        """One pipe owner per helper; close the read end before reporting EOF."""
        try:
            if process.stdout is not None:
                with process.stdout as stdout:
                    while line := stdout.readline():
                        answers.put(line)
        except (OSError, ValueError):
            pass
        finally:
            answers.put(None)

    def _join_pump(self) -> None:
        pump = self._pump_thread
        if pump is not None:
            pump.join(timeout=STOP_GRACE_S)
            if not pump.is_alive():
                self._pump_thread = None

    def _retire(self, process: Any, *, wait_first: bool = False) -> int | None:
        """Reap the child, then join the pump after its pipe writer is gone."""
        self._process = None
        self._answers = queue.Queue()
        code: int | None = process.poll()
        if wait_first and code is None:
            with suppress(Exception):
                code = process.wait(timeout=STOP_GRACE_S)
        if code is None:
            with suppress(Exception):
                process.kill()
            with suppress(Exception):
                code = process.wait(timeout=STOP_GRACE_S)
        with suppress(Exception):
            if process.stdin is not None:
                process.stdin.close()
        self._join_pump()
        return code

    def _died(self, process: Any, op: str, reason: str) -> NoReturn:
        """Count the death, announce it, and raise with what it means for the step."""
        code = self._retire(process, wait_first=True)
        now = self._clock()
        # Deaths inside the window, not deaths in a row: a helper that dies once a day is
        # not a fault loop, and one that dies three times in a minute is - whatever the
        # requests in between happened to answer.
        self._death_times = [at for at in self._death_times if now - at < self.cooldown_s]
        self._death_times.append(now)
        deaths = len(self._death_times)
        stopping = deaths >= self.max_deaths
        if stopping:
            self._exhausted_until = now + self.cooldown_s
            sentence = (
                f"the element reader process has died {deaths} times in the last {self.cooldown_s:.0f}s "
                f"and is not being started again for the next {self.cooldown_s:.0f}s, so the controls on "
                "the screen cannot be read and this step runs without them"
            )
        else:
            sentence = (
                f"the element reader process {reason} while reading the screen "
                f"({exit_text(code)}), so the controls on the screen could not be read and "
                "this step runs without them"
            )
        died = ReaderDied(sentence, exit_code=code, deaths=deaths, cooldown_s=self.cooldown_s if stopping else 0.0)
        if self.on_death is not None:
            try:
                self.on_death(died.record(op=op))
            except Exception:
                # A log that cannot be written is not a reason to lose the sentence that
                # says the screen could not be read.
                pass
        raise died

    def _exhausted_sentence(self) -> str:
        return (
            f"the element reader process has died {len(self._death_times)} times in the last "
            f"{self.cooldown_s:.0f}s and is not being started again for the next "
            f"{max(0.0, self._exhausted_until - self._clock()):.0f}s, so the controls on the screen "
            "cannot be read and this step runs without them"
        )


def _rect_of(raw: Any) -> tuple[int, int, int, int]:
    """A rectangle as the helper sends it: four numbers, or nothing."""
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        return (0, 0, 0, 0)
    try:
        left, top, width, height = (int(value) for value in raw)
    except (TypeError, ValueError):
        return (0, 0, 0, 0)
    return (left, top, width, height)
