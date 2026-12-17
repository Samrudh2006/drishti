"""The browser resolver, against a real headless Chromium.

These are not mocked: Chrome is launched, a page is loaded, the DOM is read, and
the click and the keystrokes go through the browser's own input pipeline. If any
of that stops working, these tests fail on a machine with Chrome installed.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterator

import pytest

from drishti.browser.cdp import BrowserUnavailable, CdpError, Chrome, Page, available, find_browser
from tests.browser_probe import probe, reason_to_skip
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

# A browser that is installed but will not start is this machine's condition, not
# the product's, so the fixture skips with the browser's own words. Asking once
# here keeps that from costing every test in the module a launch attempt.
BROWSER_SAYS = probe(Chrome.launch) if available() else "no Chromium on this machine"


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
    reason = reason_to_skip(BROWSER_SAYS)
    if reason is not None:
        pytest.skip(reason)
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


def test_the_default_click_sends_no_mouse_event_at_all(page: Page) -> None:
    """The DOM click is the default because a mouse press makes Chrome activate."""
    page.sent.clear()
    result = page.click("#go")
    assert result["mode"] == "dom"
    assert "Input.dispatchMouseEvent" not in page.sent
    assert page.evaluate("document.getElementById('out').textContent") == "clicked"


def test_the_mouse_path_is_still_there_when_it_is_asked_for(page: Page) -> None:
    page.sent.clear()
    result = page.click("#go", mode="mouse")
    assert result["mode"] == "mouse"
    assert "Input.dispatchMouseEvent" in page.sent
    assert page.evaluate("document.getElementById('out').textContent") == "clicked"


def test_a_no_op_click_does_not_fall_back_to_the_mouse(page: Page) -> None:
    """Nothing changed, but the element has no pointer listener, so the DOM click
    was the whole job - falling back would steal the user's focus for nothing."""
    page.navigate("data:text/html,<button id='noop' onclick=\"void 0\">Nothing</button>")
    result = page.click("#noop", mode="auto")
    assert result["mode"] == "dom"
    assert result["fell_back"] is False
    assert result.get("inert") is True


def test_auto_stays_on_the_dom_path_when_the_click_did_something(page: Page) -> None:
    result = page.click("#go", mode="auto")
    assert result["mode"] == "dom"
    assert result["fell_back"] is False


def test_a_dom_click_on_something_that_is_not_there_is_an_error(page: Page) -> None:
    with pytest.raises(CdpError, match="no element matches"):
        page.click("#nothing", mode="dom")


def test_an_action_reports_which_click_path_it_used(page: Page) -> None:
    snapshot = Snapshot(page.elements())
    index = index_of(snapshot, "Go")
    result = execute(page, snapshot, Action("click", index))
    assert result["mode"] == "dom"
    assert result["fell_back"] is False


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


def test_the_cli_reads_a_page_and_clicks_through_it(
    capsys: pytest.CaptureFixture[str], browser: Chrome
) -> None:
    # `browser` is here for its skip: the CLI starts a browser of its own, and a
    # machine whose browser will not start must not report that as the CLI's fault.
    from drishti.cli import main

    url = "data:text/html,<button id='go' onclick=\"document.title='clicked'\">Go</button><input id='q' placeholder='Search'>"
    assert main(["browser", "--url", url, "--action", "click(1)"]) == 0
    out = capsys.readouterr().out
    assert '[1] button "Go" (click)' in out
    assert "did click on #go (Go)" in out


def test_a_checkbox_is_clicked_through_the_dom_and_stays_checked(page: Page) -> None:
    """A toggle changes state without mutating the DOM, so it must not look like a no-op."""
    page.navigate("data:text/html,<input id='cb' type='checkbox'>")
    result = page.click("#cb", mode="auto")
    assert result["mode"] == "dom"
    assert page.evaluate("document.getElementById('cb').checked") is True


