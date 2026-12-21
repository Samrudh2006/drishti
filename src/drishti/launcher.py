"""Opening an app by name, against what is actually installed.

"It can open everything" is only true if the agent knows what is installed. A
hardcoded list is a list of the apps we thought of; this resolves against an index
built from the machine itself - Start Menu entries, the App Paths registry key, and
the per-user install roots on Windows - and returns the name it matched, so the
pill can say "opening Visual Studio Code" instead of "opening Code" and being
wrong.

When two apps are equally good matches it asks once, with both names, rather than
picking. A wrong launch is cheap to notice and annoying to explain.
"""

from __future__ import annotations

import difflib
import os
import re
import stat
import shutil
import sys
import time
from collections.abc import Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

MATCH_FLOOR = 0.55
AMBIGUITY = 0.06


@dataclass(frozen=True)
class AppEntry:
    """One thing that can be opened."""

    name: str
    target: str
    kind: str = "app"  # app | document | uri
    source: str = ""
    aliases: tuple[str, ...] = ()

    def names(self) -> tuple[str, ...]:
        return (self.name, *self.aliases)


@dataclass
class LaunchResult:
    ok: bool
    entry: AppEntry | None = None
    matched: str = ""
    score: float = 0.0
    question: str = ""
    candidates: tuple[AppEntry, ...] = ()

    def summary(self) -> str:
        if self.ok and self.entry is not None:
            return f"opening {self.matched}"
        if self.question:
            return self.question
        return "no app matched"


def _clean(text: str) -> str:
    lowered = text.strip().lower()
    lowered = re.sub(r"\.(exe|lnk|appref-ms|url)$", "", lowered)
    return re.sub(r"[^a-z0-9 ]+", " ", lowered).strip()


def _words(text: str) -> list[str]:
    return [word for word in _clean(text).split() if word]


def score(query: str, entry: AppEntry) -> float:
    """How well this entry answers the query, 0..1."""
    wanted = _clean(query)
    if not wanted:
        return 0.0
    best = 0.0
    for name in entry.names():
        candidate = _clean(name)
        if not candidate:
            continue
        if candidate == wanted:
            best = max(best, 1.0)
            continue
        if candidate.startswith(wanted):
            best = max(best, 0.9)
            continue
        if wanted.startswith(candidate):
            # "codeblocks" is not "code": a query longer than the name is weaker
            # evidence than a query that is a prefix of it.
            best = max(best, 0.65)
            continue
        words = candidate.split()
        if wanted in words:
            # "code" inside "visual studio code": the word the user means.
            best = max(best, 0.85)
            continue
        if any(word.startswith(wanted) for word in words):
            best = max(best, 0.8)
            continue
        if wanted in candidate:
            best = max(best, 0.7)
            continue
        ratio = difflib.SequenceMatcher(None, wanted, candidate).ratio()
        if ratio >= 0.75:
            best = max(best, ratio * 0.8)
    return round(best, 3)


@dataclass
class AppIndex:
    """The apps this machine has, and how to find one by name."""

    entries: list[AppEntry] = field(default_factory=list)

    def add(self, entry: AppEntry) -> None:
        self.entries.append(entry)

    def __len__(self) -> int:
        return len(self.entries)

    def ranked(self, query: str) -> list[tuple[float, AppEntry]]:
        scored = [(score(query, entry), entry) for entry in self.entries]
        scored = [pair for pair in scored if pair[0] >= MATCH_FLOOR]
        scored.sort(key=lambda pair: (-pair[0], pair[1].name))
        return scored

    def resolve(self, query: str, *, language: str = "en") -> LaunchResult:
        """The best app for this name, or one question when two are equally good."""
        cleaned = _clean(query)
        if not cleaned:
            return LaunchResult(ok=False)
        ranked = self.ranked(query)
        if not ranked:
            return LaunchResult(ok=False, question=_ask_unknown(query, language))
        # A document only wins when the query looks like a file: "open report.pdf"
        # is the file, "open report" is the app called Report.
        looks_like_file = bool(re.search(r"\.[a-z0-9]{1,5}$", query.strip().lower()))
        if not looks_like_file:
            apps = [pair for pair in ranked if pair[1].kind == "app"]
            if apps:
                ranked = apps
        top_score, top = ranked[0]
        near = [pair for pair in ranked if top_score - pair[0] <= AMBIGUITY]
        if len(near) > 1:
            names = ", ".join(entry.name for _, entry in near[:2])
            return LaunchResult(
                ok=False,
                question=_ask_which(names, language),
                candidates=tuple(entry for _, entry in near[:2]),
                score=top_score,
            )
        return LaunchResult(ok=True, entry=top, matched=top.name, score=top_score)


