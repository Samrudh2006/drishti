"""Typing: a field found as an element, read back, and measured.

Typing looks trivial and is where an assistant most often lies to itself. It reports
"I typed it" when the field was never focused, when the text landed in another
window, when the value was set on a node that does not render it, or when a Telugu
word went in as question marks. So this module is built around one rule:

**The text is read back out of the field and compared.** A mismatch is a failure,
not a success, and the answer is to clear it and type again by another route.

Three routes, tried in an order chosen by the text itself:

* `value` - set the field's value through the accessibility or DOM layer. Fastest,
  and exact for plain ASCII, but some controls do not render a value set this way and
  some mangle anything outside ASCII.
* `keys` - real keystrokes, one character at a time. Slower, and the only route that
  reliably carries Telugu, Devanagari or an emoji into a field that expects input.
* `paste` - put the text on the clipboard and paste it. For a paragraph, typing
  character by character is slow enough to be felt, and a paste is one action.

Everything is injected: focus, the three routes, the read-back and the clock. The
routing, the comparison and the fallbacks are therefore tested here, and only the
real Windows keystroke injection is labelled unexecuted.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable

ROUTES = ("value", "keys", "paste")

# Above this many characters, typing one key at a time is slow enough that a paste
# is the honest default.
PASTE_OVER = 200

# Characters above ASCII that a value-set route is known to mangle on some controls:
# anything that is not plain printable ASCII takes the keystroke route.
_ASCII = frozenset(chr(code) for code in range(0x20, 0x7F))


@dataclass(frozen=True)
class Target:
    """The field to type into, found as an element - never as coordinates."""

    name: str
    role: str = "edit"
    eid: str = ""
    editable: bool = True
    supports_value: bool = True

    def label(self) -> str:
        return f"{self.role} {self.name!r}"


def needs_real_keys(text: str) -> bool:
    """True when a value-set route is likely to mangle this text."""
    return any(char not in _ASCII for char in text)


def choose_route(text: str, target: Target, *, paste_over: int = PASTE_OVER) -> str:
    """Which route to try first, decided by the text and the control."""
    if len(text) > paste_over:
        return "paste"
    if needs_real_keys(text):
        # Telugu, Devanagari or an emoji: value-set mangles these on real controls,
        # so keystrokes are the first route rather than the fallback.
        return "keys"
    return "value" if target.supports_value else "keys"


def matches(typed: str, read_back: str) -> bool:
    """Is what the field shows what we meant to type?

    Trailing whitespace is ignored because fields normalise it; nothing else is. A
    field that silently drops a character is a failure, not a rounding error.
    """
    return typed.rstrip() == read_back.rstrip()


@dataclass
class Typed:
    """What happened: which route worked, what was read back, and how fast."""

    ok: bool
    route: str = ""
    read_back: str | None = None
    attempts: list[str] = field(default_factory=list)
    seconds: float = 0.0
    said: str = ""

    @property
    def rate(self) -> float:
        """Characters per second for the route that finally worked."""
        if self.seconds <= 0 or self.read_back is None:
            return 0.0
        return round(len(self.read_back) / self.seconds, 1)


class Typer:
    """Types into a field by the best route, and proves it landed."""

    def __init__(
        self,
        *,
        focus: Callable[[Target], bool],
        focused: Callable[[], str],
        set_value: Callable[[Target, str], bool],
        type_keys: Callable[[Target, str], bool],
        paste: Callable[[Target, str], bool],
        read: Callable[[Target], str | None],
        clear: Callable[[Target], None],
        clock: Callable[[], float],
        paste_over: int = PASTE_OVER,
        # How long to let a field settle before calling a read-back a mismatch, and
        # how to wait. Injected so a test can drive time instead of sleeping.
        settle_seconds: float = 1.0,
        settle_interval: float = 0.05,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        self._focus = focus
        self._focused = focused
        self._set_value = set_value
        self._type_keys = type_keys
        self._paste = paste
        self._read = read
        self._clear = clear
        self._clock = clock
        self.paste_over = paste_over
        self.settle_seconds = settle_seconds
        self.settle_interval = settle_interval
        self._sleep = sleep if sleep is not None else time.sleep

    # -- the routes --------------------------------------------------------

    def _route(self, route: str) -> Callable[[Target, str], bool]:
        return {"value": self._set_value, "keys": self._type_keys, "paste": self._paste}[route]

    def order(self, text: str, target: Target) -> list[str]:
        first = choose_route(text, target, paste_over=self.paste_over)
        return [first, *[route for route in ROUTES if route != first]]

    # -- the work ----------------------------------------------------------

    def _try_read(self, target: Target) -> str | None:
        try:
            return self._read(target)
        except Exception:
            return None

    def _settle(self, target: Target, text: str) -> str | None:
        """Read the field back until it shows the text, or the settle window ends.

        A field that updates asynchronously - a browser search box, an app that
        processes keystrokes on its own thread - shows a partial value for a moment
        after the text arrives. Reading once, inside that moment, calls a field that
        did receive the text a mismatch: run 122 read "N" where 78 characters had been
        typed, cleared it and tried two more routes.

        The window is bounded, and a field that never settles still comes back a
        mismatch: waiting may not turn a real failure into a pass.
        """
        read_back = self._try_read(target)
        if read_back is not None and matches(text, read_back):
            return read_back
        window = max(0.0, self.settle_seconds)
        deadline = self._clock() + window
        # Bounded twice on purpose: by the clock and by a count of tries. A clock that
        # does not advance - a coarse one, or a test's - would otherwise make this wait
        # for ever, which is a hang in the product as well as in a test.
        tries = max(1, int(window / max(1e-3, self.settle_interval)))
        for _ in range(tries):
            if self._clock() >= deadline:
                break
            self._sleep(self.settle_interval)
            read_back = self._try_read(target)
            if read_back is not None and matches(text, read_back):
                break
        return read_back

    def type(self, target: Target, text: str) -> Typed:
        """Focus, type by the chosen route, read it back, and retry on a mismatch."""
        if not target.editable:
            return Typed(False, said=f"{target.label()} is not editable, so I did not type into it.")

        if not self._focus(target):
            return Typed(False, said=f"I could not put the cursor in {target.label()}.")
        landed_in = self._focused()
        if landed_in and landed_in != target.name:
            # Focus went somewhere else: typing now would put the text in the wrong
            # place, so nothing is typed and the caller corrects the window first.
            return Typed(
                False,
                said=f"Focus went to {landed_in!r} instead of {target.label()}, so I typed nothing.",
            )

        attempts: list[str] = []
        read_back: str | None = None
        for route in self.order(text, target):
            attempts.append(route)
            started = self._clock()
            self._route(route)(target, text)
            read_back = self._settle(target, text)
            seconds = max(0.0, self._clock() - started)
            if read_back is None:
                from .readback import TYPING_UNREADABLE

                return Typed(False, route=route, attempts=attempts, seconds=seconds, said=TYPING_UNREADABLE)
            if matches(text, read_back):
                return Typed(
                    True,
                    route=route,
                    read_back=read_back,
                    attempts=attempts,
                    seconds=seconds,
                    said=f"Typed {len(text)} characters into {target.label()} via {route}.",
                )
            # Wrong: clear what is there before trying another route, so a retry is
            # not appended to the wrong text.
            self._clear(target)
        return Typed(
            False,
            route=attempts[-1] if attempts else "",
            read_back=read_back,
            attempts=attempts,
            said=(
                f"I typed it and read it back, and it does not match. Tried "
                f"{', '.join(attempts)}."
            ),
        )

    def replace(self, target: Target, text: str) -> Typed:
        """Clear the field first, then type: for a field that already has content."""
        self._clear(target)
        return self.type(target, text)


def measure(route: Callable[[], int], clock: Callable[[], float], *, repeats: int = 1) -> tuple[int, float]:
    """Characters and seconds for one route, so a rate is measured rather than claimed."""
    started = clock()
    total = 0
    for _ in range(max(1, repeats)):
        total += int(route())
    return total, max(1e-9, clock() - started)


def rate_table(rows: list[tuple[str, int, float]]) -> str:
    """A small table of (route, characters, seconds) as characters per second."""
    lines = ["| route | characters | seconds | chars/s |", "|---|---|---|---|"]
    for route, characters, seconds in rows:
        lines.append(f"| {route} | {characters} | {seconds:.2f} | {characters / max(1e-9, seconds):.1f} |")
    return "\n".join(lines)
