"""The practice canvas in a real browser: real keys, real clicks, a real number.

Nothing here is a picture of the practice. Chromium is launched, the page is loaded over
the loopback server, the three keys are held through the browser's own input pipeline, the
sentences are typed as keys, and the controls are activated by the page at the points the
resolver chose. If any of that stops working, this fails on a machine with Chrome.

Two numbers come out of it, and they are different on purpose:

* `seconds_install_to_first_task` is the product's own measurement, anchored to the
  installer's timestamp when there is one. The test writes a stamp a minute in the past
  first, so a record anchored to the launch instead would fail here rather than look fine;
* the seconds this test itself spent driving the page are the floor for the flow - a
  scripted person is faster than a person - and they are printed so a run reports what it
  measured rather than only that it passed.

A machine with no Chromium skips with the browser's own words, the way
`tests/test_browser_cdp.py` does.
"""

from __future__ import annotations

import json
import time
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

import pytest

from drishti.browser.cdp import Chrome, Page, available
from drishti.client import practice, setup
from tests.browser_probe import probe, reason_to_skip

pytestmark = pytest.mark.skipif(not available(), reason="no Chromium on this machine")

BROWSER_SAYS = probe(Chrome.launch) if available() else "no Chromium on this machine"

# What an install is, for this measurement: a stamp from a minute ago, so the number the
# practice reports has to be at least that. A record anchored to the launch would read
# about zero and fail here.
INSTALL_AGO_S = 60

MODIFIER_ALT = 1
MODIFIER_CONTROL = 2


def key(page: Page, kind: str, name: str, code: str, virtual: int, modifiers: int = 0) -> None:
    """One real key event through the browser's input pipeline."""
    page.send(
        "Input.dispatchKeyEvent",
        {
            "type": kind,
            "key": name,
            "code": code,
            "windowsVirtualKeyCode": virtual,
            "nativeVirtualKeyCode": virtual,
            "modifiers": modifiers,
        },
    )


def hold_the_chord(page: Page, *, held_ms: int = 420) -> None:
    """Ctrl+Alt+Space, pressed together and held, as a person does it."""
    key(page, "keyDown", "Control", "ControlLeft", 17, MODIFIER_CONTROL)
    key(page, "keyDown", "Alt", "AltLeft", 18, MODIFIER_CONTROL | MODIFIER_ALT)
    key(page, "keyDown", " ", "Space", 32, MODIFIER_CONTROL | MODIFIER_ALT)
    time.sleep(held_ms / 1000)
    key(page, "keyUp", " ", "Space", 32, MODIFIER_CONTROL | MODIFIER_ALT)
    key(page, "keyUp", "Alt", "AltLeft", 18, MODIFIER_CONTROL)
    key(page, "keyUp", "Control", "ControlLeft", 17)


def say(page: Page, sentence: str) -> None:
    """Type a sentence into the box and press Enter, with keys rather than with the API."""
    page.evaluate("document.getElementById('ask').scrollIntoView({block: 'center'})")
    page.mouse_click("#ask")
    page.send("Input.insertText", {"text": sentence})
    key(page, "keyDown", "Enter", "Enter", 13)
    key(page, "keyUp", "Enter", "Enter", 13)


def wait_for(predicate: Any, *, timeout: float = 20.0, what: str = "") -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.05)
    raise AssertionError(f"timed out waiting for {what or 'the page'}")


def state_of(url: str) -> dict[str, Any]:
    with urllib.request.urlopen(url + "api/practice", timeout=5) as answer:
        return json.loads(answer.read())


