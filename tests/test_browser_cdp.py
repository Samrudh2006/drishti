"""The browser resolver, against a real headless Chromium.

These are not mocked: Chrome is launched, a page is loaded, the DOM is read, and
the click and the keystrokes go through the browser's own input pipeline. If any
of that stops working, these tests fail on a machine with Chrome installed.
"""

from __future__ import annotations

import json
from typing import Iterator

import pytest

from drishti.browser.cdp import BrowserUnavailable, CdpError, Chrome, Page, available, find_browser
from drishti.browser.act import execute
from drishti.structure.elements import Action, ActionError, Snapshot, parse_action

PAGE = """<!doctype html>
<html><body>
  <h1>Drishti test page</h1>
  <button id="go" onclick="document.getElementById('out').textContent='clicked'">Go</button>
  <p id="out">idle</p>
  <input id="q" placeholder="Search">
  <textarea id="notes"></textarea>
  <div id="hidden" style="display:none"><button id="ghost">Ghost</button></div>
  <ul><li>first</li><li>second</li></ul>
  <a id="link" href="#somewhere">Somewhere</a>
</body></html>"""


pytestmark = pytest.mark.skipif(not available(), reason="no Chromium on this machine")


def index_of(snapshot: Snapshot, name: str, kind: str = "click") -> int:
    """The number the model would see for an element with this name."""
    for index in range(1, len(snapshot) + 1):
        try:
            if kind == "scroll":
                element = snapshot.locate(index)
            else:
                element = snapshot.resolve(Action(kind, index, "x" if kind == "type" else ""))
        except ActionError:
            continue
        if element.name == name:
            return index
    raise AssertionError(f"no {kind}-able element named {name!r} in {snapshot.render()}")


@pytest.fixture(scope="module")
def browser() -> Iterator[Chrome]:
    chrome = Chrome.launch()
    yield chrome
    chrome.close()


@pytest.fixture()
def page(browser: Chrome) -> Iterator[Page]:
    tab = Page(browser.page_ws_url("about:blank"))
    tab.navigate("data:text/html," + PAGE)
    yield tab
    tab.close()


def test_it_finds_the_browser_that_is_installed() -> None:
    assert find_browser()


def test_the_page_is_read_as_our_element_vocabulary(page: Page) -> None:
    elements = page.elements()
    roles = {(element.role, element.name) for element in elements}
    assert ("button", "Go") in roles
    assert ("edit", "Search") in roles
    assert ("text", "Drishti test page") in roles


def test_an_element_carries_a_selector_that_finds_it_again(page: Page) -> None:
    button = next(e for e in page.elements() if e.name == "Go")
    assert button.eid == "#go"
    assert button.rect is not None and not button.rect.is_empty()


def test_a_hidden_element_is_not_in_the_vocabulary(page: Page) -> None:
    names = {element.name for element in page.elements()}
    assert "Ghost" not in names


def test_a_click_through_the_protocol_changes_the_page(page: Page) -> None:
    page.click("#go")
    assert page.evaluate("document.getElementById('out').textContent") == "clicked"


def test_a_click_uses_input_events_not_a_window_activation(page: Page) -> None:
    page.sent.clear()
    page.click("#go")
    assert "Input.dispatchMouseEvent" in page.sent
    # Nothing that could raise or activate the window is ever sent.
    assert not any("activate" in method.lower() or "focus" in method.lower() for method in page.sent)


def test_typing_through_the_protocol_reaches_the_field(page: Page) -> None:
    page.type_text("#q", "hyderabad weather")
    assert page.value_of("#q") == "hyderabad weather"


def test_typing_into_a_textarea_works(page: Page) -> None:
    page.type_text("#notes", "first line")
    assert page.value_of("#notes") == "first line"


def test_the_vocabulary_numbers_the_elements_and_resolves_them(page: Page) -> None:
    snapshot = Snapshot(page.elements())
    text = snapshot.render()
    assert "[1]" in text
    assert "button" in text and "Go" in text
    index = index_of(snapshot, "Go")
    assert snapshot.resolve(Action("click", index)).eid == "#go"


def test_an_action_from_the_model_clicks_the_right_element(page: Page) -> None:
    snapshot = Snapshot(page.elements())
    index = index_of(snapshot, "Go")
    result = execute(page, snapshot, parse_action(f"click({index})"))
    assert result["did"] == "click"
    assert result["selector"] == "#go"
    assert page.evaluate("document.getElementById('out').textContent") == "clicked"


def test_an_action_from_the_model_types_into_the_right_field(page: Page) -> None:
    snapshot = Snapshot(page.elements())
    index = index_of(snapshot, "Search", "type")
    execute(page, snapshot, parse_action(f'type({index}, "chennai weather")'))
    assert page.value_of("#q") == "chennai weather"


def test_an_action_the_page_cannot_take_is_refused_before_anything_happens(page: Page) -> None:
    snapshot = Snapshot(page.elements())
    index = index_of(snapshot, "Go")
    with pytest.raises(ActionError):
        execute(page, snapshot, Action("type", index, "nope"))


def test_an_action_from_an_old_snapshot_is_refused(page: Page) -> None:
    first = Snapshot(page.elements())
    page.navigate("data:text/html,<button id='other'>Other</button>")
    second = Snapshot(page.elements())
    with pytest.raises(ActionError, match="read it again"):
        execute(page, second, Action("click", 1), token=first.token)


def test_an_unsupported_action_says_what_is_supported(page: Page) -> None:
    snapshot = Snapshot(page.elements())
    with pytest.raises(ActionError, match="cannot toggle"):
        execute(page, snapshot, Action("toggle", 1))


def test_clicking_something_that_is_not_there_is_an_error(page: Page) -> None:
    with pytest.raises(CdpError, match="no element matches"):
        page.click("#nothing-here")


def test_scrolling_brings_an_element_into_view(page: Page) -> None:
    page.navigate("data:text/html,<div style='height:3000px'>tall</div><button id='far'>Far</button>")
    snapshot = Snapshot(page.elements())
    index = index_of(snapshot, "Far", "scroll")
    execute(page, snapshot, Action("scroll", index))
    assert page.evaluate("window.scrollY") > 0


def test_a_browser_that_is_not_there_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    import drishti.browser.cdp as cdp

    monkeypatch.setattr(cdp, "find_browser", lambda: None)
    with pytest.raises(BrowserUnavailable, match="no Chromium"):
        Chrome.launch()


def test_the_browser_reports_its_version(browser: Chrome) -> None:
    assert "Chrome" in json.dumps(browser.version)


def test_the_cli_reads_a_page_and_clicks_through_it(capsys: pytest.CaptureFixture[str]) -> None:
    from drishti.cli import main

    url = "data:text/html,<button id='go' onclick=\"document.title='clicked'\">Go</button><input id='q' placeholder='Search'>"
    assert main(["browser", "--url", url, "--action", "click(1)"]) == 0
    out = capsys.readouterr().out
    assert '[1] button "Go" (click)' in out
    assert "did click on #go (Go)" in out