def test_an_element_that_needs_real_pointer_events_gets_the_mouse_path(page: Page) -> None:
    page.navigate("data:text/html,<div id='p' style='width:80px;height:40px' onpointerdown=\"this.dataset.hit='1'\">p</div>")
    result = page.click("#p", mode="auto")
    assert result["mode"] == "mouse"
    assert page.evaluate("document.getElementById('p').dataset.hit") == "1"


def test_the_click_paths_by_element_type(page: Page) -> None:
    """The measured rule: what the DOM click covers, and what it does not."""
    cases = {
        "<button id='t' onclick=\"this.dataset.hit='1'\">b</button>": "dom",
        "<input id='t' type='checkbox'>": "dom",
        "<details><summary id='t'>open</summary>x</details>": "dom",
        "<div id='t' style='width:60px;height:30px' onmousedown=\"this.dataset.hit='1'\">m</div>": "mouse",
        "<div id='t' style='width:60px;height:30px' onpointerdown=\"this.dataset.hit='1'\">p</div>": "mouse",
        # Inert: nothing to change and no pointer listener, so no reason to click
        # with the mouse and steal the user's focus.
        "<span id='t'>label</span>": "dom",
    }
    import urllib.parse

    for html, expected in cases.items():
        page.navigate("data:text/html," + urllib.parse.quote(html))
        assert page.click("#t", mode="auto")["mode"] == expected, html


def test_a_click_on_something_inert_stays_on_the_dom_path(page: Page) -> None:
    page.navigate("data:text/html,<span id='t'>just a label</span>")
    result = page.click("#t", mode="auto")
    assert result["mode"] == "dom"
    assert result.get("inert") is True


def _fake_browser(tmp_path: Path) -> Path:
    """A stand-in browser for this platform: it never opens its port.

    A shell script is not a Windows program, and Windows says so with WinError 193
    ("not a valid Win32 application") before the test can prove anything about the
    message. So the fake is written in the form the platform can run: a .bat there,
    a shell script here.
    """
    import os
    import stat
    import sys

    if sys.platform == "win32":
        fake = tmp_path / "fakechrome.bat"
        fake.write_text(
            "@echo off\r\n"
            'if "%~1"=="--version" (\r\n'
            "  echo FakeChrome 1.2.3\r\n"
            "  exit /b 0\r\n"
            ")\r\n"
            "echo error: libnss3.so: cannot open shared object file 1>&2\r\n"
            "ping -n 11 127.0.0.1 >nul\r\n",
            encoding="utf-8",
        )
        return fake
    fake = tmp_path / "fakechrome"
    fake.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "--version" ]; then echo "FakeChrome 1.2.3"; exit 0; fi\n'
        'echo "error: libnss3.so: cannot open shared object file" >&2\n'
        "exec sleep 10\n",  # exec, so killing the browser kills the wait too
        encoding="utf-8",
    )
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
    if not os.access(fake, os.X_OK):  # a box with noexec /tmp is not a failure of this test
        pytest.skip("this filesystem will not run a script from /tmp")
    return fake


def test_a_browser_that_never_opens_its_port_says_why(tmp_path: Path) -> None:
    """The failure has to name the browser, its version and its own complaint.

    "The port never opened" is not a diagnosis. The executable path, what
    `--version` says and the first lines of the browser's own stderr are what make
    the next red run readable, and none of them were kept before.
    """
    fake = _fake_browser(tmp_path)
    with pytest.raises(BrowserUnavailable) as raised:
        Chrome.launch(executable=str(fake), timeout=1.0)
    message = str(raised.value)
    if "not a valid Win32 application" in message or "WinError 193" in message:
        # The platform refused to run the stand-in at all: that is the fake, not
        # the message this test is about.
        pytest.skip(f"this platform will not run the stand-in browser: {message}")
    assert str(fake) in message, message
    assert "FakeChrome 1.2.3" in message, message
    assert "libnss3" in message, message
