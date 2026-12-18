"""What "open" may open: an address, or a name the client already knows how to find.

Two questions, and neither touches the network, DNS or the list of installed apps:

`instant_link(name)` - is this name an address? A bare domain becomes `https://` plus
the name, an explicit scheme is kept as written (even a refused one, so the planner never
retries it as a search), and a plain name - "Chrome", "my folder", "Notes.app" - is not a
link at all and goes to the client as it always did.

`link_error(name)` - if it is an address, may this product hand it to the operating
system? Only http, https and mailto, only with a readable host, and only a mailto whose
fields are a draft's subject and body: everything else is refused with a sentence a
person can act on.

The distinction that carries the risk is the second one. `file:`, `javascript:`, `sms:`
and a bare `tel:` are all one word away from working, and handing one of them to the OS
is how a click becomes a launch.
"""

from __future__ import annotations

import re
from urllib.parse import unquote, urlsplit

# An explicit scheme at the start: "https:", "mailto:", and the ones we refuse.
SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")

# A host name, and only that: labels of letters, digits and inner hyphens, ending in a
# real-looking top level. ASCII on purpose - an internationalised host is written
# punycode by the time it is a URL, so a unicode label here is a search, not an address.
_DOMAIN = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", re.I | re.ASCII)

# Names that look like a domain but are a thing to open, not an address to fetch.
_BUNDLE_PREFIXES = ("com.", "org.", "net.", "io.")
_FILE_SUFFIXES = (".app", ".exe", ".txt", ".md", ".pdf", ".docx", ".xlsx")

# The two sentences a person sees when an address is refused.
REFUSED = "open_scheme_refused: use an HTTP or HTTPS link or a mailto draft"
INVALID = "open_invalid_url: check the address and encode spaces as %20"

# The only schemes that may reach the operating system. `ms-settings` is Windows'
# own settings protocol: it opens a settings page and can do nothing else, which is
# why "open bluetooth" is a link rather than an app called Bluetooth. Its shape is
# checked below, because "ms-settings:" plus anything at all is not the same thing.
_ALLOWED_SCHEMES = frozenset({"http", "https", "mailto", "ms-settings"})

# A settings page: the protocol, then a page name of letters, digits and hyphens.
# No query, no fragment, no second colon, no path traversal.
_SETTINGS_PAGE = re.compile(r"^ms-settings:[a-z0-9-]{0,40}$", re.I)
# A mailto draft may carry these fields and nothing else: no cc, bcc or arbitrary
# mail-client options.
_DRAFT_FIELDS = frozenset({"subject", "body"})


def _is_local_name(domain: str) -> bool:
    """A bundle identifier or a file the client opens, which is never a web address."""
    lowered = domain.lower()
    if lowered.startswith(_BUNDLE_PREFIXES) and domain.count(".") >= 2:
        return True
    return lowered.endswith(_FILE_SUFFIXES)


def _is_host(domain: str, port: str) -> bool:
    """A domain, with either no port or a numeric one."""
    return bool(_DOMAIN.fullmatch(domain)) and (not port or port.isdecimal())


def instant_link(name: str) -> str | None:
    """The address `name` is, or None when it is a plain name.

    An explicit scheme is returned as written even when it will be refused later: the
    planner must not turn a refused `file:` into a web search for "file".
    """
    host = re.split(r"[/#?]", name, maxsplit=1)[0]
    domain, _, port = host.partition(":")
    if not _is_local_name(domain) and _is_host(domain, port):
        return "https://" + name
    if port and not port.isdecimal() and _DOMAIN.fullmatch(domain):
        # "example.com:http" reads like a scheme but the host is not one: not a link,
        # and not something to hand on for the client to refuse either.
        return None
    if SCHEME.match(name):
        return name
    return None


def _mailto_error(name: str, url: object) -> str | None:
    """A mailto may name one recipient and a subject and body, nothing else."""
    if name[7:].startswith("//") or "#" in name:
        return INVALID
    if not re.fullmatch(r"[^@/:,;?&%]+@[\w.-]+", getattr(url, "path", "")):
        return INVALID
    query = getattr(url, "query", "")
    for field in query.split("&") if query else ():
        key, present, _ = field.partition("=")
        if key.lower() not in _DRAFT_FIELDS or not present:
            return INVALID
    return None


def _http_error(name: str, url: object) -> str | None:
    """An http or https address needs a host, and a clean one."""
    hostname = getattr(url, "hostname", None)
    netloc = getattr(url, "netloc", "")
    port = getattr(url, "port", None)
    if not hostname or "@" in netloc or "%" in netloc or port == 0 or netloc.endswith(":"):
        return INVALID
    return None


def link_error(name: str) -> str | None:
    """Why this address may not be opened, or None when it may.

    A plain app or folder name is not an address, so it is not this function's business
    and it answers None: the client resolves those as it always has.
    """
    name = name.strip()
    if not SCHEME.match(name):
        return None
    scheme = name.partition(":")[0].lower()
    if scheme not in _ALLOWED_SCHEMES:
        return REFUSED
    # A space, a backslash, a quote or an angle bracket never belongs in an address,
    # and a percent sign must start an escape rather than sit there.
    if re.search(r'[\s\\"<>]|%(?![0-9a-fA-F]{2})', name) or not unquote(name).isprintable():
        return INVALID
    if scheme == "ms-settings":
        return None if _SETTINGS_PAGE.fullmatch(name) else INVALID
    try:
        url = urlsplit(name)
        if scheme == "mailto":
            return _mailto_error(name, url)
        return _http_error(name, url)
    except ValueError:
        return INVALID
