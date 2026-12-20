"""Watching the screen for one thing to appear, and saying so once it has.

The person's sentence is "tell me when this appears on screen". Not a clock: a clock
schedule fires whether or not anything happened, and the thing they are waiting for is
a condition on the screen, not a time. So this module watches a condition:

* a **phrase** in the text a window reports (a word, a status line, an error),
* a **window** whose title matches opening,
* a **file** appearing in a folder, which is what "the download finished" means when
  the download is a file rather than a line on screen.

Three decisions, and each one is the reason this is not a `while` loop in the CLI:

**A match is confirmed, not taken on first sight.** A watch that fires on a false
positive is worse than one that misses: it interrupts the person for nothing, and the
next time it speaks they believe it less. So a sighting has to persist. A phrase is
confirmed when it is read in two independent samples at least `confirm_s` apart, and
when it was not there in the sample before the first of them. A tooltip, a list that is
half drawn, a row scrolling past, a frame of a video all come and go inside that window
and none of them is confirmed. A real status line stays until somebody reads it.

**Something that was already there is not something that appeared.** The first sample
is a baseline. A condition that holds in it is reported once as already there and the
watch ends: firing for it would tell the person about the state they were already
looking at when they asked.

**A file that is still growing has not finished.** The download case is the one where
"appeared" and "arrived" are different facts: a `.part` file appears at byte zero and
is complete minutes later. So a file's size is read with it, and a file whose size
changed between two samples is still arriving and is not a match yet.

What this watches, and what it cannot: the text is what the window reports through
accessibility (UI Automation on Windows), plus the window titles. Text that exists only
as pixels - a drawing on a canvas, a video frame, a scanned page, a PDF rendered by an
app that reports nothing - is not readable this way, and this module does not pretend
otherwise: there is no OCR in this build, and adding one would be a new dependency and
a promise about accuracy that a watch cannot keep. A phrase in such a window is a miss,
and a miss is what the ending says.

What it never does: take the screen. Every read here is passive - window titles, an
accessibility walk, a folder listing. Nothing in this module imports the input backend,
posts a key, moves the pointer or activates a window, and the confirmation arrives
through the caller's `notify`, which is the same channel the rest of the product speaks
on. The test that matters for this is the one that asserts the desk it was given was
only ever asked to look.

Stopping is a state, not an exception: `stop()` sets an event the sampling wait is
sitting on, so a stop returns in milliseconds rather than at the end of the interval,
and `run()` answers with the ending that says which of the ways it ended.
"""

from __future__ import annotations

import os
import threading
import unicodedata
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol, Sequence, Union

__all__ = [
    "Already",
    "Condition",
    "Confirmed",
    "Ending",
    "Files",
    "FolderDesk",
    "Phrase",
    "Sight",
    "Watch",
    "Window",
    "holds",
    "matches",
    "tokens",
]

# How often the screen is read, and how long a sighting has to last to be confirmed.
# Two seconds is the product's own response window (the loop's `app_response_timeout_s`)
# and it is the interval a person's eye uses for "it is still there".
INTERVAL_S = 2.0
CONFIRM_S = 2.0
# How many failed reads in a row end the watch. One failed accessibility walk is
# ordinary while an app is busy; three in a row is a screen nothing can read.
MAX_FAILURES = 3
# How many samples a named window has to be missing before the watch says it closed.
GONE_AFTER = 2
# The most text lines one sample keeps from a window. A window with more controls than
# this is read from the top, which is where a status line or an error usually is.
MAX_LINES = 600


# ------------------------------------------------------------------ the condition
@dataclass(frozen=True)
class Phrase:
    """A word or phrase, in the text of one window or of the window in front."""

    words: str
    window: str = ""

    def sentence(self) -> str:
        where = f"in {self.window}" if self.window else "on screen"
        return f'"{self.words}" {where}'


@dataclass(frozen=True)
class Window:
    """A window whose title carries these words, opening."""

    words: str

    def sentence(self) -> str:
        return f'a window titled "{self.words}"'


@dataclass(frozen=True)
class Files:
    """A file whose name carries these words, arriving in this folder.

    `words` empty means any new file. A name is matched the same way a phrase is, on
    whole words, so "report" does not match "reporter.txt".
    """

    folder: str
    words: str = ""

    def sentence(self) -> str:
        named = f' whose name has "{self.words}"' if self.words else ""
        return f"a new file{named} in {self.folder}"


