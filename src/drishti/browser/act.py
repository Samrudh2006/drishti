"""Carrying out a validated action on a page.

The element vocabulary gives the model numbered elements; this turns one of its
answers back into the browser call that element needs, using the selector the
page itself reported. The validation has already happened in
`structure.elements.Snapshot.resolve`, so this module only executes.
"""

from __future__ import annotations

from ..structure.elements import Action, ActionError, Snapshot
from .cdp import CdpError, Page

SUPPORTED = frozenset({"click", "type", "focus", "scroll"})


def execute(page: Page, snapshot: Snapshot, action: Action, *, token: str | None = None) -> dict[str, object]:
    """Resolve the action against the snapshot, then do it on the page."""
    if action.kind not in SUPPORTED:
        raise ActionError(f"the browser resolver cannot {action.kind}; it supports {', '.join(sorted(SUPPORTED))}")
    # Scrolling moves the viewport, so it needs the element's position rather
    # than its permission; everything else is checked as usual.
    element = snapshot.locate(action.index, token=token) if action.kind == "scroll" else snapshot.resolve(action, token=token)
    selector = element.eid
    if not selector:
        raise CdpError("that element has no selector, so it cannot be acted on")
    if action.kind == "click":
        # The DOM click is the default: it is a real click to the page and sends
        # no mouse event, so the browser never activates and the user's keyboard
        # stays where it was. The synthetic mouse is the fallback for elements
        # that need real pointer events.
        result = page.click(selector, mode="auto")
        box = result["box"]
        return {
            "ok": True,
            "did": "click",
            "selector": selector,
            "at": box.center,
            "mode": result["mode"],
            "fell_back": result["fell_back"],
            "name": element.label(),
        }
    if action.kind == "type":
        page.type_text(selector, action.argument)
        return {"ok": True, "did": "type", "selector": selector, "text": action.argument, "name": element.label()}
    if action.kind == "focus":
        page.focus(selector)
        return {"ok": True, "did": "focus", "selector": selector, "name": element.label()}
    # scroll
    page.evaluate(f"document.querySelector({selector!r})?.scrollIntoView({{block: 'center'}})")
    return {"ok": True, "did": "scroll", "selector": selector, "name": element.label()}
