"""Text appended to a document through the page the person is already signed in to.

The same reasoning as `web_sheet.py`: the Docs API needs OAuth client credentials, and
creating an account or a credential on somebody's behalf is not something this build
does. What it has is the session already open in their browser, which is the permission
a person uses by hand.

The mechanism is the one a person uses, done exactly:

1. open the document's address in the browser that session lives in;
2. put the caret at the end of the body - a document is appended to, never written over,
   because a provider that replaced the body would destroy work it never read;
3. insert the text;
4. read the body back and check the text is in it. Text that did not land is a refusal.

What this does not claim: that Google's own markup is what the fixture in the test
imitates. The mechanism is proved against a page with the same two things - an editable
body and a way to read it back - and the live page is unverified until it is run
against one.
"""

from __future__ import annotations

import time
from typing import Any

from .base import Answer

NAME = "browser-docs"

# The editor body, and the element whose text is what the document holds. Docs renders
# the body in an editor region; a page without it is not a document this can append to,
# and it says so instead of typing into whatever happens to be focused.
BODY = "#docs-editor"
TEXT = "#docs-editor"


# How long a page is given to put the editor on screen before the refusal.
READY_S = 5.0


def _present(page: Any, selector: str, seconds: float = READY_S) -> bool:
    """Whether the element is there, asked until a deadline rather than once."""
    deadline = time.monotonic() + seconds
    while True:
        if page.evaluate(f"!!document.querySelector({selector!r})"):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.1)


def append_text(url: str, text: str, *, page: Any = None, body: str = BODY, shown: str = TEXT) -> Answer:
    """Append `text` to the document at `url`, and answer with what the page shows."""
    if not str(text).strip():
        return Answer.refused("there was no text to add")
    opened = page is None
    if opened:
        from drishti.browser import cdp

        if not cdp.available():
            return Answer.refused("this computer has no Chrome to open the document in")
        try:
            chrome, page = cdp.open_page(url, headless=True)
        except Exception as exc:  # a browser that will not start is a sentence, not a crash
            return Answer.refused(f"the browser could not open the document: {exc}")
    try:
        # The element has to be there. Not its box: a document body can be laid out with
        # no measurable rectangle and still take text, and refusing on that would be a
        # false negative in the one place the person is watching. Asked until a deadline
        # rather than once: a page is handed over before it has finished loading.
        if not _present(page, body, READY_S):
            return Answer.refused(
                "the page has no document body, so it is not a document this can write to "
                "(or it is not signed in)"
            )
        page.focus(body)
        # The end of the body, so the append never lands on top of existing work.
        page.send(
            "Input.dispatchKeyEvent",
            {"type": "keyDown", "key": "End", "code": "End", "windowsVirtualKeyCode": 35, "modifiers": 2},
        )
        page.send(
            "Input.dispatchKeyEvent",
            {"type": "keyUp", "key": "End", "code": "End", "windowsVirtualKeyCode": 35, "modifiers": 2},
        )
        page.send("Input.insertText", {"text": text})
        # "" when the body went away between the insert and the read, so a missing element
        # is a refusal about the text rather than an exception inside the provider.
        shown_text = str(
            page.evaluate(f"(() => {{ const el = document.querySelector({shown!r}); return el ? el.textContent : ''; }})()")
            or ""
        )
        marker = str(text).strip().splitlines()[0][:40]
        if marker and marker not in shown_text:
            return Answer.refused(
                f"the text was typed but the page does not show it ({marker!r} is not in the document), "
                "so nothing is claimed"
            )
        return Answer(True, f"added {len(text)} characters to the document", {"characters": len(text)})
    finally:
        if opened:
            try:
                page.close()
                chrome.close()
            except Exception:
                pass


class BrowserDocs:
    """The provider the brain calls for a document."""

    name = NAME

    def serve(self, request: dict[str, Any]) -> Answer:
        return append_text(str(request.get("url", "")), str(request.get("text", "")))
