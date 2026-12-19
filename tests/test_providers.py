"""The programmatic route, and the promise that it never becomes a click.

The mechanism is proved against a page with the same two controls the real one has: a
cell box and a grid. What is not proved here is Google's own markup, and the provider
says so in the sentence it returns when it cannot find the controls.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from drishti.providers import base, web_sheet

FIXTURE = """<!doctype html>
<html><body>
<input id="t-name-box" aria-label="Name Box">
<div id="t-grid" contenteditable="true" tabindex="0"></div>
</body></html>
"""

NO_BOX = """<!doctype html>
<html><body><p>please sign in</p></body></html>
"""

# The same two controls, added by the page a moment after it is handed over: what a
# browser does when it hands back a page before it has finished loading.
LATE_FIXTURE = """<!doctype html>
<html><body>
<script>
setTimeout(() => {
  const box = document.createElement("input");
  box.id = "t-name-box";
  document.body.appendChild(box);
  const grid = document.createElement("div");
  grid.id = "t-grid";
  grid.contentEditable = "true";
  grid.tabIndex = 0;
  document.body.appendChild(grid);
}, 400);
</script>
</body></html>
"""


def _page(tmp_path: Path, html: str) -> Any:
    from drishti.browser import cdp

    path = tmp_path / "sheet.html"
    path.write_text(html, encoding="utf-8")
    return cdp.open_page(f"file://{path}", headless=True)


def test_a_page_that_is_not_loaded_yet_is_waited_for(tmp_path: Path) -> None:
    """The page hands over before it has its controls; that is not "not a sheet"."""
    from drishti.browser import cdp

    if not cdp.available():
        pytest.skip("no Chrome on this machine")
    chrome, page = _page(tmp_path, LATE_FIXTURE)
    try:
        answer = web_sheet.append_rows(
            "file:///ignored", [["one", "two"]], first_cell="A2", page=page
        )
        assert answer.ok, answer.said
    finally:
        try:
            page.close()
            chrome.close()
        except Exception:
            pass


def test_a_row_lands_in_the_grid_and_is_read_back(tmp_path: Path) -> None:
    from drishti.browser import cdp

    if not cdp.available():
        pytest.skip("no Chrome on this machine")
    chrome, page = _page(tmp_path, FIXTURE)
    try:
        answer = web_sheet.append_rows(
            "file:///ignored", [["one", "two"], ["three", "four"]], first_cell="A2", page=page
        )
        assert answer.ok, answer.said
        assert "2 row(s) at A2" in answer.said
        assert page.value_of("#t-name-box") == "A2"
        assert "one\ttwo" in str(page.evaluate("document.querySelector('#t-grid').textContent"))
    finally:
        page.close()
        chrome.close()


DOC_FIXTURE = (
    '<!doctype html><html><body>'
    '<div id="docs-editor" contenteditable="true" tabindex="0">first line</div>'
    "</body></html>"
)


def test_text_is_appended_to_a_document_and_read_back(tmp_path: Path) -> None:
    from drishti.browser import cdp
    from drishti.providers import web_doc

    if not cdp.available():
        pytest.skip("no Chrome on this machine")
    chrome, page = _page(tmp_path, DOC_FIXTURE)
    try:
        answer = web_doc.append_text("file:///ignored", "second line", page=page)
        assert answer.ok, answer.said
        body = str(page.evaluate("document.querySelector('#docs-editor').textContent"))
        assert "second line" in body
        assert "first line" in body
    finally:
        page.close()
        chrome.close()


def test_a_document_with_no_body_is_refused_and_nothing_is_typed(tmp_path: Path) -> None:
    from drishti.browser import cdp
    from drishti.providers import web_doc

    if not cdp.available():
        pytest.skip("no Chrome on this machine")
    chrome, page = _page(tmp_path, NO_BOX)
    try:
        answer = web_doc.append_text("file:///ignored", "text", page=page)
        assert not answer.ok
        assert "no document body" in answer.said
    finally:
        page.close()
        chrome.close()


def test_a_document_line_is_served_without_touching_the_client(monkeypatch: Any) -> None:
    from drishti.engine import commands as c
    from drishti.engine.sink import ClientSink

    seen: dict[str, Any] = {}

    class Fake:
        name = "fake-docs"

        def serve(self, request: dict[str, Any]) -> base.Answer:
            seen.update(request)
            return base.Answer(True, "added 8 characters to the document")

    monkeypatch.setattr("drishti.providers.for_topic", lambda topic: Fake())
    cmd = c.parse_line('doc append "https://docs.google.com/document/d/x" "line one"', width=1280, height=800)
    assert isinstance(cmd, c.Command)
    sink = ClientSink.__new__(ClientSink)
    result = __import__("asyncio").run(ClientSink._serve(sink, cmd))
    assert result.error is None
    assert seen["url"] == "https://docs.google.com/document/d/x"
    assert seen["text"] == "line one"


def test_a_page_with_no_cell_box_is_refused_in_words(tmp_path: Path) -> None:
    from drishti.browser import cdp

    if not cdp.available():
        pytest.skip("no Chrome on this machine")
    chrome, page = _page(tmp_path, NO_BOX)
    try:
        answer = web_sheet.append_rows("file:///ignored", [["one"]], first_cell="A2", page=page)
        assert not answer.ok
        assert "no cell box" in answer.said
    finally:
        page.close()
        chrome.close()


def test_a_row_with_no_cell_is_refused_rather_than_guessed(tmp_path: Path) -> None:
    """The request is answered before the browser is asked about.

    On a machine with no Chrome this used to answer "this computer has no Chrome to open
    the sheet in" - a different cause, told confidently. The macos lane of run
    50420176268 failed on that sentence.
    """
    answer = web_sheet.append_rows("file:///ignored", [["one"]], first_cell="")
    assert not answer.ok
    assert "needs the cell to start at" in answer.said
    assert "Chrome" not in answer.said


GRIDLESS = """<!doctype html>
<html><body>
<input id="t-name-box" aria-label="Name Box">
<p>the grid is still coming</p>
</body></html>
"""


def test_a_page_with_no_grid_is_refused_for_that_reason(tmp_path: Path) -> None:
    """A missing grid is not "the row did not land".

    Reading a grid that was not there either raised inside the provider or came back as
    "the row was typed but the page does not show it", which names the wrong cause for a
    grid the page never had.
    """
    from drishti.browser import cdp

    if not cdp.available():
        pytest.skip("no Chrome on this machine")
    chrome, page = _page(tmp_path, GRIDLESS)
    try:
        answer = web_sheet.append_rows("file:///ignored", [["one"]], first_cell="A2", page=page)
        assert not answer.ok
        assert "no grid" in answer.said
        assert "does not show it" not in answer.said
    finally:
        page.close()
        chrome.close()


def test_no_rows_is_a_refusal_not_an_empty_success() -> None:
    assert not web_sheet.append_rows("file:///ignored", [], first_cell="A2").ok


def test_the_provider_names_itself() -> None:
    assert web_sheet.BrowserSheets().name == "browser-sheets"
    assert base.Answer.refused("no").ok is False


def test_a_sheet_line_is_served_without_touching_the_client(monkeypatch: Any) -> None:
    """The whole claim: a row into a sheet never becomes a click."""
    from drishti.engine import commands as c
    from drishti.engine.sink import ClientSink

    seen: dict[str, Any] = {}

    class Fake:
        name = "fake-sheets"

        def serve(self, request: dict[str, Any]) -> base.Answer:
            seen.update(request)
            return base.Answer(True, "added 1 row at A2", {"cell": "A2"})

    monkeypatch.setattr("drishti.providers.for_topic", lambda topic: Fake())
    cmd = c.parse_line(
        'sheet append "https://docs.google.com/spreadsheets/d/x" "A2" "one\ttwo"', width=1280, height=800
    )
    assert isinstance(cmd, c.Command)
    sink = ClientSink.__new__(ClientSink)  # _serve uses no session at all
    result = __import__("asyncio").run(ClientSink._serve(sink, cmd))
    assert result.error is None
    assert result.observed["did"] == "added 1 row at A2"
    assert seen["rows"] == [["one", "two"]]
    assert seen["cell"] == "A2"


def test_a_provider_that_is_not_wired_is_named_rather_than_clicked(monkeypatch: Any) -> None:
    from drishti.engine import commands as c
    from drishti.engine.sink import ClientSink

    monkeypatch.setattr("drishti.providers.for_topic", lambda topic: None)
    cmd = c.parse_line('sheet append "https://example.com/s" "A2" "one"', width=1280, height=800)
    sink = ClientSink.__new__(ClientSink)
    result = __import__("asyncio").run(ClientSink._serve(sink, cmd))
    assert result.error is not None
    assert "no provider is wired for sheet" in result.error
