"""Reading the selected text, and writing back into it, on the client's side.

The brain asks; this answers. Two requests, and the second one carries the promise the
whole feature rests on: `selection.replace` names the text it expects to find, and this
side reads the selection again before it writes. If the selection is not that text any
more - the person clicked elsewhere, the app redrew - nothing is written and the answer
says why.

The reader and writer are injected. On Windows they go through the accessibility layer
the client already depends on; in a test they are a dict. A machine with no selection
reader at all answers "not writable" rather than pretending, because a brain that
believes a replacement happened when it did not is worse than one that knows it failed.

`selection.read` is answered by every client that advertises the capability;
`selection.replace` only writes when the client advertises it too.
"""

from __future__ import annotations

import importlib.util
import time
from dataclasses import dataclass
from typing import Any, Protocol

from drishti import readback
from drishti.engine import selectionwire

MAX_SELECTION = 20_000

NO_SELECTION = "no_selection"
SELECTION_CHANGED = "selection_changed"
NOT_WRITABLE = "not_writable"


class Source(Protocol):
    """Where the selection comes from, and where a replacement goes."""

    def read(self) -> tuple[str, str, str] | None:
        """The selected text with the app and window it came from, or None."""

    def replace(self, text: str) -> bool:
        """Put `text` where the selection is. False when the app refused."""


@dataclass
class NoSource:
    """A client with no way to see the selection. It says so instead of guessing."""

    def read(self) -> tuple[str, str, str] | None:
        return None

    def replace(self, text: str) -> bool:
        return False


def replacement_landed(before: str | None, text: str, after: str | None) -> bool:
    """Whether the control's own text shows the replacement.

    The paste having been sent is not the replacement having happened. `after` is the
    control's text read back once the keys went out: the new text has to be in it, and
    the old text has to be gone unless it is the same text. Anything unreadable is
    unconfirmed, which the caller reports as a failure rather than as success.
    """
    if not text or not isinstance(after, str):
        return False
    if text not in after:
        return False
    if isinstance(before, str) and before and before != text and before in after:
        return False
    return True


def _clip(text: Any) -> str:
    if not isinstance(text, str):
        return ""
    return text[:MAX_SELECTION]


def readable(source: Source | None) -> bool:
    """Whether this source can read a selection here and now.

    A capability is a statement about this client, not about what its platform could do
    with one more package installed. The Windows reader needs `uiautomation`, which is an
    extra: without it every read answers "no selection", so a client that advertised a
    read would send the brain down a lane that cannot work and the person would see a
    failure that reads like a bug. A source that cannot say - a test's own fake, a
    caller's injection - is taken at its word.
    """
    if source is None:
        return False
    check = getattr(source, "can_read", None)
    return True if check is None else bool(check())


def answer(kind: str, data: dict[str, Any], source: Source | None) -> tuple[str, dict[str, Any]] | None:
    """The reply to one request, or None when this client does not answer that kind.

    `kind` is the request's event name. The reply's name and shape come from
    `selectionwire`, so the client and the brain cannot drift apart on spelling.
    """
    if kind == selectionwire.READ:
        query_id = str(data.get("query_id") or "")
        if not query_id:
            return None
        if source is None:
            return selectionwire.RESULT, {"query_id": query_id, "text": None, "reason": NO_SELECTION}
        got = source.read()
        if got is None:
            return selectionwire.RESULT, {"query_id": query_id, "text": None, "reason": NO_SELECTION}
        text, app, window = got
        return selectionwire.RESULT, {
            "query_id": query_id,
            "text": _clip(text),
            "app": app or None,
            "window": window or None,
        }
    if kind == selectionwire.REPLACE:
        query_id = str(data.get("query_id") or "")
        expected = data.get("expect")
        replacement = _clip(data.get("text"))
        if not query_id or not isinstance(expected, str) or not replacement:
            return None
        if source is None:
            return selectionwire.REPLACED, {"query_id": query_id, "ok": False, "reason": NOT_WRITABLE}
        # The selection is read again here, immediately before the write: this is the
        # check, and it is on this side of the wire as well as the brain's.
        got = source.read()
        if got is None:
            return selectionwire.REPLACED, {"query_id": query_id, "ok": False, "reason": NO_SELECTION}
        if got[0] != expected:
            return selectionwire.REPLACED, {"query_id": query_id, "ok": False, "reason": SELECTION_CHANGED}
        ok = bool(source.replace(replacement))
        if ok:
            return selectionwire.REPLACED, {"query_id": query_id, "ok": True}
        return selectionwire.REPLACED, {"query_id": query_id, "ok": False, "reason": NOT_WRITABLE}
    return None


