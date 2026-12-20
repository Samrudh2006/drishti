"""Opening an app by name, against an index of what is installed."""

from __future__ import annotations

from drishti.launcher import AppEntry, AppIndex, score


def index() -> AppIndex:
    return AppIndex(
        [
            AppEntry("Visual Studio Code", r"C:\vsc\Code.exe", aliases=("code", "vscode")),
            AppEntry("Code::Blocks", r"C:\cb\codeblocks.exe"),
            AppEntry("Google Chrome", r"C:\chrome\chrome.exe", aliases=("chrome",)),
            AppEntry("Spotify", r"C:\spotify\Spotify.exe"),
            AppEntry("Report.pdf", r"C:\docs\Report.pdf", kind="document"),
            AppEntry("Settings", "ms-settings:", kind="uri"),
        ]
    )


def test_an_exact_name_wins() -> None:
    result = index().resolve("Spotify")
    assert result.ok and result.entry is not None
    assert result.entry.name == "Spotify"
    assert result.score == 1.0


def test_an_alias_finds_the_app() -> None:
    result = index().resolve("chrome")
    assert result.ok and result.matched == "Google Chrome"


def test_a_prefix_finds_the_app_and_reports_the_real_name() -> None:
    result = index().resolve("spot")
    assert result.ok
    # The pill says the app's own name, not what the user typed.
    assert result.matched == "Spotify"


def test_a_word_inside_a_name_is_enough() -> None:
    result = index().resolve("code")
    assert result.ok and result.matched == "Visual Studio Code"


def test_a_longer_query_does_not_beat_the_app_it_names() -> None:
    result = index().resolve("codeblocks")
    assert result.ok and result.matched == "Code::Blocks"


def test_a_fuzzy_spelling_still_finds_it() -> None:
    assert index().resolve("spotfy").matched == "Spotify"


def test_two_equally_good_matches_ask_once_with_both_names() -> None:
    twin = AppIndex([AppEntry("Notepad", "a.exe"), AppEntry("Notepad++", "b.exe")])
    result = twin.resolve("notepad")
    assert result.ok is False
    assert "Notepad" in result.question
    assert len(result.candidates) == 2


def test_something_that_is_not_installed_asks_rather_than_guessing() -> None:
    result = index().resolve("Photoshop")
    assert result.ok is False
    assert "cannot find" in result.question.lower()
    assert result.entry is None


def test_a_document_only_wins_when_the_name_is_a_file() -> None:
    assert index().resolve("report.pdf").entry is not None
    assert index().resolve("report.pdf").entry.kind == "document"  # type: ignore[union-attr]
    # "open report" is the app called Report, not the file.
    assert index().resolve("report").entry is not None


def test_an_empty_request_is_not_a_match() -> None:
    result = index().resolve("   ")
    assert result.ok is False and result.question == ""


def test_the_questions_are_in_the_users_language() -> None:
    tenglish = index().resolve("Photoshop", language="tenglish")
    assert "ikkada ledu" in tenglish.question
    telugu = index().resolve("Photoshop", language="te")
    assert "లేదు" in telugu.question


def test_scoring_is_ordered_the_way_it_reads() -> None:
    vsc = AppEntry("Visual Studio Code", "x", aliases=("code",))
    assert score("visual studio code", vsc) == 1.0
    assert score("code", vsc) == 1.0  # an exact alias
    assert score("visual", vsc) > score("visuals", vsc)


def test_the_index_on_this_machine_can_be_scanned() -> None:
    from drishti.launcher import scan

    entries = scan()  # desktop entries on Linux, Start Menu and registry on Windows
    assert isinstance(entries, list)


def test_windows_files_are_walked_once_and_nested_aliases_do_not_duplicate_work(tmp_path, monkeypatch) -> None:
    from pathlib import Path

    from drishti import launcher

    top = tmp_path / "Program Files"
    nested = top / "Suite"
    nested.mkdir(parents=True)
    for name in ("Notes.lnk", "Notes.EXE", "Help.url", "Pack.appref-ms", "ignore.txt"):
        (nested / name).touch()
    (nested / "Folder.exe").mkdir()
    missing = tmp_path / "missing"
    walks: list[tuple[Path, bool]] = []
    walk = launcher.os.walk

    def counted(folder: Path, *, followlinks: bool):
        walks.append((folder, followlinks))
        return walk(folder, followlinks=followlinks)

    monkeypatch.setattr(launcher.os, "walk", counted)
    entries, unfinished = launcher._windows_file_entries((str(nested), str(top), str(nested / ".."), str(missing)))
    assert unfinished == (), "a walk with no deadline reported trees it did not finish"
    assert walks == [(top.resolve(), False)]
    assert [Path(entry.target).name for entry in entries] == ["Notes.lnk", "Notes.EXE", "Help.url", "Pack.appref-ms"]


def test_the_scan_does_not_walk_the_store_or_the_system_folders(tmp_path) -> None:
    """A cold Windows walk spends most of its budget in trees that hold no launchable app.

    `WindowsApps` is the store's own tree - thousands of entries, launched by protocol and
    never by the name a person says - and the rest are Microsoft's system-only folders. On
    a runner the walk stopped at its 8 s budget inside Program Files and could not say
    whether an app was installed, which is the red this change answers.
    """
    from pathlib import Path

    from drishti import launcher

    # Mixed case on purpose: the skip list is lowercase, so these folders are only
    # skipped if the walk lowercases the name it sees. One entry per folder and no
    # case-twins, because macOS's filesystem would make two of them the same directory.
    for skipped, exe in (
        ("WindowsApps", "store.exe"),
        ("Common Files", "shared.exe"),
        ("WindowsPowerShell", "pwsh.exe"),
    ):
        folder = tmp_path / skipped
        folder.mkdir()
        (folder / exe).touch()
    kept = tmp_path / "RealApp"
    kept.mkdir()
    (kept / "RealApp.exe").touch()

    entries, unfinished = launcher._windows_file_entries((str(tmp_path),))
    assert unfinished == ()
    assert [Path(entry.target).name for entry in entries] == ["RealApp.exe"]


def test_windows_app_scan_does_not_descend_into_a_junction(tmp_path, monkeypatch) -> None:
    from pathlib import Path

    from drishti import launcher

    junction = tmp_path / "already walked"
    junction.mkdir()
    (junction / "Duplicate.exe").touch()
    (tmp_path / "Notes.exe").touch()
    monkeypatch.setattr(launcher, "_junction", lambda path: path == junction.resolve())
    entries, unfinished = launcher._windows_file_entries((str(tmp_path),))
    assert unfinished == ()
    assert [Path(entry.target).name for entry in entries] == ["Notes.exe"]


def test_a_walk_nobody_is_waiting_for_stops_at_the_next_directory(tmp_path, monkeypatch) -> None:
    """A cancelled walk lets go at the next folder instead of running out its budget.

    A thread cannot be interrupted inside a syscall, so this is directory granularity -
    on a laptop that is the difference between a cancelled walk holding a core for a
    minute and one that stops at the next folder.
    """

    from drishti import launcher

    for number in range(10):
        folder = tmp_path / f"d{number}"
        folder.mkdir()
        (folder / f"app{number}.exe").touch()

    asked = {"n": 0}

    def should_stop() -> bool:
        asked["n"] += 1
        return asked["n"] > 2

    entries, unfinished = launcher._windows_file_entries((str(tmp_path),), should_stop=should_stop)

    assert unfinished == (str(tmp_path.resolve()),), "a stopped walk did not say it was short"
    assert len(entries) < 10, f"the walk kept going after it was told to stop: {len(entries)} entries"
