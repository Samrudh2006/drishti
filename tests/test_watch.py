"""The watch rule: what counts as appeared, and what is only a flicker.

Every test here runs against a scripted desktop and a clock the test moves, so the rule
is exercised at whatever speed the test wants and on whatever machine CI uses. The one
thing that cannot be proved this way is a real screen, and that is what
`tests/test_live_watch_and_handoff_windows.py` is for.
"""

from __future__ import annotations

import ast
import time
from pathlib import Path

from drishti.engine import watch as watch_module
from drishti.engine.watch import (
    Ending,
    Files,
    FolderDesk,
    Phrase,
    Sight,
    Watch,
    Window,
    holds,
    matches,
    tokens,
)


class Clock:
    """A clock that only moves when the watch waits."""

    def __init__(self) -> None:
        self.now = 0.0
        self.waits: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.waits.append(seconds)
        self.now += max(0.0, seconds)


class ScriptedDesk:
    """A desktop that answers from a list of readings, repeating the last one."""

    def __init__(self, clock: Clock, states: list[dict], *, raises: int = 0) -> None:
        self.clock = clock
        self.states = list(states)
        self.raises = raises
        self.reads = 0
        self.asked: list[object] = []

    def sight(self, condition) -> Sight:
        self.reads += 1
        self.asked.append(condition)
        if self.raises:
            self.raises -= 1
            raise RuntimeError("the accessibility walk failed")
        state = self.states[0] if len(self.states) == 1 else self.states.pop(0)
        return Sight(
            at=self.clock(),
            windows=tuple(state.get("windows", ())),
            text=tuple(state.get("text", ())),
            files=tuple(state.get("files", ())),
        )


def run(desk: ScriptedDesk, clock: Clock, condition, **kwargs) -> tuple[Ending, list[str]]:
    said: list[str] = []
    watcher = Watch(
        condition,
        desk,
        notify=said.append,
        clock=clock,
        sleep=clock.sleep,
        **kwargs,
    )
    return watcher.run(), said


# ------------------------------------------------------------------- the matching
def test_a_phrase_matches_whole_words_and_never_part_of_one() -> None:
    assert matches("error", "Error: connection refused")
    assert matches("connection refused", "Error: connection refused.")
    assert not matches("error", "errors everywhere")
    assert not matches("error", "a terror of a sentence")
    assert not matches("done", "undone")
    assert not matches("file done", "the file is done")


def test_a_phrase_matches_telugu_and_mixed_text() -> None:
    assert tokens("పూర్తయింది") == ("పూర్తయింది",)
    assert matches("పూర్తయింది", "డౌన్లోడ్ పూర్తయింది")
    assert matches("download complete", "Download complete: 4 files")


def test_a_window_title_is_matched_the_same_way() -> None:
    sight = Sight(at=0.0, windows=("Untitled - Notepad", "Downloads"))
    assert holds(Window("notepad"), sight)
    assert not holds(Window("notepads"), sight)


# ------------------------------------------------------------------ the rule
def test_a_phrase_that_stays_fires_once() -> None:
    clock = Clock()
    desk = ScriptedDesk(
        clock,
        [{"windows": ("Chrome",), "text": ("loading",)}, {"windows": ("Chrome",), "text": ("Download complete",)}],
    )
    ending, said = run(desk, clock, Phrase("download complete", window="Chrome"))
    assert ending.kind == "fired"
    assert ending.sightings == 1
    assert len(said) == 1
    assert "download complete" in said[0]
    # The confirmation rule spent one sample on the sighting before speaking.
    assert ending.samples >= 3


def test_a_phrase_already_on_screen_is_not_something_that_appeared() -> None:
    clock = Clock()
    desk = ScriptedDesk(clock, [{"windows": ("Chrome",), "text": ("Download complete",)}])
    ending, said = run(desk, clock, Phrase("download complete", window="Chrome"))
    assert ending.kind == "already"
    assert ending.sightings == 0
    assert said and "already there" in said[0]


def test_a_sighting_that_comes_and_goes_is_counted_and_not_spoken() -> None:
    clock = Clock()
    desk = ScriptedDesk(
        clock,
        [
            {"windows": ("Chrome",), "text": ("loading",)},
            {"windows": ("Chrome",), "text": ("done",)},
            {"windows": ("Chrome",), "text": ("loading",)},
            {"windows": ("Chrome",), "text": ("done",)},
            {"windows": ("Chrome",), "text": ("done",)},
        ],
    )
    ending, said = run(desk, clock, Phrase("done", window="Chrome"))
    assert ending.kind == "fired"
    assert ending.transients == 1
    assert len(said) == 1


def test_a_watch_that_never_sees_it_ends_with_the_time_and_says_so() -> None:
    clock = Clock()
    desk = ScriptedDesk(clock, [{"windows": ("Chrome",), "text": ("loading",)}])
    ending, said = run(desk, clock, Phrase("download complete", window="Chrome"), timeout_s=10.0)
    assert ending.kind == "timeout"
    assert said == []
    assert "did not appear" in ending.sentence
    assert "10s" in ending.sentence


def test_a_named_window_that_closes_ends_the_watch_instead_of_waiting_out_the_clock() -> None:
    clock = Clock()
    desk = ScriptedDesk(
        clock,
        [
            {"windows": ("Notepad", "Chrome")},
            {"windows": ("Chrome",)},
            {"windows": ("Chrome",)},
        ],
    )
    ending, _ = run(desk, clock, Phrase("saved", window="Notepad"), timeout_s=600.0)
    assert ending.kind == "gone"
    assert "closed" in ending.sentence