@pytest.fixture()
def served(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[setup.SetupServer, str]]:
    """A practice server whose install stamp is a minute old, and no key in the environment."""
    folder = tmp_path / "state"
    folder.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("DRISHTI_STATE_DIR", str(folder))
    for vendor in ("OPENROUTER_API_KEY", "GROQ_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.delenv(vendor, raising=False)
    stamp = datetime.now().astimezone() - timedelta(seconds=INSTALL_AGO_S)
    (folder / "installed-at").write_text(stamp.isoformat(timespec="seconds") + "\n", encoding="utf-8")
    canvas = practice.Practice()
    page = setup.SetupServer(practice=canvas, token="practice-token", mode="practice")
    url = page.start()
    try:
        yield page, url
    finally:
        page.stop()


@pytest.fixture(scope="module")
def browser() -> Iterator[Chrome]:
    reason = reason_to_skip(BROWSER_SAYS)
    if reason is not None:
        pytest.skip(reason)
    chrome = Chrome.launch()
    try:
        yield chrome
    finally:
        chrome.close()


def test_a_person_can_finish_the_practice_with_keys_and_clicks(
    browser: Chrome, served: tuple[setup.SetupServer, str]
) -> None:
    page, url = served
    tab = Page(browser.page_ws_url("about:blank"))
    started = time.monotonic()
    try:
        # A phone, because that is the screen this page is designed for: 420 by 900 CSS
        # pixels at twice the density.
        tab.send(
            "Emulation.setDeviceMetricsOverride",
            {"width": 420, "height": 900, "deviceScaleFactor": 2, "mobile": True},
        )
        tab.navigate(url + "practice")

        # The page is the one we drew, and it says what it is before anything is pressed.
        assert tab.evaluate("document.querySelectorAll('[data-control]').length") == 3
        assert state_of(url)["phase"] == "hold"

        # 1. The three keys, held in our own window.
        hold_the_chord(tab)
        wait_for(lambda: state_of(url)["chord"] is not None, what="the chord to register")
        assert state_of(url)["phase"] == "say"

        # 2. A sentence, typed as keys, and the press the page carries out for it.
        for sentence, task in (
            ("tick practice done", "tick"),
            ("type hello into the practice note", "type"),
            ("press finish practice", "finish"),
        ):
            before = state_of(url)
            assert before["current"] == task, before
            say(tab, sentence)
            wait_for(
                lambda task=task: state_of(url)["current"] != task,
                what=f"the canvas to show {task} done",
            )

        # 3. The canvas itself shows what happened, not only the record.
        assert tab.evaluate("document.getElementById('practice-done').checked") is True
        assert tab.evaluate("document.getElementById('practice-note').value") == "hello"
        assert tab.evaluate("document.getElementById('done').classList.contains('hidden')") is False

        record = state_of(url)["record"] or {}
        assert record["done"] is True
        assert [task["line"] for task in record["tasks"]] == ['press #2', 'type #1 "hello"', 'press #3']
        assert [task["hit"] for task in record["tasks"]] == ["practice-done", "practice-note", "practice-finish"]
        assert all(task["verified"] for task in record["tasks"])
        assert record["install_source"] == "installer"
        assert float(record["seconds_install_to_first_task"]) >= INSTALL_AGO_S
        flow = round(time.monotonic() - started, 1)
        print(
            f"\npractice: install to first task {record['seconds_install_to_first_task']} s "
            f"(anchor {record['install_source']}), in practice {record['seconds_in_practice']} s, "
            f"scripted flow {flow} s, attempts {record['attempts']}, misses {record['misses']}"
        )
        assert flow < 30, "the scripted flow took longer than a person would tolerate for a practice"
    finally:
        tab.close()


def test_a_sentence_it_cannot_read_presses_nothing(browser: Chrome, served: tuple[setup.SetupServer, str]) -> None:
    """A grammar showing its limits, in the browser, without touching a control."""
    page, url = served
    tab = Page(browser.page_ws_url("about:blank"))
    try:
        tab.navigate(url + "practice")
        hold_the_chord(tab)
        wait_for(lambda: state_of(url)["chord"] is not None, what="the chord to register")
        say(tab, "open notepad and type the shopping list")
        wait_for(lambda: "knows three sentences" in state_of(url)["refusal"], what="the refusal")
        assert tab.evaluate("document.getElementById('practice-done').checked") is False
        assert tab.evaluate("document.getElementById('practice-note').value") == ""
        assert state_of(url)["current"] == "tick"
    finally:
        tab.close()
