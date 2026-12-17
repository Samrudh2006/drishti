"""Keeping keys out of anything a person reads or a log file keeps.

A provider gateway answers an error with the request quoted back: the key in a
`?key=` query, an `Authorization: Bearer ...` header, or the bare key in the
middle of a sentence. `redact` takes that text and returns it with the secrets
replaced by `[redacted]`, and the useful part left alone - the status code, the
error type, the words around it - because an error nobody can read is its own
kind of failure.

Two ways of knowing a secret, and the first is the stronger one:

* by value. Every key the product reads has an env var name, and the value behind
  that name is scrubbed wherever it appears, whatever it looks like. This works
  for any shape at all, including one nobody has seen before, and it is why the
  product's own keys are safe in a gateway's echo.
* by shape. A key from somewhere else - a GitHub, Slack, AWS, Stripe, Twilio,
  Google, SendGrid or Hugging Face key in a third-party tool's output - has no
  env var here, so it is recognised by the prefix its issuer uses and the length
  it issues. Ten shapes are known, each bounded on both ends so that a word which
  merely starts like a key is not one.

The list of shapes exists because of a mistake worth remembering: for a long time
every test fed the scrubber a shape it already knew, so nothing showed that a key
from outside went through untouched. A test that feeds a shape the module was
never written for is worth more than ten that confirm the ones it was.

One trade, stated where it is made: a bare hex run of 32, 40 or 64 characters is
redacted, which means a git sha and a published checksum are redacted too. A key
of those lengths cannot be told apart from them by looking.
"""

from __future__ import annotations

import os
import re

# What every scrub becomes. The same mark in every log line, so a reader can grep
# for it and so a test can assert on one string.
MARK = "[redacted]"

# How much of a text is looked at. Callers cut errors to a few hundred characters,
# and a provider's whole error body must not cost the brain seconds; the rest is
# dropped rather than scanned.
MAX_SCAN = 64 * 1024

# A value shorter than this is not a key: scrubbing it would eat ordinary words.
_MIN_SECRET_LEN = 8

# A name ending in one of these holds a secret even when nothing remembered it.
_SECRET_SUFFIXES = ("_API_KEY", "_KEY", "_TOKEN", "_SECRET")

# Env var names remembered at runtime, beyond config.DEFAULT_KEY_ENVS:
# Config.set_key_env adds the names chosen with --key-env or a config file.
# Kept module-level and under this name because the tests clear it between cases.
_extra_envs: set[str] = set()

# Auth schemes a compat gateway echoes back. After `Authorization:` the token is
# the word after the scheme, so the scheme has to be recognised to keep it.
_AUTH_SCHEME_NAMES = (
    "Token",
    "ApiKey",
    "API-Key",
    "OAuth",
    "Digest",
    "Negotiate",
    "Hawk",
    "Mutual",
    "HOBA",
    "MAC",
    "HMAC",
    "AWS4-HMAC-SHA256",
    "SCRAM-SHA-[0-9]+",
)
# One alternation, in the order above: a shorter scheme listed first would shadow a
# longer one that starts the same way.
_AUTH_SCHEMES = "(?:" + "|".join(_AUTH_SCHEME_NAMES) + ")"

# A whitespace-free run of text: the unit a URL credential is found in.
_TOKEN = re.compile(r"\S+")


def _rule(pattern: str, replacement: str = MARK, flags: int = 0) -> tuple[re.Pattern[str], str]:
    """One scrub rule: what to find, and what to put in its place."""
    return re.compile(pattern, flags), replacement


# -- by position: a key is where the protocol says it is ---------------------
# These keep the field name and lose the value, so the line still says which
# header or parameter carried the key that was refused.
_POSITION_RULES: list[tuple[re.Pattern[str], str]] = [
    # Bearer <token>, Basic <token>.
    _rule(r"\b(Bearer|Basic)\s+(?:[A-Za-z0-9_\-~+/=.]{6,})", r"\1 " + MARK, re.I),
    # Authorization: <known scheme> <token>. The scheme stays, so the rule below
    # cannot eat the scheme word and leave the token plain.
    _rule(r"(authorization\"?\s*[:=]\s*\"?" + _AUTH_SCHEMES + r"\s+)[^\s\"',;&}]{6,}", r"\1" + MARK, re.I),
    # Authorization: a scheme not in the list. An unknown scheme cannot be told
    # apart from the token, so nothing of the value survives: checking only the
    # first word let a long scheme be eaten and its token stay.
    _rule(
        r"(authorization\"?\s*[:=]\s*\"?)"
        r"(?!\s*(?:(?:Bearer|Basic)|" + _AUTH_SCHEMES + r")\b)[^\r\n\"']+",
        r"\1" + MARK,
        re.I,
    ),
    # ?key=... &api_key=... &access_token=...
    _rule(r"([?&;](?:key|api[_-]?key|apikey|access[_-]?token|token|secret)=)[^&\s\"'<>]+", r"\1" + MARK, re.I),
    # api-key: ..., x-api-key=..., "api_key": "...", Authorization: <raw token>
    _rule(
        r"((?:x-goog-api-key|x-api-key|api[_-]?key|access[_-]?token|authorization)\"?\s*[:=]\s*\"?)"
        r"(?!Bearer\b|Basic\b|" + _AUTH_SCHEMES + r"\b)[^\s\"',;&}]{6,}",
        r"\1" + MARK,
        re.I,
    ),
]

