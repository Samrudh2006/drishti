"""A row into a spreadsheet through the page the person is already signed in to.

Why not the Sheets API: it needs OAuth client credentials, and creating an account or
a credential is not something this build does on somebody's behalf. What it does have
is the session already open in their browser, which is the same permission a person
uses by hand.

The mechanism is the one a person uses, done exactly:

1. open the sheet's address in the browser the session lives in;
2. put the target cell in the sheet's own Name Box and press Enter, which is how a
   person jumps to a cell without scrolling to it;
3. insert the row as tab-separated text, which is how a paste fills cells;
4. read the cells back and compare. A row that did not land is a refusal, not a
   success with a note.

What this does not claim: that Google's own markup is what the fixture in the test
imitates. The mechanism is proved against a page with the same two controls; the live
page is unverified until it is run against one, and that is what the sentence says
when it fails.
"""

from __future__ import annotations

import time
from typing import Any

from .base import Answer

NAME = "browser-sheets"

# The controls this provider needs, by the ids the sheet's own page uses. A page
# without them is not a sheet this can write to, and it says so instead of typing
# into whatever happens to be focused.
NAME_BOX = "#t-name-box"
GRID = "#t-grid"


# How long a page is given to put its controls on screen. The browser hands over a
# page that is not always loaded: the linux (3.13) lane of run 50417011084 failed here
# because the cell box was asked for the instant the page object existed and the
# answer was "not there", which is not the same fact as "not a sheet".
READY_S = 5.0


def _wait_for_box(page: Any, selector: str, seconds: float = READY_S) -> Any:
    """The box, once the page has one; None only when the page still has none."""
    deadline = time.monotonic() + seconds
    while True:
        box = page.box_of(selector)
        if box is not None or time.monotonic() >= deadline:
            return box
        time.sleep(0.05)


def _press(page: Any, key: str, code: int) -> None:
    page.send("Input.dispatchKeyEvent", {"type": "keyDown", "key": key, "code": key, "windowsVirtualKeyCode": code})
    page.send("Input.dispatchKeyEvent", {"type": "keyUp", "key": key, "code": key, "windowsVirtualKeyCode": code})


def append_rows(
    url: str,
    rows: list[list[str]],
    *,
    first_cell: str = "",
    page: Any = None,
    chrome: Any = None,
    name_box: str = NAME_BOX,
    grid: str = GRID,
) -> Answer:
    """Append rows to the sheet at `url`, and answer with what the page shows.

    `first_cell` is the cell the row starts at (a person would write it in the Name
    Box: "A2"). Empty means the provider asks the page where the data ends, and
    refuses if the page cannot say: writing a row at a guessed cell is how a row lands
    on top of somebody's data.
    """
    if not rows:
        return Answer.refused("there was no row to add")
    # The request is checked before anything is opened: a row with no cell to start at
    # is refused on its own terms. Asking the browser first made a machine with no
    # Chrome answer "this computer has no Chrome", which is a different cause told
    # confidently - the macos lane of run 50420176268 failed on exactly that sentence.
    if not first_cell.strip():
        return Answer.refused(
            "this provider needs the cell to start at, because a guessed cell lands on somebody's data"
        )
    opened = page is None
    if opened:
        from drishti.browser import cdp

        if not cdp.available():
            return Answer.refused("this computer has no Chrome to open the sheet in")
        try:
            chrome, page = cdp.open_page(url, headless=True)
        except Exception as exc:  # a browser that will not start is a sentence, not a crash
            return Answer.refused(f"the browser could not open the sheet: {exc}")
    try:
        text = "\n".join("\t".join(str(cell) for cell in row) for row in rows)
        target = first_cell.strip()
        if not target:
            return Answer.refused(
                "this provider needs the cell to start at, because a guessed cell lands on somebody's data"
            )
        if _wait_for_box(page, name_box) is None:
            return Answer.refused(
                "the page has no cell box, so it is not a spreadsheet this can write to (or it is not signed in)"
            )
        page.focus(name_box)
        page.type_text(name_box, target)
        _press(page, "Enter", 13)
        # The grid is waited for on its own terms: a page can have its cell box before its
        # grid, and reading a missing grid raised inside the provider, or came back as
        # "the row was typed but the page does not show it" - a wrong cause told
        # confidently about a grid that was never there.
        if _wait_for_box(page, grid) is None:
            return Answer.refused(
                "the page has no grid to put the row in, so it is not a spreadsheet this can write to"
            )
        page.focus(grid)
        page.send("Input.insertText", {"text": text})
        shown = str(page.evaluate(f"(() => {{ const g = document.querySelector({grid!r}); return g ? g.textContent : ''; }})()") or "")
        first = str(rows[0][0]) if rows and rows[0] else ""
        if first and first not in shown:
            return Answer.refused(
                f"the row was typed but the page does not show it ({first!r} is not in the cell text), "
                "so nothing is claimed"
            )
        return Answer(True, f"added {len(rows)} row(s) at {target}", {"cell": target, "rows": len(rows)})
    finally:
        if opened:
            try:
                page.close()
                chrome.close()
            except Exception:
                pass


class BrowserSheets:
    """The provider the brain calls for a spreadsheet row."""

    name = NAME

    def serve(self, request: dict[str, Any]) -> Answer:
        return append_rows(
            str(request.get("url", "")),
            [list(row) for row in request.get("rows", [])],
            first_cell=str(request.get("cell", "")),
        )
