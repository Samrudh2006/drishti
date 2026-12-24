"""Every control on the two pages a first run meets, reached with the keyboard alone.

This is the measurement behind the scorecard's keyboard-reach row, and it is the
only place in the tree that answers the question at all: a page can look right,
type right and still be unusable to somebody who cannot use a pointer.

What is measured: every visible, enabled control on the first-run page and on the
practice page is reached by pressing Tab, and is operated with the key its own kind
is operated with - Enter for a button or a link, Space for a checkbox, characters
for a text field. No pointer event is dispatched, and the page is asserted to have
seen none.

Why the check can fail, and is proved to here: `keyboard_probe.controls` lists a
control even when it has been taken out of the tab order, so `tabindex="-1"` on a
button makes it *unreachable* rather than invisible to the measurement. The last
test in this file breaks the page that way on purpose and asserts the check says so.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterator

import pytest

from drishti.browser.cdp import Chrome, Page, available
from drishti.client import practice, setup
from tests import keyboard_probe as keyboard
from tests import scorecard_rows
from tests.browser_probe import probe, reason_to_skip

pytestmark = pytest.mark.skipif(not available(), reason="no Chromium on this machine")

BROWSER_SAYS = probe(Chrome.launch) if available() else "no Chromium on this machine"

# A phone, because that is the screen these pages are designed for: 420 by 900 CSS
# pixels at twice the density, the same window the practice browser test uses.
PHONE = {"width": 420, "height": 900, "deviceScaleFactor": 2, "mobile": True}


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


@pytest.fixture()
def served(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[setup.SetupServer, str]]:
    """One server carrying both pages, and no model key in the environment."""
    folder = tmp_path / "state"
    folder.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("DRISHTI_STATE_DIR", str(folder))
    for vendor in ("OPENROUTER_API_KEY", "GROQ_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.delenv(vendor, raising=False)
    # The sentence box is disabled until the page's own state says the chord has been
    # held - `render` sets `disabled = !s.chord || !s.current` - which is right: a person
    # who has not held it cannot type there either. The fixture holds it, so the box the
    # test types into is a box a person can type into. Without this the test passed only
    # when it typed before the page's first render landed, and failed about one run in
    # four once another browser test had warmed the session.
    page_practice = practice.Practice()
    page_practice.hold(list(practice.CHORD), 900.0)
    page = setup.SetupServer(practice=page_practice, token="keyboard-token", mode="practice")
    url = page.start()
    try:
        yield page, url
    finally:
        page.stop()


def open_page(browser: Chrome, url: str) -> Page:
    tab = Page(browser.page_ws_url("about:blank"))
    tab.send("Emulation.setDeviceMetricsOverride", PHONE)
    tab.navigate(url)
    return tab


def test_every_control_on_the_first_run_page_is_reachable_with_the_keyboard(
    browser: Chrome, served: tuple[setup.SetupServer, str]
) -> None:
    _, url = served
    tab = open_page(browser, url)
    try:
        # The key row and the scripted preview live behind disclosures on purpose. The
        # guarantee is that a keyboard reaches them after opening the disclosure, so the
        # page is put in that state first, with the keyboard.
        opened = keyboard.open_disclosures(tab)
        assert opened, "the first-run page has disclosures and none of them opened with the keyboard"
        result = keyboard.reach(tab)
        stated = scorecard_rows.counts("F2", r"(\d+) of \d+ and (\d+) of \d+")[0]
        assert len(result["controls"]) == stated, (
            f"the first-run page drew {len(result['controls'])} controls and the F2 row says "
            f"{stated}: move the row with the page, in docs/SCORECARD.md"
        )
        print(
            f"\nfirst run: {len(result['controls'])} controls, {len(result['visited'])} reached, pointers {result['pointers']}"
        )
        assert result["unreachable"] == [], keyboard.describe(result, "the first-run page")
        assert result["unoperated"] == [], keyboard.describe(result, "the first-run page")
        assert result["pointers"] == 0, keyboard.describe(result, "the first-run page")
        assert result["visited"] == result["controls"], keyboard.describe(result, "the first-run page")
    finally:
        tab.close()


def test_every_control_on_the_practice_page_is_reachable_with_the_keyboard(
    browser: Chrome, served: tuple[setup.SetupServer, str]
) -> None:
    """The practice page, which used to be one control short of this.

    It was measured as 5 of 6 first: the checkbox could be reached and not toggled,
    because the page cancelled every Space keydown at window level to keep the chord
    from scrolling. The page now lets a control take its own Space, and this is the
    measurement that says so. It is a real assertion, not a marker to delete.
    """
    _, url = served
    tab = open_page(browser, url + "practice")
    try:
        result = keyboard.reach(tab)
        print(
            f"\npractice: {len(result['controls'])} controls, {len(result['visited'])} reached, "
            f"dead: {[bad['label'] for bad in result['unoperated']]}, pointers {result['pointers']}"
        )
        stated = scorecard_rows.counts("F2", r"(\d+) of \d+ and (\d+) of \d+")[1]
        assert len(result["controls"]) == stated, (
            f"the practice page drew {len(result['controls'])} controls and the F2 row says "
            f"{stated}: move the row with the page, in docs/SCORECARD.md"
        )
        assert result["unreachable"] == [], keyboard.describe(result, "the practice page")
        assert result["unoperated"] == [], keyboard.describe(result, "the practice page")
        assert result["pointers"] == 0, keyboard.describe(result, "the practice page")
        assert result["visited"] == result["controls"], keyboard.describe(result, "the practice page")
    finally:
        tab.close()


def test_space_still_cannot_scroll_the_page(browser: Chrome, served: tuple[setup.SetupServer, str]) -> None:
    """The half of the old behaviour that has to survive the fix.

    The Space keydown is cancelled on the page so the chord does not scroll it. That
    was right; cancelling it everywhere was what broke the keyboard. This holds the
    first half down, so a later change that simply drops the cancellation is caught
    here rather than by somebody watching the page jump under the chord.
    """
    _, url = served
    tab = open_page(browser, url + "practice")
    try:
        tab.evaluate(
            """(() => {
              window.__space = null;
              window.addEventListener('keydown', (event) => {
                if (event.key === ' ') window.__space = event.defaultPrevented;
              });
              document.body.focus();
              return true;
            })()"""
        )
        keyboard.press(tab, "Space")
        assert tab.evaluate("window.__space") is True, "a Space on the page body is no longer cancelled"
    finally:
        tab.close()


def test_a_space_can_be_typed_into_the_practice_sentence_box(
    browser: Chrome, served: tuple[setup.SetupServer, str]
) -> None:
    """The same defect from the other side: a sentence with a space in it.

    The cancellation also ate the space bar in the box a person types their sentence
    into, which no existing test could see because the practice test types with
    `Input.insertText` rather than with keys. This types two words the way a person
    does and reads them back.
    """
    _, url = served
    tab = open_page(browser, url + "practice")
    try:
        tab.evaluate("document.getElementById('ask').focus()")
        tab.send("Input.insertText", {"text": "tick"})
        keyboard.press(tab, "Space")
        tab.send("Input.insertText", {"text": "practice"})
        assert tab.evaluate("document.getElementById('ask').value") == "tick practice"
    finally:
        tab.close()


def test_the_check_fails_when_a_control_is_taken_out_of_the_tab_order(
    browser: Chrome, served: tuple[setup.SetupServer, str]
) -> None:
    """The proof this measurement can fail: one control loses its place, and it is named.

    `tabindex="-1"` is what a page does when it takes a control out of the keyboard's
    way. Nothing about the control changes on screen, which is exactly why a check
    that only looked at what is drawn would still pass.
    """
    _, url = served
    tab = open_page(browser, url + "practice")
    try:
        before = keyboard.reach(tab)
        assert before["unreachable"] == [], keyboard.describe(before, "the practice page")

        tab.evaluate("document.getElementById('practice-done').tabIndex = -1")

        after = keyboard.reach(tab)
        assert "practice-done" in after["unreachable"], keyboard.describe(after, "the broken practice page")
        assert "practice-done" in keyboard.describe(after, "the broken practice page")
    finally:
        tab.close()


def test_the_check_fails_when_a_control_cannot_be_operated(
    browser: Chrome, served: tuple[setup.SetupServer, str]
) -> None:
    """The second way it can fail: the control is reached, and the key does nothing.

    A button with `pointer-events` still takes Enter, so the break here is a real
    one: the click listener that a button needs is removed by making the element a
    plain block that swallows the activation, which is the shape of a div that looks
    like a button and is not one.
    """
    _, url = served
    tab = open_page(browser, url + "practice")
    try:
        # A control that is focusable and inert: reachable by Tab, and Enter does
        # nothing because the element is no longer a button.
        tab.evaluate(
            """(() => {
              const old = document.getElementById('practice-finish');
              const fake = document.createElement('div');
              fake.id = 'practice-finish';
              fake.setAttribute('tabindex', '0');
              fake.textContent = old.textContent;
              old.replaceWith(fake);
              return true;
            })()"""
        )
        after = keyboard.reach(tab)
        labels = [bad["label"] for bad in after["unoperated"]]
        assert "practice-finish" in labels, keyboard.describe(after, "the broken practice page")
    finally:
        tab.close()


def test_no_pointer_event_is_ever_dispatched(browser: Chrome, served: tuple[setup.SetupServer, str]) -> None:
    """The measurement is only about the keyboard, so the recorder must stay at zero.

    A walk that quietly fell back to a click would pass every other assertion in this
    file and measure the wrong thing, so the count is its own test rather than a line
    inside one.
    """
    _, url = served
    tab = open_page(browser, url)
    try:
        result = keyboard.reach(tab)
        assert result["pointers"] == 0, f"{result['pointers']} pointer events reached the page"
        assert result["visited"], "the walk never moved focus, so nothing was measured"
    finally:
        tab.close()
