"""The programmatic routes, by topic.

Nothing here is wired into a build by default: `capabilities.PROVIDERS` stays empty
until a provider is registered, which is what makes the screen the default route and an
API an override that someone chose.
"""

from __future__ import annotations

from .base import Answer, Provider
from .web_doc import BrowserDocs
from .web_sheet import BrowserSheets

__all__ = ["Answer", "BrowserDocs", "BrowserSheets", "Provider", "for_topic"]


def for_topic(topic: str) -> Provider | None:
    """The provider that serves a topic in this build, or None when nothing does."""
    from drishti.browser import cdp

    # Registered only where a browser exists to drive: on a machine with no Chrome the
    # route is not there, and the screen (or a local file) stays the answer.
    if not cdp.available():
        return None
    if topic == "google_sheets":
        return BrowserSheets()
    if topic == "google_docs":
        return BrowserDocs()
    return None