def test_one_failed_read_is_not_a_dead_screen_but_three_are() -> None:
    clock = Clock()
    desk = ScriptedDesk(clock, [{"windows": ("Chrome",)}, {"windows": ("Chrome",)}], raises=1)
    ending, _ = run(desk, clock, Window("Firefox"), timeout_s=6.0)
    assert ending.kind == "timeout"

    clock = Clock()
    dead = ScriptedDesk(clock, [{"windows": ()}], raises=99)
    ending, _ = run(dead, clock, Window("Firefox"), timeout_s=600.0)
    assert ending.kind == "unreadable"
    assert "could not read the screen" in ending.sentence


def test_a_file_that_is_still_growing_has_not_arrived() -> None:
    clock = Clock()
    desk = ScriptedDesk(
        clock,
        [
            {"files": ()},
            {"files": (("report.csv.part", 0),)},
            {"files": (("report.csv.part", 900),)},
            {"files": (("report.csv.part", 1800),)},
            {"files": (("report.csv.part", 1800),)},
            {"files": (("report.csv.part", 1800),)},
        ],
    )
    ending, said = run(desk, clock, Files(folder="/downloads", words="report"))
    assert ending.kind == "fired"
    # Two samples saw it growing, so nothing was said until the size stopped moving.
    assert ending.transients >= 2
    assert len(said) == 1


def test_a_real_folder_fires_for_a_file_that_appears(tmp_path: Path) -> None:
    condition = Files(folder=str(tmp_path), words="report")
    watcher = Watch(
        condition, FolderDesk(tmp_path), notify=lambda _s: None, interval_s=0.01, confirm_s=0.0, timeout_s=3.0
    )
    watcher.start()
    time.sleep(0.05)
    (tmp_path / "report.csv").write_text("a,b\n", encoding="utf-8")
    ending = watcher.join(5.0)
    assert ending is not None and ending.kind == "fired"


def test_stop_returns_at_once_rather_than_at_the_end_of_the_interval() -> None:
    clock = Clock()
    desk = ScriptedDesk(clock, [{"windows": ("Chrome",)}])
    watcher = Watch(Window("Firefox"), desk, interval_s=30.0, timeout_s=600.0)
    watcher.start()
    time.sleep(0.05)
    watcher.stop()
    ending = watcher.join(2.0)
    assert ending is not None and ending.kind == "stopped"
    assert "stopped watching" in ending.sentence


def test_a_repeat_watch_speaks_for_each_appearance() -> None:
    clock = Clock()
    desk = ScriptedDesk(
        clock,
        [
            {"windows": ("Chrome",), "text": ("idle",)},
            {"windows": ("Chrome",), "text": ("done",)},
            {"windows": ("Chrome",), "text": ("done",)},
            {"windows": ("Chrome",), "text": ("idle",)},
            {"windows": ("Chrome",), "text": ("done",)},
            {"windows": ("Chrome",), "text": ("done",)},
        ],
    )
    ending, said = run(desk, clock, Phrase("done", window="Chrome"), repeat=True, timeout_s=20.0)
    assert ending.kind == "timeout"
    assert ending.sightings == 2
    assert len(said) == 2


def test_a_notification_that_fails_does_not_end_the_watch() -> None:
    clock = Clock()
    desk = ScriptedDesk(
        clock, [{"windows": ("Chrome",), "text": ("idle",)}, {"windows": ("Chrome",), "text": ("done",)}]
    )

    def explode(_sentence: str) -> None:
        raise RuntimeError("the pill is not there")

    watcher = Watch(Phrase("done", window="Chrome"), desk, notify=explode, clock=clock, sleep=clock.sleep)
    ending = watcher.run()
    assert ending.kind == "fired"
    assert watcher.notification_failures == 1


# ------------------------------------------------------------- the property that matters
def test_a_watch_only_ever_looks() -> None:
    """The module may read a desktop. It may not touch one.

    The person asked for a watch that does not take the screen away from them, and the
    way that stays true is structural: no input backend, no pointer, no activation, no
    keystroke, nothing that could move the caret they are typing at. Checked on the
    module's own imports rather than on a promise in a docstring.
    """
    source = Path(watch_module.__file__).read_text(encoding="utf-8")
    imported: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
        elif isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
    forbidden = {
        name for name in imported if name.startswith(("drishti.act", "drishti.client.win_input", "drishti.actor"))
    }
    assert forbidden == set()
    assert not any(name in source for name in ("SendInput", "SetForegroundWindow", "SetCursorPos", "keybd_event"))


def test_a_busy_desktop_gives_the_last_sight_with_its_own_time() -> None:
    """The watch does not block on a read that has a deadline of its own.

    Two threads inside user32 at once is what crashed the Windows runner, so the watch
    takes the same desktop lock the reader does. It takes it with a short bounded wait:
    if the desktop is busy it answers with the last sight it had, stamped with the time
    that sight was taken, so the age is visible rather than hidden.
    """
    import time

    from drishti.engine.watch import Phrase, WindowsDesk
    from drishti.structure.desktop_lock import DESKTOP

    desk = WindowsDesk(wait_s=0.05)
    first = desk.sight(Phrase("anything"))
    DESKTOP.acquire()
    try:
        started = time.monotonic()
        again = desk.sight(Phrase("anything"))
        waited = time.monotonic() - started
    finally:
        DESKTOP.release()
    assert waited < 0.5, f"the watch waited {waited:.2f}s for a busy desktop"
    assert again.at == first.at, "a stale sight was stamped as a current one"


def test_a_desktop_never_read_is_not_stamped_now() -> None:
    """A sight that was never taken says so, rather than pretending to be current."""
    from drishti.engine.watch import Phrase, WindowsDesk
    from drishti.structure.desktop_lock import DESKTOP

    desk = WindowsDesk(wait_s=0.05)
    DESKTOP.acquire()
    try:
        assert desk.sight(Phrase("anything")).at == 0.0
    finally:
        DESKTOP.release()