Condition = Union[Phrase, Window, Files]


# ------------------------------------------------------------------- the reading
@dataclass(frozen=True)
class Sight:
    """What one read of the desktop found.

    `windows` is front to back, which is the order Windows lists them in and the only
    order that says which one the person is looking at. `text` is the accessible text
    of the window the condition names, or of the window in front when it names none.
    `files` carries a size with every name, because a file that is still being written
    is not a file that arrived.
    """

    at: float = 0.0
    windows: tuple[str, ...] = ()
    text: tuple[str, ...] = ()
    files: tuple[tuple[str, int], ...] = ()

    @property
    def front(self) -> str:
        return self.windows[0] if self.windows else ""


class Desk(Protocol):
    """What a watch needs from a desktop: one read, and nothing else."""

    def sight(self, condition: Condition) -> Sight: ...


# ------------------------------------------------------------------- the matching
def tokens(text: str) -> tuple[str, ...]:
    """The words of a line: letters, digits and the marks that belong to them.

    A word is a run of characters in the Unicode letters, numbers and marks categories,
    case folded. Marks are in on purpose: Telugu writes its vowels and its conjuncts as
    combining marks, and a rule that stopped at letters would cut "పూర్తయింది" into
    pieces at every vowel sign and never match it. Case folding rather than lowering,
    because "İ" and "i" are the same word to a person.
    """
    words: list[str] = []
    current: list[str] = []
    for character in text.casefold():
        kind = unicodedata.category(character)[0]
        if kind in ("L", "N", "M"):
            current.append(character)
        elif current:
            words.append("".join(current))
            current = []
    if current:
        words.append("".join(current))
    return tuple(words)


def matches(words: str, line: str) -> bool:
    """Whether `words` appears in `line` as whole words, in order, next to each other.

    Whole words, not substrings: "error" must not fire on "errors" or on "terror", and
    "done" must not fire on "undone". Consecutive, not scattered: "the file is done"
    is not "file done". This is the rule the skill lane learned the hard way, and a
    watch has less margin for it than a skill does: a wrong skill does the wrong work,
    a wrong watch interrupts a person who is doing something else.
    """
    wanted = tokens(words)
    if not wanted:
        return False
    have = tokens(line)
    if len(wanted) > len(have):
        return False
    first = wanted[0]
    for index in range(len(have) - len(wanted) + 1):
        if have[index] == first and have[index : index + len(wanted)] == wanted:
            return True
    return False


def holds(condition: Condition, sight: Sight) -> str:
    """Where the condition holds in this sight, as the words to say, or "".

    For a file this answers with the name and leaves "and it has finished arriving" to
    the watch, which is the only side that holds two samples to compare.
    """
    if isinstance(condition, Phrase):
        for line in sight.text:
            if matches(condition.words, line):
                where = sight.front if not condition.window else condition.window
                return f'"{condition.words}" in {where or "a window"}: {line.strip()[:160]}'
        return ""
    if isinstance(condition, Window):
        for title in sight.windows:
            if matches(condition.words, title):
                return f'a window titled "{title}"'
        return ""
    for name, _size in sight.files:
        if not condition.words or matches(condition.words, name):
            return name
    return ""


# --------------------------------------------------------------------- the ending
@dataclass(frozen=True)
class Ending:
    """How a watch ended, in the words the person hears.

    `kind` is one of `fired`, `already`, `stopped`, `timeout`, `gone`, `unreadable`.
    `sightings` counts the confirmed appearances and `transients` the sightings that
    did not survive confirmation, which is the number that says whether the rule was
    doing anything on this screen.
    """

    kind: str
    sentence: str
    sightings: int = 0
    transients: int = 0
    samples: int = 0


@dataclass(frozen=True)
class Already:
    """The condition was true before the watch began, so nothing appeared."""

    where: str


@dataclass(frozen=True)
class Confirmed:
    """One appearance that survived confirmation."""

    where: str
    at: float
    samples: int