@dataclass
class WindowsSelection:
    """The selection through Windows accessibility, with the clipboard as the writer.

    Reading uses the text pattern the focused control exposes; writing puts the new
    text on the clipboard and pastes it over the selection, which is what a person
    would do. Every call is guarded: an app that does not implement the pattern, or a
    clipboard another program holds, comes back as "no selection" or "not writable"
    rather than an exception that would kill the session.
    """

    def _uia(self) -> Any:
        try:
            import uiautomation as auto  # type: ignore[import-not-found]  # the client's own dependency, Windows only
        except Exception:
            return None
        return auto

    def can_read(self) -> bool:
        """Whether the accessibility reader is installed, which is what a read needs.

        Answered from the import system, not by importing. `uiautomation` sits on
        `comtypes`, and `comtypes` initialises COM on whichever thread imports it - so
        asking this question on the event loop used to open an apartment on the loop
        thread, which nothing tears down. `capabilities()` asks it there, on the loop.
        `find_spec` answers the same question without the side effect, and the import
        itself happens on the desktop worker, which owns an apartment and closes it.
        """
        try:
            return importlib.util.find_spec("uiautomation") is not None
        except (ImportError, ValueError):
            return False

    def read(self) -> tuple[str, str, str] | None:
        auto = self._uia()
        if auto is None:
            return None
        try:
            control = auto.GetFocusedControl()
            if control is None:
                return None
            pattern = control.GetTextPattern()
            if pattern is None:
                return None
            ranges = pattern.GetSelection()
            text = "".join(r.GetText(MAX_SELECTION) or "" for r in ranges)
            if not text:
                return None
            name = str(getattr(control, "Name", "") or "")
            window = str(getattr(auto.GetRootControl(), "Name", "") or "")
            return text, name, window
        except Exception:
            return None

    def _document_text(self, auto: Any) -> str | None:
        """The focused control's whole text, or None when it cannot be read.

        The selection itself is not enough to confirm a replacement: after a paste the
        selection is gone. The document range is what can still be read.
        """
        try:
            control = auto.GetFocusedControl()
            if control is None:
                return None
            pattern = control.GetTextPattern()
            if pattern is None:
                return None
            text = pattern.DocumentRange.GetText(MAX_SELECTION)
        except Exception:
            return None
        return text if isinstance(text, str) else None

    def _clipboard(self, auto: Any) -> str | None:
        try:
            saved = auto.GetClipboardText()
        except Exception:
            return None
        return saved if isinstance(saved, str) else None

    @staticmethod
    def _restore(auto: Any, saved: str | None) -> None:
        """Put the person's clipboard back. It is theirs, not ours to spend."""
        if saved is None:
            return
        try:
            auto.SetClipboardText(saved)
        except Exception:
            pass

    def replace(self, text: str) -> bool:
        """Paste `text` over the selection, then read the control back to confirm it.

        The reply this feeds says a replacement happened, so the paste being sent is not
        enough: the control's text is read before and after, and an unreadable control
        answers False, which the brain reports as a failure rather than as success.
        """
        auto = self._uia()
        if auto is None:
            return False
        before = self._document_text(auto)
        saved = self._clipboard(auto)
        try:
            auto.SetClipboardText(text)
            auto.SendKeys("{Ctrl}v", waitTime=0.05)
        except Exception:
            self._restore(auto, saved)
            return False
        after = self._read_until_replaced(auto, before, text)
        self._restore(auto, saved)
        return replacement_landed(before, text, after)

    def _read_until_replaced(self, auto: Any, before: str | None, text: str) -> str | None:
        """The control's text once it shows the replacement, or its last answer.

        The paste is applied by the target app on its own thread, so one read straight
        after the keys went out can land before the text arrives - the same race that
        made a typed line refuse its own last characters. Here it would report a
        replacement that did happen as one that did not. The predicate is unchanged, the
        same `replacement_landed` decides every time, and only the reading is repeated
        inside a deadline: a replacement that never happens still answers False.
        """
        deadline = time.monotonic() + readback.DEADLINE_S
        after = self._document_text(auto)
        while time.monotonic() < deadline and not replacement_landed(before, text, after):
            time.sleep(readback.STEP_S)
            after = self._document_text(auto)
        return after
