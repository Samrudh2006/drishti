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

from dataclasses import dataclass
from typing import Any, Protocol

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


def _clip(text: Any) -> str:
    if not isinstance(text, str):
        return ""
    return text[:MAX_SELECTION]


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

    def replace(self, text: str) -> bool:
        auto = self._uia()
        if auto is None:
            return False
        try:
            auto.SetClipboardText(text)
            auto.SendKeys("{Ctrl}v", waitTime=0.05)
            return True
        except Exception:
            return False
