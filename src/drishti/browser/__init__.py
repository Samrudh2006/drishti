"""The browser resolver: read the DOM, act through the browser's own protocol.

`cdp` is the client: launch or attach to Chromium, read the page as our element
vocabulary, and click or type through Input events that the browser delivers
whether or not its window is focused. `act` carries a validated action out.
"""

from .act import execute
from .cdp import BrowserUnavailable, CdpError, Chrome, Page, available, find_browser, open_page

__all__ = [
    "BrowserUnavailable",
    "CdpError",
    "Chrome",
    "Page",
    "available",
    "execute",
    "find_browser",
    "open_page",
]
