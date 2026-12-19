"""Does a Chrome page's own words reach the Windows element table?

This file sorts early on purpose. The Windows lanes it has to run in can abort or hang
partway through the suite - 0x80000003 took two of them at 2 and 19 percent on 19 December
2026 - and a probe that runs at 89 percent never answers. First, so its answer is printed
before anything that might stop the run.

The question, and why it matters, are in the test's own docstring.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from drishti.structure.elements import Element
from drishti.structure.reader import read_elements as read_the_screen


PAGE_TITLE = "drishti page probe"
PAGE_WORD = "drishti-page-word-4821"


def _chrome_exe() -> str:
    """The browser to put a page in front of the reader, or a skip that says why not."""
    found = shutil.which("chrome") or shutil.which("chrome.exe")
    if found:
        return found
    for guess in (
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ):
        if Path(guess).exists():
            return guess
    pytest.skip("no Chrome here, so there is no page for the reader to see")


def _say(phase: str, wait: float, elements: list[Element]) -> bool:
    """Print what one read returned, to the log rather than to a summary nobody may see."""
    found = any(PAGE_WORD in element.name or PAGE_WORD in element.value for element in elements)
    deepest = max((element.depth for element in elements), default=-1)
    print(
        f"page probe [{phase}] after {wait:.0f}s: {len(elements)} elements, deepest depth {deepest}, "
        f"page word {'FOUND' if found else 'absent'}: "
        + " | ".join(f"{element.depth}:{element.role} {element.label()!r}" for element in elements[:60]),
        file=sys.__stdout__,
        flush=True,
    )
    return found


def _launch(page: Path, *, force_accessibility: bool, profile: Path) -> subprocess.Popen[bytes]:
    """A Chrome of our own, with its own profile so a second launch is a second browser.

    Without --user-data-dir a launch joins whatever Chrome is already running and the
    flags are ignored, which would make the forced-accessibility phase a lie.
    """
    args = [
        _chrome_exe(),
        "--new-window",
        "--no-first-run",
        "--no-default-browser-check",
        f"--user-data-dir={profile}",
        page.as_uri(),
    ]
    if force_accessibility:
        args.insert(1, "--force-renderer-accessibility")
    return subprocess.Popen(args)  # noqa: S603 - the browser is named by this test, not by input


def _reads(title: str, waits: tuple[float, ...], *, max_depth: int | None = None) -> list[tuple[float, list[Element]]]:
    seen: list[tuple[float, list[Element]]] = []
    for wait in waits:
        time.sleep(wait)
        # Before the read, not after: three Windows jobs died with an illegal instruction
        # (0xc000001d) and printed nothing, which cannot tell a crash inside the read from a
        # crash before it. This line says the read is starting, so the log shows which one.
        print(f"page probe: starting a read after {wait:.0f}s", file=sys.__stdout__, flush=True)
        seen.append((wait, read_the_screen(title_contains=title, max_depth=max_depth)))
    return seen


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="UI Automation is Windows-only, so only a Windows runner can answer this",
)
def test_a_page_s_own_word_reaches_the_element_table(tmp_path: Path) -> None:
    """Does the Windows reader see the page, or only the browser's own chrome?

    The answer, from run 50437760440: only the chrome. Three reads returned 35, 71 and 72
    elements - Minimize, Maximize, Close, Back, Forward, Reload, the address bar, and at
    three seconds a `document` node named after the page's title with nothing under it.
    The page's own heading and its button were in none of them, so a search for a page
    element on Windows cannot succeed: that is the `ours` job's "no element matched
    'Play'" and it is the whole cluster.

    So this asks which of three explanations it is, in one run:
      * time - Chrome builds a page's UIA tree on demand; a ten-second read may have it;
      * depth - the walk stops at MAX_DEPTH (8) and Chrome buries the page under panes;
      * the engine - Chrome exposes the page only with --force-renderer-accessibility.
    Each read prints its count, its deepest depth and its first sixty elements to the job
    log, so the answer is in the log even if the suite hangs afterwards.
    """
    page = tmp_path / "page.html"
    page.write_text(
        f'<!doctype html><html><head><title>{PAGE_TITLE}</title></head>'
        f"<body><h1>{PAGE_WORD}</h1><button>probe button</button></body></html>",
        encoding="utf-8",
    )
    found: list[str] = []

    print("page probe: launching Chrome", file=sys.__stdout__, flush=True)
    plain = _launch(page, force_accessibility=False, profile=tmp_path / "profile-plain")
    try:
        for wait, elements in _reads(PAGE_TITLE, (2.0, 8.0)):
            if _say("plain", wait, elements):
                found.append(f"plain after {wait:.0f}s")
        deep = _reads(PAGE_TITLE, (0.0,), max_depth=16)[0][1]
        if _say("plain, depth 16", 10.0, deep):
            found.append("plain at depth 16")
    finally:
        plain.terminate()
        plain.wait(timeout=30)

    forced = _launch(page, force_accessibility=True, profile=tmp_path / "profile-forced")
    try:
        for wait, elements in _reads(PAGE_TITLE, (3.0, 6.0)):
            if _say("forced accessibility", wait, elements):
                found.append(f"forced accessibility after {wait:.0f}s")
    finally:
        forced.terminate()
        forced.wait(timeout=30)

    assert found, (
        "the page's own word never reached the element table: not after ten seconds, not at "
        "depth 16, and not with Chrome's accessibility engine forced on. The reader is not "
        "seeing the page at all"
    )