_ASK_WHICH = {
    "en": "Which one: {names}?",
    "tenglish": "Edu kavali: {names}?",
    "te": "ఏది కావాలి: {names}?",
    "hi": "कौन सा: {names}?",
}
_ASK_UNKNOWN = {
    "en": "I cannot find an app called {name} on this machine. What is it called?",
    "tenglish": "{name} ani app ikkada ledu. Daani peru enti?",
    "te": "{name} అనే యాప్ ఇక్కడ లేదు. దాని పేరు ఏమిటి?",
    "hi": "{name} नाम का ऐप नहीं मिला। उसका नाम क्या है?",
}


def leaf(path: str) -> str:
    """The last part of a path, whichever separator the platform that wrote it used."""
    return re.split(r"[\\/]", path.strip())[-1]


def open_line_target(
    name: str, target: str, read_shortcut: Callable[[str], str] | None = None
) -> str:
    """What an `open` line should name for this entry: the app, not where Windows files it.

    The brain used to send the path its index found, so `open "Notepad"` reached the
    client as `open "C:/ProgramData/Microsoft/Windows/Start Menu/Programs/Notepad.lnk"`.
    Two things are wrong with that. It makes the brain carry a Windows detail the client
    already knows how to find - the client reads a shortcut itself, falls back to the
    names it knows, and hands the rest to the shell - and it makes the plan say where a
    menu entry lives instead of what runs, which is how a frame with nothing wrong in it
    was called foreign by the harness check (run 50713624821, our-engine (typing) job
    156489550937).

    So an app is named by the program it starts, and when the program cannot be read it
    is named by the name the person said. A path is never the answer: the client cannot
    use one the way it uses a name, and a plan that carries one says where a menu entry
    lives.

    The Start Menu's own Notepad entry is the case that proved this: on the Windows
    runner `shortcuts.target()` reads nothing out of it (the client says so in its own
    note - "names no program this can read; the name notepad.exe is known here"), so a
    path was kept and the frame check called the plan foreign. The name is what the
    client resolves, by its own table and then the shell.
    """
    if not target.lower().endswith(".lnk"):
        return leaf(target) or name or target
    if read_shortcut is not None:
        read: Callable[[str], str] = read_shortcut
    else:
        from drishti import shortcuts

        read = shortcuts.target
    program = read(target)
    if program:
        return leaf(program) or name or target
    return name or target


def _ask_which(names: str, language: str) -> str:
    return _ASK_WHICH.get(language, _ASK_WHICH["en"]).format(names=names)


def _ask_unknown(name: str, language: str) -> str:
    return _ASK_UNKNOWN.get(language, _ASK_UNKNOWN["en"]).format(name=name)


# -- the real machine --------------------------------------------------------

_WINDOWS_ROOTS = (
    r"C:\Program Files",
    r"C:\Program Files (x86)",
    r"%LOCALAPPDATA%\Programs",
    r"%APPDATA%\Microsoft\Windows\Start Menu\Programs",
    r"%PROGRAMDATA%\Microsoft\Windows\Start Menu\Programs",
)


# The trees a person's launchable apps are named in. Small, and complete in about a
# second, which is what makes them usable while a request is waiting.
_WINDOWS_START_MENU = (
    r"%APPDATA%\Microsoft\Windows\Start Menu\Programs",
    r"%PROGRAMDATA%\Microsoft\Windows\Start Menu\Programs",
)