# --------------------------------------------------------------------- the watch
class Watch:
    """One condition, one desktop, and the rule that decides when to speak.

    `sleep` and `clock` are injected so the rule can be exercised without waiting: a
    test hands over a clock it moves and a sleep that moves it, and the state machine
    runs at whatever speed the test wants. `notify` is called once per confirmed
    appearance and may raise; a notification that fails is counted and does not end
    the watch, because a screen that showed the thing is still true.
    """

    def __init__(
        self,
        condition: Condition,
        desk: Desk,
        *,
        notify: Callable[[str], None] | None = None,
        watching: Callable[[], None] | None = None,
        interval_s: float = INTERVAL_S,
        confirm_s: float = CONFIRM_S,
        timeout_s: float = 0.0,
        repeat: bool = False,
        max_failures: int = MAX_FAILURES,
        gone_after: int = GONE_AFTER,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Any] | None = None,
    ) -> None:
        self.condition = condition
        self.desk = desk
        self.notify = notify
        # Called once, after the first sample is taken: the moment this is actually
        # watching, as opposed to the moment it was constructed. The command prints its
        # "watching for ..." line here, so that line means what it says - and a check
        # that waits for it is waiting for the watch to have started, rather than
        # guessing how long startup takes on the machine it happens to run on.
        self._watching = watching
        self.interval_s = max(0.0, float(interval_s))
        self.confirm_s = max(0.0, float(confirm_s))
        self.timeout_s = max(0.0, float(timeout_s))
        self.repeat = bool(repeat)
        self.max_failures = max(1, int(max_failures))
        self.gone_after = max(1, int(gone_after))
        self._clock = clock
        self._sleep = sleep if sleep is not None else self._stop_wait
        self._stop = threading.Event()
        self._reason = ""
        self._thread: threading.Thread | None = None
        self._ending: Ending | None = None
        # What the last few samples saw, for the confirmation rule and for the
        # sentence at the end.
        self._previous: Sight | None = None
        # Whether this appearance has already been announced, for a repeating watch.
        self._spoken = False
        self._pending_at: float | None = None
        self._pending_where = ""
        self._missing = 0
        self._failures = 0
        self.samples = 0
        self.sightings = 0
        self.transients = 0
        self.notification_failures = 0

    # -- lifecycle ---------------------------------------------------------

    def start(self) -> "Watch":
        """Run the watch on its own thread, so a caller keeps its own."""
        if self._thread is None:
            self._thread = threading.Thread(target=self._run_quietly, name="drishti-watch", daemon=True)
            self._thread.start()
        return self

    def stop(self, reason: str = "stopped") -> None:
        """Stop at the next wait. Safe to call from another thread, twice."""
        self._reason = reason or "stopped"
        self._stop.set()

    def join(self, timeout: float | None = None) -> Ending | None:
        if self._thread is not None:
            self._thread.join(timeout)
        return self._ending

    def close(self) -> Ending | None:
        """Stop and wait. What a `with` block and a shutdown path call."""
        self.stop()
        return self.join(5.0)

    def __enter__(self) -> "Watch":
        return self.start()

    def __exit__(self, *_exc: Any) -> None:
        self.close()

    def _run_quietly(self) -> None:
        try:
            self.run()
        except Exception as exc:  # a thread that raises has nowhere to report it
            self._ending = Ending("unreadable", f"the watch stopped itself: {type(exc).__name__}: {exc}")

    def _stop_wait(self, seconds: float) -> None:
        """Wait, but wake immediately when a stop arrives."""
        self._stop.wait(max(0.0, seconds))

    # -- the loop ----------------------------------------------------------

    def run(self) -> Ending:
        """Watch until the condition is confirmed, the time runs out, or a stop."""
        started = self._clock()
        ending: Ending | None = None
        while ending is None:
            if self._stop.is_set():
                ending = self._end("stopped", f"stopped watching for {self.condition.sentence()}")
                break
            if self.timeout_s and (self._clock() - started) >= self.timeout_s:
                ending = self._end("timeout", self._missed_sentence())
                break
            sight = self._read()
            if sight is None:
                self._failures += 1
                if self._failures >= self.max_failures:
                    ending = self._end(
                        "unreadable",
                        f"I could not read the screen {self._failures} times in a row, so I stopped watching for "
                        f"{self.condition.sentence()}",
                    )
                    break
                self._sleep(self.interval_s)
                continue
            self._failures = 0
            self.samples += 1
            verdict = self._sample(sight)
            if self._watching is not None:
                announce, self._watching = self._watching, None
                announce()
            if verdict is not None:
                ending = verdict
                break
            if self._gone(sight):
                ending = self._end(
                    "gone",
                    f"the window for {self.condition.sentence()} closed, so I stopped watching",
                )
                break
            self._sleep(self.interval_s)
        self._ending = ending
        return ending

    def _read(self) -> Sight | None:
        """One read, or None when the desktop could not answer this time."""
        try:
            sight = self.desk.sight(self.condition)
        except Exception:
            return None
        if sight is None:
            return None
        return sight

    def _sample(self, sight: Sight) -> Ending | None:
        """Fold one reading into the state, and answer an ending when there is one."""
        where = holds(self.condition, sight)
        if self._previous is None:
            # The baseline. A condition already true is not an appearance.
            self._previous = sight
            if where:
                self._tell(f"already there: {where}")
                return self._end("already", f"{where} was already there when I started watching")
            return None
        if not where:
            if self._pending_at is not None:
                # A sighting that did not survive. Counted, not spoken: the person
                # asked to hear about the thing, not about the flicker.
                self.transients += 1
            self._pending_at = None
            self._spoken = False
            self._previous = sight
            return None
        if not self._settled(sight):
            # There, but not finished arriving: a file still being written is the case
            # this exists for. Counted as a sighting that did not survive, because that
            # is what it is until the size stops moving.
            self.transients += 1
            self._pending_at = None
            self._previous = sight
            return None
        if self._spoken:
            # Already announced this appearance. A watch that keeps announcing a line
            # that stays on screen is a notification per interval, which is not what
            # "tell me when this appears" means.
            self._previous = sight
            return None
        if self._pending_at is None:
            self._pending_at = sight.at or self._clock()
            self._pending_where = where
            self._previous = sight
            return None
        if (sight.at or self._clock()) - self._pending_at < self.confirm_s:
            # Seen twice, but not for long enough to be a state rather than a frame.
            self._previous = sight
            return None
        self.sightings += 1
        self._pending_at = None
        self._previous = sight
        self._tell(f"it appeared: {self._pending_where or where}")
        if not self.repeat:
            return self._end("fired", f"{where} appeared")
        self._spoken = True
        return None

    def _settled(self, sight: Sight) -> bool:
        """Whether a file match has finished arriving.

        Only files have this question. A name seen at one size and again at another is
        a file being written, and a watch that announced it would be announcing the
        start of the download as the end of it.
        """
        if not isinstance(self.condition, Files) or self._previous is None:
            return True
        before = dict(self._previous.files)
        for name, size in sight.files:
            if not self.condition.words or matches(self.condition.words, name):
                if before.get(name) != size:
                    return False
        return True

    def _gone(self, sight: Sight) -> bool:
        """Whether the window the condition named has closed.

        Only for a phrase watched in a named window: that window closing means the
        thing being waited for cannot arrive, and a watch that keeps sampling a window
        that is not there would run until its timeout and then blame the time.
        """
        if not isinstance(self.condition, Phrase) or not self.condition.window:
            return False
        present = any(matches(self.condition.window, title) for title in sight.windows)
        self._missing = 0 if present else self._missing + 1
        return self._missing >= self.gone_after

    def _tell(self, sentence: str) -> None:
        if self.notify is None:
            return
        try:
            self.notify(sentence)
        except Exception:
            self.notification_failures += 1

    def _missed_sentence(self) -> str:
        waited = f"{self.timeout_s:.0f}s" if self.timeout_s else "the time given"
        extra = (
            f", and {self.transients} sighting{'s' if self.transients != 1 else ''} came and went"
            if self.transients
            else ""
        )
        return f"{self.condition.sentence()} did not appear in {waited}{extra}"

    def _end(self, kind: str, sentence: str) -> Ending:
        return Ending(kind, sentence, self.sightings, self.transients, self.samples)