# -- by shape: a key is what it looks like --------------------------------
# Each shape is anchored on the prefix its issuer uses and on the length it
# issues. The first five are the model providers this product talks to; the rest
# are the keys a third-party tool or a gateway might quote back.
_SHAPE_RULES: list[tuple[re.Pattern[str], str]] = [
    # OpenAI, OpenRouter, Anthropic, DashScope: sk-..., sk-or-v1-..., sk-ant-...
    _rule(r"\bsk-(?:[A-Za-z0-9_\-]{8,})"),
    # Vercel AI Gateway.
    _rule(r"\bvck_(?:[A-Za-z0-9_\-]{16,})"),
    # Google API keys.
    _rule(r"\bAIza(?:[0-9A-Za-z_\-]{30,})"),
    # JWTs: three base64url segments, the first carrying the {"alg"...} header.
    _rule(r"\beyJ(?:[A-Za-z0-9_-]{8,})\.(?:[A-Za-z0-9_-]{4,})\.(?:[A-Za-z0-9_-]{4,})"),
    # GitHub, classic and fine-grained.
    _rule(r"\bghp_(?:[A-Za-z0-9]{20,})"),
    _rule(r"\bgithub_pat_(?:[A-Za-z0-9_]{30,})"),
    # Slack bot, user, app and refresh tokens.
    _rule(r"\bxox(?:[baprs])(?:-[A-Za-z0-9-]{10,})"),
    # AWS access key id. The secret that follows it is not in the text.
    _rule(r"\bAKIA(?:[0-9A-Z]{16})\b"),
    # Stripe secret key, live mode.
    _rule(r"\bsk_live_(?:[A-Za-z0-9]{16,})"),
    # Twilio API key SID: SK and exactly thirty-two hex characters.
    _rule(r"\bSK(?:[0-9a-fA-F]{32})\b"),
    # Google OAuth access token.
    _rule(r"\bya29\.(?:[A-Za-z0-9_\-]{20,})"),
    # SendGrid: SG and two base64url-ish runs separated by a dot.
    _rule(r"\bSG\.(?:[A-Za-z0-9_\-]{16,})\.(?:[A-Za-z0-9_\-]{16,})"),
    # Hugging Face.
    _rule(r"\bhf_(?:[A-Za-z0-9]{30,})"),
    # A bare hex run of a key's length, and nothing between those lengths: a git
    # sha and a checksum are the same characters as a key, so they go too, while
    # shorter runs - ids, ordinary words - stay.
    _rule(r"\b(?:[A-Fa-f0-9]{32}|[A-Fa-f0-9]{40}|[A-Fa-f0-9]{64})\b"),
]

# Position first, then shape: a header's value is scrubbed as a whole before any
# shape rule could take a piece of it and leave the rest readable.
_RULES = _POSITION_RULES + _SHAPE_RULES


def _scrub_url_credentials(match: re.Match[str]) -> str:
    """`user:password@` in a URL, which is how a proxy URL appears in an error.

    The password may hold "/" or "@", so the run is cut from the first "://" to
    the last "@" of the whitespace-free token, and the host and port after it
    stay readable. find/rfind keep this linear; the regex that did the same job
    (`://\\S*@`) was quadratic on a long line.
    """
    token = match.group(0)
    start = token.find("://")
    if start < 0:
        return token
    at = token.rfind("@")
    if at < start + 3:
        return token
    return token[:start] + "://" + MARK + token[at:]


def remember_env(name: str) -> None:
    """Treat env var `name` as holding a secret from now on."""
    if name:
        _extra_envs.add(name)


def _secret_env_names() -> set[str]:
    """Every env var name that could hold a key: the product's own, the ones
    remembered at runtime, and anything whose name says it is a secret."""
    from drishti.config import DEFAULT_KEY_ENVS

    names = {name for envs in DEFAULT_KEY_ENVS.values() for name in envs} | _extra_envs
    names |= {name for name in os.environ if name.upper().endswith(_SECRET_SUFFIXES)}
    return names


def configured_secrets() -> list[str]:
    """The value of every key env var that is set, longest first."""
    values = {os.environ.get(name, "") for name in _secret_env_names()}
    return sorted((value for value in values if len(value) >= _MIN_SECRET_LEN), key=len, reverse=True)


def proxy_passwords() -> list[str]:
    """Passwords in the proxies this process would use - the *_PROXY env vars, or
    the system setting - raw and percent-decoded, so an error that quotes one
    outside a URL is still scrubbed."""
    import urllib.request
    from urllib.parse import unquote, urlsplit

    try:
        proxies = urllib.request.getproxies()
    except Exception:
        return []
    found: set[str] = set()
    for url in proxies.values():
        try:
            password = urlsplit(url if "://" in url else f"//{url}").password
        except ValueError:
            continue
        if password:
            found |= {password, unquote(password)}
    return sorted(found)