_LAUNCH_SUFFIXES = (".lnk", ".exe", ".url", ".appref-ms")

# Directories that hold no app a person launches by name. `WindowsApps` is the store's
# own tree: thousands of entries, launched by protocol and never by the name someone
# says, and on a runner it is the biggest thing under Program Files. The rest are
# Microsoft's system-only folders, whose executables are reached through App Paths or
# not at all. Walking them is most of the cost of a cold scan and none of its answers,
# and on a cold Windows runner that cost is what made the walk stop at its budget.
_SKIP_DIRS = frozenset(
    {
        "common files",
        "internet explorer",
        "modifiablewindowsapps",
        "windows defender",
        "windows mail",
        "windows media player",
        "windows nt",
        "windows photo viewer",
        "windows portable devices",
        "windows sidebar",
        "windowsapps",
        "windowspowershell",
    }
)

# How long a cold walk of the install trees may take before it returns what it has.
# A Windows runner's Program Files takes longer than a client's keepalive, and a list
# that arrives after the socket closed is worth nothing: a short list that says it is
# short can still answer, refuse, and be retried.
SCAN_BUDGET_S = 8.0


@dataclass(frozen=True)
class ScanReport:
    """What the last scan of this machine did: how long, how many, and what it missed."""

    seconds: float
    entries: int
    unfinished: tuple[str, ...] = ()

    @property
    def short(self) -> bool:
        """True when the budget stopped the walk, so the list is not the whole machine."""
        return bool(self.unfinished)


_LAST_SCAN: ScanReport | None = None


def last_scan() -> ScanReport | None:
    """The report for the most recent `scan`, or None if nothing has scanned yet."""
    return _LAST_SCAN


def _junction(path: Path) -> bool:
    """Path.is_junction is only available starting in Python 3.12."""
    if sys.platform != "win32":
        return False
    try:
        return path.lstat().st_reparse_tag == stat.IO_REPARSE_TAG_MOUNT_POINT
    except OSError:
        return False


def _windows_file_entries(
    roots: tuple[str, ...], *, deadline: float | None = None, should_stop: Callable[[], bool] | None = None
) -> tuple[list[AppEntry], tuple[str, ...]]:
    """Walk each configured tree once, omitting aliases and already covered subtrees.

    Returns the entries and the trees the walk did not finish, so a caller can say the
    list is short rather than hand a partial list over as the machine's own. `deadline`
    is a `time.monotonic()` reading: a walk that reaches it stops where it is.

    `should_stop` is asked once per directory, so a walk nobody is waiting for any more
    ends at the next directory instead of running out its budget. A thread cannot be
    interrupted inside a syscall, and that is the honest limit: this is directory
    granularity, which on a laptop is the difference between a cancelled walk holding a
    core for a minute and one that lets go at the next folder.
    """
    candidates: dict[Path, None] = {}
    for root in roots:
        try:
            folder = Path(os.path.expandvars(root)).resolve(strict=True)
            if folder.is_dir():
                candidates[folder] = None
        except (OSError, RuntimeError):
            continue
    folders = [folder for folder in candidates if not any(parent in candidates for parent in folder.parents)]
    entries: list[AppEntry] = []
    unfinished: list[str] = []
    for index, folder in enumerate(folders):
        if deadline is not None and time.monotonic() >= deadline:
            unfinished.extend(str(rest) for rest in folders[index:])
            break
        by_suffix: dict[str, list[Path]] = {suffix: [] for suffix in _LAUNCH_SUFFIXES}
        stopped_here = False
        for directory, subdirs, files in os.walk(folder, followlinks=False):
            if should_stop is not None and should_stop():
                stopped_here = True
                break
            if deadline is not None and time.monotonic() >= deadline:
                stopped_here = True
                break
            # os.walk's flag excludes symlinks but not Windows junctions. A
            # junction can send a cold scan back to a tree it already walked.
            base = Path(directory)
            subdirs[:] = [name for name in subdirs if name.lower() not in _SKIP_DIRS and not _junction(base / name)]
            for name in files:
                suffix = os.path.splitext(name)[1].lower()
                if suffix in by_suffix:
                    path = base / name
                    with suppress(OSError):
                        if path.is_file():
                            by_suffix[suffix].append(path)
        if stopped_here:
            unfinished.append(str(folder))
        # Preserve the old extension priority for the dedupe tie-breaker.
        for paths in by_suffix.values():
            entries.extend(AppEntry(name=path.stem, target=str(path), source="start-menu") for path in paths)
    return entries, tuple(unfinished)


