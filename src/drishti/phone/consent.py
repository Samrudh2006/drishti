"""The code on the phone, and the consent page on the PC that answers it.

The direction matters. A code printed on the PC and typed on the phone is a
secret the network already carried: anyone who can read the console, a log or a
chat message can pair. So the code is generated for the phone and shown on the
phone's own screen, and the only place it can be answered is a page served by
this PC to this PC. A person at the PC reads six digits off the phone and types
them; the code never travels over the network in a link, a message or a cookie,
and a page on another host cannot answer it for them.

`may_answer` is the whole of that rule as one function, so the route that admits
a phone and the tests that hold it down cannot disagree about it.
"""

from __future__ import annotations

import hmac
import secrets
import time
from dataclasses import dataclass
from typing import Callable
from urllib.parse import urlsplit

CODE_TTL_S = 300.0
MISS_LIMIT = 8
MISS_WINDOW_S = 300.0
LOCKOUT_S = 60.0
MAX_ASKS = 8
ASK_COOKIE = "drishti_ask"


def six_digits(rand: Callable[[int], int] = secrets.randbelow) -> str:
    """A code a person can read off a phone and type without a second look."""
    return f"{rand(1_000_000):06d}"


def is_loopback(peer: str) -> bool:
    """True for the PC itself, in either of the two ways a loopback peer is spelled."""
    return peer == "::1" or peer == "::ffff:127.0.0.1" or peer.startswith("127.")


def _origin_of(url: str) -> str:
    parts = urlsplit(url.strip())
    return f"{parts.scheme}://{parts.netloc}" if parts.scheme and parts.netloc else ""


def may_answer(
    peer: str,
    origin: str | None,
    host: str,
    scheme: str = "http",
    *,
    fetch_site: str | None = None,
    referer: str | None = None,
) -> tuple[bool, str]:
    """Whether a consent answer may be taken from this request.

    Two proofs, both required: the request came from this PC (a loopback peer),
    and it came from this host. Without the second, any page in any tab could
    post an answer with the person's browser; without the first, any machine on
    the network could.

    A browser states the second proof in whichever of the three ways it has: an
    `Origin` on the POST, `Sec-Fetch-Site: same-origin`, or a `Referer` on this
    host. A request that carries none of them is not the consent page.
    """
    if not is_loopback(peer):
        return False, "the consent page is served to this PC itself, not to another machine on the network"
    want = f"{scheme}://{host}"
    if origin:
        got = origin.strip().rstrip("/")
        if got != want:
            return False, f"the answer has to come from the same host as the page: {got} is not {want}"
        return True, ""
    if (fetch_site or "").strip().lower() == "same-origin":
        return True, ""
    if referer and _origin_of(referer) == want:
        return True, ""
    return False, "the answer has to come from the same host as the page: the request carried no origin"


@dataclass
class Ask:
    """One phone asking to be let in: the code it is showing, and who asked."""

    ask_id: str
    code: str
    label: str = ""
    created_at: float = 0.0


class ConsentDesk:
    """The codes that are on screens right now, and the one answer that admits a phone.

    In memory on purpose: a code is worth five minutes and one answer, and a code
    that survives a restart is a code that was written down somewhere.
    """

    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        ttl_s: float = CODE_TTL_S,
        code: str | None = None,
    ) -> None:
        self._clock = clock
        self.ttl_s = float(ttl_s)
        self._fixed = code
        self._asks: dict[str, Ask] = {}
        self._by_label: dict[str, str] = {}
        self._misses: list[float] = []
        self._locked_until = 0.0

    # ------------------------------------------------------------------ asks
    def ask(self, label: str = "", ask_id: str | None = None) -> Ask:
        """A code for this phone, retiring whatever that phone was showing."""
        old = self._by_label.get(label)
        if old is not None:
            self._asks.pop(old, None)
        ask = Ask(ask_id or secrets.token_urlsafe(12), self._fixed or six_digits(), label, self._clock())
        self._asks[ask.ask_id] = ask
        self._by_label[label] = ask.ask_id
        while len(self._asks) > MAX_ASKS:
            oldest = min(self._asks.values(), key=lambda a: a.created_at)
            self.forget(oldest.ask_id)
        return ask

    def look(self, ask_id: str | None) -> Ask | None:
        if not ask_id:
            return None
        ask = self._asks.get(ask_id)
        if ask is None:
            return None
        if self.expired(ask):
            self.forget(ask_id)
            return None
        return ask

    def expired(self, ask: Ask) -> bool:
        return (self._clock() - ask.created_at) > self.ttl_s

    def forget(self, ask_id: str) -> None:
        ask = self._asks.pop(ask_id, None)
        if ask is not None and self._by_label.get(ask.label) == ask_id:
            self._by_label.pop(ask.label, None)

    # --------------------------------------------------------------- answers
    def locked(self) -> bool:
        return self._clock() < self._locked_until

    def approve(self, code: str) -> Ask | None:
        """The ask whose code this is, once. None means the answer is not taken."""
        now = self._clock()
        if now < self._locked_until:
            return None
        wanted = (code or "").strip()
        for ask in list(self._asks.values()):
            if self.expired(ask):
                self.forget(ask.ask_id)
                continue
            if hmac.compare_digest(wanted, ask.code):
                self.forget(ask.ask_id)
                self._misses.clear()
                return ask
        self._misses = [t for t in self._misses if now - t < MISS_WINDOW_S] + [now]
        if len(self._misses) >= MISS_LIMIT:
            self._locked_until = now + LOCKOUT_S
            self._misses.clear()
        return None