def _values_to_scrub(extra: tuple[str, ...] | list[str]) -> list[str]:
    """Every secret known by value, longest first.

    Longest first matters across all sources at once: replacing a short value that
    prefixes a longer one would leave the tail of the longer secret in the text.
    """
    candidates = (*proxy_passwords(), *extra)
    return sorted(
        {*configured_secrets(), *(v for v in candidates if v and len(v) >= _MIN_SECRET_LEN)},
        key=len,
        reverse=True,
    )


def redact(text: str, extra: tuple[str, ...] | list[str] = ()) -> str:
    """`text` with configured key values, the passwords of the proxies in use,
    `extra` values, URL credentials and token shapes scrubbed."""
    return _redact_with_values(text, _values_to_scrub(extra)) if text else text


def _redact_with_values(text: str, values: list[str]) -> str:
    # Look past the visible output limit so a configured key that straddles it
    # is removed before any of its prefix can be written.
    lookahead = len(values[0]) if values else 0
    text = text[:MAX_SCAN + lookahead]
    for value in values:
        if value in text:
            text = text.replace(value, MARK)
    if "://" in text:
        text = _TOKEN.sub(_scrub_url_credentials, text)
    for pattern, replacement in _RULES:
        text = pattern.sub(replacement, text)
    return text[:MAX_SCAN]


_SENSITIVE_JSON_FIELDS = frozenset({
    "api_key", "authorization", "access_token", "refresh_token", "control_token", "pairing_token",
    "token", "password", "secret", "private_key", "x_api_key",
})


def redact_record(value: object) -> object:
    """Scrub structured log data before JSON escaping can hide a secret."""
    values = _values_to_scrub(())

    def walk(item: object, depth: int) -> object:
        if depth >= 24:
            return "[nested data omitted]"
        if isinstance(item, str):
            return _redact_with_values(item, values)
        if isinstance(item, dict):
            cleaned = {}
            for key, child in item.items():
                if isinstance(key, str):
                    named_secret = key.casefold().replace("-", "_") in _SENSITIVE_JSON_FIELDS
                    cleaned[_redact_with_values(key, values)] = (
                        MARK if named_secret and isinstance(child, str) else walk(child, depth + 1)
                    )
                else:
                    cleaned[key] = walk(child, depth + 1)
            return cleaned
        if isinstance(item, (list, tuple)):
            return [walk(child, depth + 1) for child in item]
        return item

    return walk(value, 0)


_URL = re.compile(r"\b[A-Za-z][A-Za-z0-9+.\-]*://[^\s'\"<>()]+")


def _url_origin(match: re.Match[str]) -> str:
    """A URL cut to scheme://host[:port]: no user, no password, no path, no query."""
    from urllib.parse import urlsplit

    url = match.group(0)
    scheme_end = url.find("://")
    at = url.rfind("@")
    if at > scheme_end:  # user:password@ - redact has scrubbed it, this drops it
        url = url[: scheme_end + 3] + url[at + 1 :]
    try:
        parts = urlsplit(url)
        host = parts.hostname
        port = parts.port
    except ValueError:
        return "[url]"
    if not host:
        return "[url]"
    rest = "/…" if parts.path.strip("/") or parts.query else ""
    return f"{parts.scheme}://{host}{f':{port}' if port else ''}{rest}"


def _headline(exc: BaseException) -> tuple[str, str, str]:
    """The exception's type name, the line to show, and its own words.

    A provider's message is written to be shown as is; anything else is prefixed
    with its type so a reader knows what kind of failure they are looking at.
    """
    name = type(exc).__name__
    detail = str(exc).strip()
    if name == "JSONDecodeError":
        detail = f"the reply was not valid JSON ({detail})"
    if name == "ProviderError" and detail:
        return name, detail, detail
    return name, (f"{name}: {detail}" if detail else name), detail


def _host_of(exc: BaseException) -> str | None:
    """The host an httpx-style error was talking to, when it carries one."""
    try:  # .request raises rather than answering when there is no request
        request = getattr(exc, "request", None)
    except RuntimeError:
        return None
    url = getattr(request, "url", None)
    return getattr(url, "host", None) if url is not None else None


def error_text(exc: BaseException, limit: int = 300) -> str:
    """One line that names what went wrong in `exc`, safe to show and log.

    Keys, proxy passwords and token shapes are scrubbed (`redact`) before the
    text is cut, so a key is never left half visible at the limit; every URL is
    cut to its scheme and host, so a path or query that carries a key never
    shows; a network error that names no host gets the host it was talking to;
    a reply that was not JSON says so. Line breaks become spaces.
    """
    _name, text, detail = _headline(exc)
    host = _host_of(exc)
    if host and host not in detail:
        text += f" ({host})"
    text = _URL.sub(_url_origin, redact(text))
    return " ".join(text.split())[:limit]