def _app_paths_value(name: str) -> str:
    """One name's App Paths value, from both hives, or "" off Windows."""
    if sys.platform != "win32":
        return ""
    try:
        import winreg
    except Exception:
        return ""
    key_path = "SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\App Paths\\" + name
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, key_path) as key:
                return str(winreg.QueryValue(key, None) or "")
        except OSError:
            continue
    return ""


def _standard_roots() -> tuple[str, ...]:
    """Where Windows itself installs a program, from this process's environment."""
    roots: list[str] = []
    for var in ("ProgramFiles", "ProgramFiles(x86)", "SystemRoot", "WINDIR"):
        value = os.environ.get(var)
        if value:
            roots.append(value)
    local = os.environ.get("LOCALAPPDATA")
    if local:
        roots.append(os.path.join(local, "Programs"))
    system_root = os.environ.get("SystemRoot") or r"C:\Windows"
    roots.append(os.path.join(system_root, "System32"))
    return tuple(dict.fromkeys(roots))


def quick_lookup(
    name: str,
    *,
    app_paths: Any = None,
    which: Any = None,
    roots: Sequence[str] | None = None,
    exists: Any = None,
) -> str:
    """The executable a well-known name starts, answered without building the app index.

    `open "Notepad"` means launch Notepad. The index that answers that question is a
    filesystem walk that costs seconds on a cold Windows machine, and a safety decision
    cannot wait for it: the line was asked about instead, and in a client with no
    confirmation window that ask is a dead end - nothing happens and the person is told
    why they cannot proceed. This answers the same question from the three places
    Windows keeps the answer, in this order, and never walks a tree:

    1. the App Paths registry key (HKLM, then HKCU), which is what the Start menu's
       "Run" box uses for exactly this;
    2. PATH, through `shutil.which`;
    3. the standard install roots - Program Files, Program Files (x86),
       %LOCALAPPDATA%\\Programs, and the Windows and System32 folders.

    A name carrying a path separator or a quote is a path, not a name, and a path is
    the caller's business: this answers only what it can vouch for.
    """
    said = (name or "").strip().strip('"')
    if not said or "/" in said or "\\" in said or any(c in said for c in "\"'`"):
        return ""
    check = exists or os.path.exists
    reader = app_paths or _app_paths_value
    candidates = [said]
    if not said.lower().endswith(".exe"):
        candidates.append(said + ".exe")
    for candidate in candidates:
        try:
            found = str(reader(candidate) or "")
        except Exception:
            found = ""
        if found and check(found):
            return found
    finder = which or shutil.which
    for candidate in candidates:
        try:
            found = str(finder(candidate) or "")
        except Exception:
            found = ""
        if found:
            return found
    for root in roots if roots is not None else _standard_roots():
        for candidate in candidates:
            path = os.path.join(root, candidate)
            if check(path):
                return path
    return ""


