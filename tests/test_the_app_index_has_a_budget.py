"""The walk that builds the app index has a budget, and says when it hits it.

The loop already turns while the walk runs (tests/test_open_answers_while_the_index_builds.py).
That was not enough: on a Windows runner the walk itself outlived the client's keepalive,
so the session was answering and the answer never came, and the socket closed with the
harness reporting `no close frame received or sent` after 87 seconds of silence.

A list that arrives too late to answer with is worth nothing, and a list that arrives
late and pretends to be complete is worse than nothing. So the walk stops at a deadline,
returns what it reached, and says which trees it did not finish. A short list is not
written to the day cache either: saved for a day, it would hide every app it never
reached.

Every test here drives the clock itself, so this says the same thing on a fast box and a
slow runner.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import drishti.server.session as session_module
from drishti import launcher, opening
from drishti.server.session import Session


CHROME = launcher.AppEntry(name="chrome", target=r"C:\Program Files\Google\Chrome\Application\chrome.exe")
# A name the quick list does not hold: the whole reason the deep walk exists.
WIBBLEFLOP = launcher.AppEntry(name="Wibbleflop", target=r"C:\Program Files\Wibble\wibbleflop.exe")


def a_clock_that_advances(monkeypatch: Any, step: float = 1.0) -> None:
    """A monotonic clock that moves a known amount per reading, never a real one."""
    readings = iter([0.0] + [step * n for n in range(1, 10_000)])
    monkeypatch.setattr(launcher, "time", SimpleNamespace(monotonic=lambda: next(readings)))


def a_walk_of(monkeypatch: Any, root: Path, folders: int) -> list[Path]:
    """A filesystem with a known shape: one executable in each of `folders` folders.

    The files are real, because the walk keeps an entry only for a file that is there;
    the order is the walk's own, so the deadline falls at a known folder.
    """
    made: list[Path] = []
    for number in range(folders):
        folder = root / f"d{number}"
        folder.mkdir()
        program = folder / f"app{number}.exe"
        program.write_text("", encoding="utf-8")
        made.append(program)

    def walk(folder: str, followlinks: bool = False) -> Any:
        for number in range(folders):
            yield str(root / f"d{number}"), [], [f"app{number}.exe"]

    monkeypatch.setattr(launcher, "os", SimpleNamespace(walk=walk, path=launcher.os.path))
    return made


def test_the_walk_stops_at_its_budget_and_names_the_trees_it_did_not_finish(tmp_path: Path, monkeypatch: Any) -> None:
    a_clock_that_advances(monkeypatch)
    a_walk_of(monkeypatch, tmp_path, 10)

    entries, unfinished = launcher._windows_file_entries((str(tmp_path),), deadline=1.5)

    assert len(entries) == 1, f"the walk went past its deadline: it collected {len(entries)} of 10 folders"
    assert unfinished == (str(tmp_path.resolve()),), (
        "a walk stopped by its budget did not say which tree it left unfinished"
    )


def test_a_walk_with_no_deadline_still_walks_everything(tmp_path: Path, monkeypatch: Any) -> None:
    """The budget is a limit, not a rewrite: without one the walk is what it always was."""
    a_clock_that_advances(monkeypatch)
    a_walk_of(monkeypatch, tmp_path, 4)

    entries, unfinished = launcher._windows_file_entries((str(tmp_path),))

    assert len(entries) == 4
    assert unfinished == ()


def test_a_short_list_is_not_saved_as_the_machines_own_for_a_day(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(opening, "_cache", {})
    monkeypatch.setattr(launcher, "scan", lambda **kwargs: [CHROME])
    monkeypatch.setattr(
        launcher,
        "last_scan",
        lambda: launcher.ScanReport(seconds=8.0, entries=1, unfinished=(r"C:\Program Files (x86)",)),
    )

    entries = opening.app_index(data_dir=tmp_path)

    assert [entry.name for entry in entries] == ["chrome"], "the short list was not used at all"
    assert not (tmp_path / "apps.json").exists(), (
        "a list the budget stopped was written to the day cache: for a day, every app the walk "
        "never reached would be missing and nothing would say so"
    )


def test_a_complete_list_is_still_kept(tmp_path: Path, monkeypatch: Any) -> None:
    """The guard is the short list, not a refusal to cache anything."""
    monkeypatch.setattr(opening, "_cache", {})
    monkeypatch.setattr(launcher, "scan", lambda **kwargs: [CHROME])
    monkeypatch.setattr(launcher, "last_scan", lambda: launcher.ScanReport(seconds=0.4, entries=1))

    opening.app_index(data_dir=tmp_path)

    assert (tmp_path / "apps.json").is_file(), "a complete index was not kept, so every start walks again"


def test_the_session_says_it_is_walking_and_says_when_the_list_is_short(monkeypatch: Any) -> None:
    """Said before the walk and after it, because a walk that never finishes said nothing."""
    said: list[str] = []
    monkeypatch.setattr(session_module, "log", said.append)
    monkeypatch.setattr(opening, "app_index", lambda **kwargs: [CHROME])
    monkeypatch.setattr(
        launcher,
        "last_scan",
        lambda: launcher.ScanReport(seconds=8.0, entries=1, unfinished=(r"C:\Program Files",)),
    )
    session = Session.__new__(Session)
    session.cfg = SimpleNamespace(data_dir=None)
    session._apps = None

    apps = asyncio.run(session._build_app_index())

    assert apps == [CHROME]
    assert said[0] == "app-index: walking the install trees for the list of installed apps", said[0]
    # The short line is looked for rather than taken from the end: a short list starts a
    # retry, and the retry says it is walking again before this coroutine is inspected.
    short = [line for line in said if "SHORT" in line]
    assert short, said
    assert r"C:\Program Files" in short[-1], "the line that says the list is short does not say which tree it missed"


def test_a_complete_scan_is_not_described_as_short(monkeypatch: Any) -> None:
    said: list[str] = []
    monkeypatch.setattr(session_module, "log", said.append)
    monkeypatch.setattr(opening, "app_index", lambda **kwargs: [CHROME])
    monkeypatch.setattr(launcher, "last_scan", lambda: launcher.ScanReport(seconds=0.4, entries=1))
    session = Session.__new__(Session)
    session.cfg = SimpleNamespace(data_dir=None)
    session._apps = None

    asyncio.run(session._build_app_index())

    assert "SHORT" not in said[-1], f"a complete scan was reported as short: {said[-1]}"


@pytest.mark.parametrize("budget", [None, 8.0])
def test_the_budget_reaches_the_windows_scan(monkeypatch: Any, budget: float | None) -> None:
    """`scan` hands its budget to the Windows walk rather than walking unbounded behind it."""
    seen: list[float | None] = []

    def scan_windows(*, budget_s: float | None = launcher.SCAN_BUDGET_S, **kwargs: Any) -> list[launcher.AppEntry]:
        # `should_stop` rides along so a cancelled walk can let go at the next directory.
        seen.append(budget_s)
        return [CHROME]

    monkeypatch.setattr(launcher, "scan_windows", scan_windows)
    monkeypatch.setattr(launcher.sys, "platform", "win32")

    assert launcher.scan(budget_s=budget) == [CHROME]
    assert seen == [budget]


def test_a_name_it_could_not_look_for_does_not_read_as_a_missing_app(monkeypatch: Any) -> None:
    """The refusal names the tree, because "not found" and "not looked for" are different.

    `open` resolves a name against the index. When the walk stopped early, the index is
    not the machine's list, and the resolver's own sentence - "I could not find anything
    called X to open" - would be a claim about a machine nobody finished reading.
    """
    from drishti.instant import InstantError

    monkeypatch.setattr(
        launcher,
        "last_scan",
        lambda: launcher.ScanReport(seconds=8.0, entries=0, unfinished=(r"C:\Program Files (x86)",)),
    )
    session = Session.__new__(Session)
    session.cfg = SimpleNamespace(data_dir=None)
    session._apps: list[Any] = []
    session.open_said = ""
    session._deep_done = True

    with pytest.raises(InstantError) as refused:
        session.open_target("wibbleflop")

    said = str(refused.value)
    assert r"C:\Program Files (x86)" in said, f"the refusal does not say which tree it did not finish: {said}"
    assert "could not find anything called" not in said, (
        "a name the walk never reached was refused as a name that does not exist"
    )


def test_a_complete_list_still_says_the_name_is_not_there(monkeypatch: Any) -> None:
    """The other half: a finished walk that does not hold the name means the name is not there."""
    from drishti.instant import InstantError

    monkeypatch.setattr(launcher, "last_scan", lambda: launcher.ScanReport(seconds=0.4, entries=0))
    session = Session.__new__(Session)
    session.cfg = SimpleNamespace(data_dir=None)
    session._apps: list[Any] = []
    session.open_said = ""
    session._deep_done = True

    with pytest.raises(InstantError) as refused:
        session.open_target("wibbleflop")

    said = str(refused.value)
    assert "could not find anything called" in said, said
    assert "limit of the lookup" not in said, "a complete list was described as an incomplete lookup"


def test_the_quick_list_answers_and_the_deep_walk_waits_for_a_miss(monkeypatch: Any) -> None:
    """The quick list answers; the install trees are walked when a name is missed.

    Measured on windows-latest (run 50668681083): the whole root list returned 21 entries
    in 8 s and 776 in 60 s, about thirteen entries a second, so a request cannot wait for
    it. Measured again on run 50682691441 (job 156391644833): the deep walk spent its
    whole 60 s budget for 195 entries where the quick list returned 180 in 0.016 s, and
    then started a 300 s retry. That is six minutes of disk work per cold session for
    fifteen more names, so it is earned by a miss now - and both halves of that are
    asserted here: a hit walks nothing, and the miss that follows leaves the list longer.
    """
    said: list[str] = []
    monkeypatch.setattr(session_module, "log", said.append)
    monkeypatch.setattr(opening, "_cache", {})
    walked: list[str] = []
    reads = {"n": 0}

    def fake_last_scan() -> Any:
        reads["n"] += 1
        if reads["n"] <= 2:
            return launcher.ScanReport(seconds=0.4, entries=1)
        return launcher.ScanReport(seconds=60.0, entries=9)

    def fake_quick(**kwargs: Any) -> list[Any]:
        # The quick walk is handed a deadline now, so a stand-in that takes no keyword
        # would be testing a signature the product no longer has.
        walked.append(f"quick:{kwargs.get('budget_s')}")
        return [CHROME]

    def fake_deep(**kwargs: Any) -> list[Any]:
        walked.append(f"deep:{kwargs.get('budget_s')}")
        return [CHROME, WIBBLEFLOP]

    monkeypatch.setattr(launcher, "scan_quick", fake_quick)
    monkeypatch.setattr(launcher, "scan", fake_deep)
    monkeypatch.setattr(launcher, "last_scan", fake_last_scan)
    session = Session.__new__(Session)
    session.cfg = SimpleNamespace(data_dir=None)
    session._apps = None
    session._deep_done = False
    session.open_said = ""

    async def run() -> None:
        await session.app_index_built()
        # A name the quick list holds opens, and the install trees are not walked for it.
        assert session.open_target("chrome"), "a name the quick list holds did not open"
        assert walked == ["quick:8.0"], f"a name the quick list holds still walked the trees: {walked}"
        assert getattr(session, "_app_index_deep", None) is None, "the deep walk started with nothing missing"

        # A miss earns the walk, and the sentence says the true state while it runs.
        from drishti.instant import InstantError

        with pytest.raises(InstantError) as refused:
            session.open_target("wibbleflop")
        assert "deeper list is still being read" in str(refused.value), str(refused.value)
        assert getattr(session, "_app_index_deep", None) is not None, "the miss did not start the deep walk"
        await session._app_index_deep
        assert walked == ["quick:8.0", "deep:60.0"], f"the miss did not walk the trees: {walked}"

        # The name the quick list missed now opens, from the list the walk replaced.
        # The line names the program, not the path the walk found it at - what this test
        # is about is that the walk turned a refusal into an open.
        assert session._deep_done is True
        assert session.open_target("wibbleflop") == "wibbleflop.exe"

    asyncio.run(run())
    assert session._apps == [CHROME, WIBBLEFLOP]


def test_a_second_miss_does_not_start_a_second_walk(monkeypatch: Any) -> None:
    """Two misses while the walk is still reading queue one walk, not two."""
    walked: list[str] = []

    def fake_deep(**kwargs: Any) -> list[Any]:
        walked.append(f"deep:{kwargs.get('budget_s')}")
        return [CHROME]

    monkeypatch.setattr(launcher, "scan", fake_deep)
    monkeypatch.setattr(launcher, "last_scan", lambda: launcher.ScanReport(seconds=0.4, entries=1))
    session = Session.__new__(Session)
    session.cfg = SimpleNamespace(data_dir=None)
    session._apps = []
    session._deep_done = False
    session.open_said = ""

    async def run() -> None:
        from drishti.instant import InstantError

        for _ in range(3):
            with pytest.raises(InstantError):
                session.open_target("wibbleflop")
        await session._app_index_deep

    asyncio.run(run())
    assert walked == ["deep:60.0"], f"the misses started more than one walk: {walked}"


def test_a_name_the_quick_list_misses_says_the_deep_list_is_still_reading(monkeypatch: Any) -> None:
    """Not "not installed" and not "the lookup is broken": the true state, and what to do."""
    from drishti.instant import InstantError

    monkeypatch.setattr(launcher, "last_scan", lambda: launcher.ScanReport(seconds=0.4, entries=0))
    session = Session.__new__(Session)
    session.cfg = SimpleNamespace(data_dir=None)
    session._apps: list[Any] = []
    session.open_said = ""
    session._deep_done = False

    with pytest.raises(InstantError) as refused:
        session.open_target("wibbleflop")

    said = str(refused.value)
    assert "wibbleflop" in said, f"the refusal does not name the app it could not find: {said}"
    assert "deeper list is still being read" in said, said
    assert "Ask me again in a moment" in said, said
    assert "limit of the lookup" not in said, said


def test_the_gate_starts_the_quick_list_not_the_deep_walk(monkeypatch: Any) -> None:
    """The decision path is where the deep walk was started, and then awaited by `open`.

    Measured on windows-latest (run 50676659407, our-engine (failure) job 156372652825):
    with the deep walk started here, the log read "cold Windows scan 8.000s, 21 entries,
    SHORT" while the quick list was never asked for at all.
    """
    asked: list[bool] = []
    session = Session.__new__(Session)
    session.cfg = SimpleNamespace(data_dir=None)
    session._apps = None
    session.same_machine = True

    def fake_start(quick: bool = False) -> Any:
        asked.append(quick)
        return None

    monkeypatch.setattr(session, "_start_app_index", fake_start)
    asyncio.run(session._resolve_open("nosuchapp.exe"))
    assert asked == [True], f"the gate started the wrong walk: {asked}"


def test_the_instant_path_starts_the_quick_list_too() -> None:
    """Every place that starts the index has to start the one a request can wait for."""
    import pathlib as _pathlib

    source = _pathlib.Path("src/drishti/server/session.py").read_text(encoding="utf-8")
    starts = [line.strip() for line in source.splitlines() if line.strip().startswith("self._start_app_index(")]
    assert starts, "the index is started nowhere: this test is looking at the wrong file"
    for line in starts:
        if "def " in line:
            continue
        assert "quick=True" in line or "quick=quick" in line, (
            f"a caller starts the index without the quick flag, so a request waits for the deep walk: {line}"
        )