# ----------------------------------------------------------------- the real desks
class FolderDesk:
    """Files only: what "the download finished" needs, on any desktop.

    A folder listing is the one read that is the same everywhere, so this desk is real
    on Linux and Windows both, and the tests that prove the file rule run on either.
    """

    def __init__(self, folder: str | Path, *, limit: int = 2000) -> None:
        self.folder = Path(folder)
        self.limit = max(1, int(limit))

    def sight(self, condition: Condition) -> Sight:
        files: list[tuple[str, int]] = []
        try:
            with os.scandir(self.folder) as entries:
                for entry in entries:
                    if len(files) >= self.limit:
                        break
                    try:
                        if not entry.is_file():
                            continue
                        files.append((entry.name, entry.stat().st_size))
                    except OSError:
                        # A file that vanished between the listing and the stat is not
                        # a file this sample can say anything about.
                        continue
        except OSError:
            files = []
        return Sight(at=time.monotonic(), files=tuple(files))


class WindowsDesk:
    """The real screen on Windows: titles from Win32, text from UI Automation.

    Both reads are passive. The window list enumerates; the accessibility walk reads a
    window's tree. Neither moves the pointer, posts a key or brings a window forward,
    which is the property the person asked for and the one a test can check by looking
    at what this class calls. Both are asked of the element helper process, so a fault
    in either ends a helper and not the watch.

    `read_elements` is imported here rather than at module load so that this module
    stays importable on a machine with no Windows, which is where most of its tests run.
    """

    def __init__(self, *, max_lines: int = MAX_LINES, wait_s: float = 0.25) -> None:
        self.max_lines = max(1, int(max_lines))
        self.wait_s = wait_s
        self._last: Sight | None = None

    def sight(self, condition: Condition) -> Sight:
        from drishti.structure.desktop_lock import held

        with held(self.wait_s) as got:
            if not got:
                # The desktop is busy with a read that has a deadline of its own. Blocking
                # here would make the watch wait for exactly as long as a wedged provider
                # does, and answering with nothing would read as "the window is gone". So
                # the last sight is returned, carrying the time it was taken: the caller
                # can see its age, and a sight that was never taken is at 0.0 rather than
                # stamped now, because a stale reading dressed as a current one is the
                # thing this whole fix exists to stop.
                return self._last if self._last is not None else Sight(at=0.0)
            found = self._read(condition)
            self._last = found
            return found

    def _read(self, condition: Condition) -> Sight:
        from drishti.structure.reader import windows_now

        # The window list comes from the element helper, not from this process: the
        # Win32 call that reads another program's title is the one that faulted the
        # Windows lane, and a watch that faulted the process would be the freeze this
        # whole ladder exists to avoid, with no sentence at all.
        titles = tuple(window.title for window in windows_now() if window.title)
        text: tuple[str, ...] = ()
        if isinstance(condition, Phrase):
            wanted = condition.window or (titles[0] if titles else "")
            text = self._text(wanted)
        files: tuple[tuple[str, int], ...] = ()
        if isinstance(condition, Files):
            files = FolderDesk(condition.folder).sight(condition).files
        return Sight(at=time.monotonic(), windows=titles, text=text, files=files)

    def _text(self, title_words: str) -> tuple[str, ...]:
        """The accessible text of one window, or nothing when it cannot be read."""
        if not title_words:
            return ()
        try:
            from drishti.structure.reader import read_elements

            elements = read_elements(title_contains=title_words)
        except Exception:
            return ()
        lines: list[str] = []
        seen: set[str] = set()
        for element in elements:
            for value in (element.name, element.value):
                if not isinstance(value, str) or not value.strip():
                    continue
                line = value.strip()
                if line in seen:
                    continue
                seen.add(line)
                lines.append(line)
                if len(lines) >= self.max_lines:
                    return tuple(lines)
        return tuple(lines)


class EverythingDesk:
    """Several desks behind one read, for a watch that spans more than one source.

    A condition is answered by the desk that owns it, and the sights are merged: titles
    from the screen, files from the folder. This is what the CLI uses when it is asked
    for a file watch on a desktop that also has windows, and it costs one extra listing.
    """

    def __init__(self, desks: Sequence[Desk]) -> None:
        self.desks = list(desks)

    def sight(self, condition: Condition) -> Sight:
        windows: tuple[str, ...] = ()
        text: tuple[str, ...] = ()
        files: tuple[tuple[str, int], ...] = ()
        at = time.monotonic()
        for desk in self.desks:
            try:
                sight = desk.sight(condition)
            except Exception:
                continue
            if sight is None:
                continue
            windows = windows or sight.windows
            text = text or sight.text
            files = files or sight.files
            at = sight.at or at
        return Sight(at=at, windows=windows, text=text, files=files)