def scan_windows(
    *,
    budget_s: float | None = SCAN_BUDGET_S,
    roots: tuple[str, ...] | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> list[AppEntry]:  # pragma: no cover - needs Windows
    """Everything installed that can be opened: shortcuts, App Paths, install roots.

    `roots` narrows the walk. The default is every install tree, which is the complete
    answer and the slow one; the Start Menu alone is the quick answer.
    """
    global _LAST_SCAN
    if sys.platform != "win32":
        return []
    started = time.monotonic()
    deadline = None if budget_s is None else started + budget_s
    entries, unfinished = _windows_file_entries(roots or _WINDOWS_ROOTS, deadline=deadline, should_stop=should_stop)
    try:
        import winreg

        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            key_path = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"
            try:
                with winreg.OpenKey(hive, key_path) as key:
                    index = 0
                    while True:
                        try:
                            sub_name = winreg.EnumKey(key, index)
                        except OSError:
                            break
                        index += 1
                        try:
                            with winreg.OpenKey(key, sub_name) as sub:
                                target = str(winreg.QueryValue(sub, None) or "")
                        except OSError:
                            continue
                        if target:
                            entries.append(
                                AppEntry(
                                    name=Path(sub_name).stem,
                                    target=target,
                                    source="app-paths",
                                    aliases=(sub_name,),
                                )
                            )
            except OSError:
                continue
    except Exception:
        pass
    result = _dedupe(entries)
    seconds = time.monotonic() - started
    _LAST_SCAN = ScanReport(seconds=seconds, entries=len(result), unfinished=unfinished)
    if unfinished:
        print(
            f"app-index: cold Windows scan {seconds:.3f}s, {len(result)} entries, and the list is SHORT:"
            f" the walk stopped at its {budget_s or 0.0:.1f}s budget before finishing"
            f" {', '.join(unfinished)}",
            file=sys.stderr,
            flush=True,
        )
    else:
        print(f"app-index: cold Windows scan {seconds:.3f}s, {len(result)} entries", file=sys.stderr, flush=True)
    return result


def _dedupe(entries: list[AppEntry]) -> list[AppEntry]:
    """One entry per name, preferring the shortest target (the launcher, not a helper)."""
    best: dict[str, AppEntry] = {}
    for entry in entries:
        key = _clean(entry.name)
        current = best.get(key)
        if current is None or len(entry.target) < len(current.target):
            best[key] = entry
    return sorted(best.values(), key=lambda entry: entry.name.lower())


def scan_quick(
    *,
    budget_s: float | None = SCAN_BUDGET_S,
    should_stop: Callable[[], bool] | None = None,
) -> list[AppEntry]:
    """The list that finishes in about a second: Start Menu, App Paths, uninstall keys.

    Measured on windows-latest (run 50668681083): the whole root list returned 21 entries
    in 8 s and 776 in 60 s - about thirteen entries a second - so a deep walk of Program
    Files is minutes and no budget a person would wait for can finish it. What a person
    says the name of is in the Start Menu, and that walk finishes in about a second. The
    deep walk still runs, as the extra that can find a name the shortcuts do not carry.
    """
    # A deadline, for the same reason the deep walk has one: "about a second" is a
    # measurement of a Start Menu that answers, not a property of every machine. This walk
    # is the one `open <app>` waits on, so a slow disk here is a stall in the task path
    # itself - and it used to pass `budget_s=None`, so the only unbounded walk left in the
    # product was the one on the path a person actually takes.
    if sys.platform == "win32":
        return scan_windows(budget_s=budget_s, roots=_WINDOWS_START_MENU, should_stop=should_stop)
    return scan(budget_s=budget_s, should_stop=should_stop)


def scan(*, budget_s: float | None = SCAN_BUDGET_S, should_stop: Callable[[], bool] | None = None) -> list[AppEntry]:
    """The apps on this machine, on whatever machine this is."""
    global _LAST_SCAN
    if sys.platform == "win32":
        return scan_windows(budget_s=budget_s, should_stop=should_stop)
    started = time.monotonic()
    entries: list[AppEntry] = []
    for folder in (
        "/usr/share/applications",
        "/usr/local/share/applications",
        str(Path.home() / ".local/share/applications"),
    ):
        base = Path(folder)
        if not base.is_dir():
            continue
        for path in base.glob("*.desktop"):
            entries.append(AppEntry(name=path.stem, target=str(path), source="desktop-entry"))
    result = _dedupe(entries)
    _LAST_SCAN = ScanReport(seconds=time.monotonic() - started, entries=len(result))
    return result


def index() -> AppIndex:
    return AppIndex(scan())
