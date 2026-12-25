"""How a test says a host was named, precisely enough to mean it.

CodeQL's py/incomplete-url-substring-sanitization flagged eleven assertions in this
suite (alerts #195, #194, #193, #192, #168, #167, #163, #144, #5, #4, #3). Every one
asked `"host.example" in text`, and that shape is wrong in the way the rule says: it is
true for "host.example.evil.test", so the assertion was weaker than the sentence it was
standing for. These helpers say what the test meant - this host, as a whole name - so
the alert is answered by making the check real rather than by dismissing it.

A trailing full stop is prose, not part of a name, so it is allowed after the host; a
dot followed by more of a name is not.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit


def mentions(text: str, host: str) -> bool:
    """True when `host` appears in `text` as a whole name, not as part of a longer one."""
    pattern = rf"(?<![\w.-]){re.escape(host)}(?![\w-])(?!\.\w)"
    return re.search(pattern, text or "") is not None


def host_of(url: str) -> str:
    """The host a URL names, lowercased, or "" when it names none."""
    return (urlsplit(url or "").hostname or "").lower()
