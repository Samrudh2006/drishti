"""The chord, the microphone and the session, joined inside the client.

Two proved modules had never met: `voice/mic.py` reads a microphone and measures each
block, and the client has a session that can carry audio to the brain (kind 2 in the media
envelope, which the brain has decoded since push to talk existed). The only thing that
joined them was `drishti talk` on a command line, so the installed app - the one with a
floating panel and a chord - could not hear anything at all.

This is the join, and it is deliberately thin, the way `talk.py` is: it owns no capture and
no drawing, only the order the three happen in.

What is proven here and what is not: everything with an injected device. A block from the
device goes to the session, a release ends the take, a device that will not open says so,
and a second press while one is open does not open a second one. **What is not proven is
that a real microphone on the person's machine produces blocks** - that needs a machine
with a microphone, and this box has none. The device in these tests is a stub, and the
report says so rather than letting a stub read as a real microphone.
"""

from __future__ import annotations

import threading
from typing import Any, Callable

__all__ = ["Listening"]


class Listening:
    """One held chord: open the device, push what it hears, close it on release.

    Everything is injected - the device, the pump, the thread - so the whole path is
    driven in a test with no microphone, and the client passes the real ones.
    """

    def __init__(
        self,
        *,
        send_block: Callable[[bytes], None],
        send_end: Callable[[], None],
        on_level: Callable[[float], None] | None = None,
        on_error: Callable[[str], None] | None = None,
        open_mic: Callable[[], Any] | None = None,
        pump_factory: Callable[..., Any] | None = None,
        thread_factory: Callable[..., Any] | None = None,
    ) -> None:
        self._send_block = send_block
        self._send_end = send_end
        self._on_level = on_level or (lambda level: None)
        self._on_error = on_error or (lambda reason: None)
        self._open_mic = open_mic
        self._pump_factory = pump_factory
        self._thread_factory = thread_factory or threading.Thread
        self._pump: Any = None
        self._stop: threading.Event | None = None
        self._thread: Any = None
        # The truth about the device, read by anyone who wants to know whether this run
        # could hear: "closed" until a press opens it, and back to "closed" on release.
        self.state = "closed"
        self.blocks = 0
        self.last_level = 0.0

    @property
    def open(self) -> bool:
        return self.state == "open"

    def press(self) -> bool:
        """The chord went down: open the device and start reading. False when it cannot."""
        if self.open:
            return True  # a chord held down repeats; one take, one device
        if self._open_mic is None or self._pump_factory is None:
            self._fail("this build has no microphone to open")
            return False
        try:
            source = self._open_mic()
        except Exception as exc:
            # The sentence a person reads, not a traceback: the same rule the pill follows.
            from drishti.failures import say as failure_say

            self._fail(failure_say("no_microphone", why=str(exc)))
            return False
        self._stop = threading.Event()
        self._pump = self._pump_factory(source, on_block=self._heard)
        self.state = "open"
        self._thread = self._thread_factory(
            target=self._pump.run, args=(self._stop,), name="drishti-mic", daemon=True
        )
        self._thread.start()
        return True

    def release(self) -> None:
        """The chord came up: stop reading, close the device, and end the take."""
        if not self.open:
            return
        self.state = "closed"
        if self._stop is not None:
            self._stop.set()
        if self._thread is not None:
            try:
                self._thread.join(1.0)
            except RuntimeError:  # joining from the microphone's own thread
                pass
        close = getattr(self._pump, "close", None)
        if close is not None:
            try:
                close()
            except Exception:
                pass
        self._pump = None
        self._thread = None
        self._stop = None
        try:
            self._send_end()
        except Exception as exc:
            self._fail(f"the take could not be ended: {exc}")

    def _heard(self, pcm: bytes, level: float) -> None:
        """One block from the device, on the device's own thread."""
        if not self.open or not pcm:
            return
        self.blocks += 1
        self.last_level = float(level)
        try:
            self._send_block(pcm)
        except Exception as exc:
            self._fail(f"the audio could not be sent: {exc}")
            return
        try:
            self._on_level(level)
        except Exception:
            pass

    def _fail(self, reason: str) -> None:
        self.state = "closed"
        self._on_error(reason)
