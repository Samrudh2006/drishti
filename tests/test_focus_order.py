"""The order Tab moves in is the order the page reads in.

This is the measurement behind the scorecard's focus-order row. The expected order
is not written down by hand: it is read off the page, by where each control sits on
the screen - top to bottom, and left to right within a row - which is the order a
person's eye takes them in. The measured order is what Tab actually does.

Both pages are measured, and both are measured the same way, so a control that is
added to a page without a thought for where it lands shows up here rather than in
somebody's afternoon.

The check can fail, and the last test proves it: a control moved visually with a
transform keeps its place in the document, so the page now reads in one order and
the keyboard moves in another. The check has to name the first control that
disagrees.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterator

import pytest

from drishti.browser.cdp import Chrome, Page, available
from drishti.client import practice, setup
from tests import keyboard_probe as keyboard
from tests import scorecard_rows
from tests.browser_probe import probe, reason_to_skip

pytestmark = pytest.mark.skipif(not available(), reason="no Chromium on this machine")

BROWSER_SAYS = probe(Chrome.launch) if available() else "no Chromium on this machine"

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
    folder = tmp_path / "state"
    folder.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("DRISHTI_STATE_DIR", str(folder))
    for vendor in ("OPENROUTER_API_KEY", "GROQ_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.delenv(vendor, raising=False)
    page = setup.SetupServer(practice=practice.Practice(), token="focus-token", mode="practice")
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


def focus_order(page: Page) -> dict[str, Any]:
    """What the page reads as, what Tab does, and the first place the two disagree."""
    found = keyboard.settle(page)
    expected = keyboard.visual_order(found)
    actual = keyboard.tab_order(page, len(found) + 2)
    missing = [label for label in expected if label not in actual]
    extra = [label for label in actual if label not in expected]
    repeated = sorted({label for label in actual if actual.count(label) > 1})
    mismatch: list[str] = []
    for index, (want, got) in enumerate(zip(expected, actual)):
        if want != got:
            mismatch.append(f"position {index + 1}: the page reads {want}, Tab went to {got}")
            break
    return {
        "expected": expected,
        "actual": actual,
        "missing": missing,
        "extra": extra,
        "repeated": repeated,
        "mismatch": mismatch,
        "rows": found,
    }


def describe(result: dict[str, Any], where: str) -> str:
    if result["mismatch"]:
        return f"{where}: " + "; ".join(result["mismatch"])
    if result["missing"]:
        return f"{where}: Tab never reached " + ", ".join(result["missing"])
    if result["extra"]:
        return f"{where}: Tab reached " + ", ".join(result["extra"]) + ", which the page does not show"
    if result["repeated"]:
        return f"{where}: Tab visited " + ", ".join(result["repeated"]) + " more than once"
    return f"{where}: {len(result['expected'])} controls, in the order the page reads"


def test_focus_follows_the_page_on_the_first_run_screen(browser: Chrome, served: tuple[setup.SetupServer, str]) -> None:
    _, url = served
    tab = open_page(browser, url)
    try:
        # The disclosures are opened first, so the controls behind them are on screen
        # and the order the page reads in includes them, as the order Tab moves does.
        keyboard.open_disclosures(tab)
        result = focus_order(tab)
        print(f"\nfirst run: {result['expected']}")
        stated = scorecard_rows.counts(
            "F3", r"(\d+) controls on the first-run page and (\d+) on the practice page"
        )[0]
        assert len(result["expected"]) == stated, (
            f"the first-run page drew {len(result['expected'])} controls and the F3 row says "
            f"{stated}: move the row with the page, in docs/SCORECARD.md"
        )
        assert result["missing"] == [] and result["extra"] == [] and result["repeated"] == [], describe(
            result, "the first-run page"
        )
        assert result["actual"] == result["expected"], describe(result, "the first-run page")
    finally:
        tab.close()


def test_focus_follows_the_page_on_the_practice_screen(browser: Chrome, served: tuple[setup.SetupServer, str]) -> None:
    _, url = served
    tab = open_page(browser, url + "practice")
    try:
        result = focus_order(tab)
        print(f"\npractice: {result['expected']}")
        stated = scorecard_rows.counts(
            "F3", r"(\d+) controls on the first-run page and (\d+) on the practice page"
        )[1]
        assert len(result["expected"]) == stated, (
            f"the practice page drew {len(result['expected'])} controls and the F3 row says "
            f"{stated}: move the row with the page, in docs/SCORECARD.md"
        )
        assert result["missing"] == [] and result["extra"] == [] and result["repeated"] == [], describe(
            result, "the practice page"
        )
        assert result["actual"] == result["expected"], describe(result, "the practice page")
    finally:
        tab.close()


def test_the_check_fails_when_a_control_is_moved_out_of_the_order(
    browser: Chrome, served: tuple[setup.SetupServer, str]
) -> None:
    """The proof this measurement can fail.

    `position: fixed` takes the button out of the flow and pins it to the top of the
    window while leaving it last in the document. The page now reads in one order and
    the keyboard still moves in the other, which is the failure a person with a
    keyboard meets as a jump to the bottom of the screen and back.
    """
    _, url = served
    tab = open_page(browser, url)
    try:
        # The same page state the measurement uses: the disclosures opened, focus where
        # the browser left it, so the two orders are comparable before the control moves.
        keyboard.open_disclosures(tab)
        before = focus_order(tab)
        assert before["actual"] == before["expected"], describe(before, "the first-run page")

        tab.evaluate(
            """(() => {
              const done = document.getElementById('done');
              done.style.position = 'fixed';
              done.style.top = '0px';
              done.style.left = '0px';
              return true;
            })()"""
        )
        after = focus_order(tab)
        assert after["actual"] != after["expected"], "moving a control to the top of the screen changed nothing"
        assert "done" in describe(after, "the broken first-run page"), describe(after, "the broken first-run page")
    finally:
        tab.close()
