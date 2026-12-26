"""Continuous change-gated capture loop on a background thread."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

from PIL import Image

from drishti.clock import SessionClock
from drishti.engine.types import DisplayGeometry, Frame
from .gate import SURE_BELOW, ChangeGate, encode_jpeg
from .mask import prepare
from .ring import FrameRing


# A look whose score is within this share of the gate's threshold is not called an
# unchanged screen. The gate already decided not to keep the frame; what changes here
# is the claim attached to the frame the model will read coordinates from.

# How long a frame source may go without handing out a frame of its own before a
# matching look stops counting as a verification. A source that reads the screen when
# asked is always inside this window, because its pixels are the screen at the moment
# of the read. A source that receives frames the system pushes is not: when it stops,
# the last frame it handed out is all it has, and a picture that never changes then
# looks exactly like a still screen. The window is the same two seconds the staleness
# bound uses, because it answers the same question.
SOURCE_STALE_S = 2.0


class Capturer:
    """Grabs the chosen display at up to `fps`, keeps changed (or heartbeat)
    frames, encodes them to JPEG and pushes them into a FrameRing."""

    def __init__(
        self,
        backend: Any,
        display: DisplayGeometry,
        clock: SessionClock,
        ring: FrameRing | None = None,
        *,
        fps: float = 4.0,
        max_edge: int = 1280,
        jpeg_quality: int = 70,
        gate: ChangeGate | None = None,
        on_frame: Callable[[Frame], None] | None = None,
        on_capture_lost: Callable[[], None] | None = None,
        mask: Callable[[], Any] | None = None,
    ):
        self.backend = backend
        self.display = display
        self.clock = clock
        self.ring = ring or FrameRing()
        self.fps = fps
        self.max_edge = max_edge
        self.jpeg_quality = jpeg_quality
        self.gate = gate or ChangeGate()
        self.on_frame = on_frame
        self.on_capture_lost = on_capture_lost
        # The windows a frame may show, asked on every grab: a window moves, and a
        # mask from the start of the run is a mask of where the app used to be. No
        # mask callable means the whole picture may show, which is the behaviour
        # this had before there was a mask.
        self.mask = mask
        self._stop = threading.Event()
        # Set to ask the loop for one look now rather than at the end of the period.
        self._wake = threading.Event()
        # When the last look at the screen was taken, on the session clock. A frame
        # that the change gate keeps is looked at again on every grab, and this is
        # when that last look happened: the age of the screen, not of the picture.
        self._looked_at: float | None = None
        # How long ago the frame source last delivered a frame of its own, or None
        # when it reads the screen on demand and every grab is by definition current.
        self._source_age_s: float | None = None
        self._thread: threading.Thread | None = None
        self.stats: dict[str, float] = {"grabs": 0, "kept": 0, "errors": 0, "grab_ms": 0.0, "encode_ms": 0.0}
        # Why a password manager's window may be on screen, said out loud. Empty when
        # the last look found every window's process, or found no vault window at all.
        self.vault_note: list[str] = []
        self.last_error: str | None = None

    def _black_out_vaults(self, img: Image.Image) -> Image.Image:
        """The frame with any password manager's window blacked out.

        `vault_note` carries what could not be answered: a window whose process could
        not be read, or an enumeration that failed outright. That is the difference
        between a blackout that happened and one that could not, and it is recorded
        rather than assumed.
        """
        from drishti.capture import vault, vault_windows

        try:
            seen, problems = vault_windows.seen_windows()
            rects, unreadable = vault.vault_rects(seen)
        except Exception as exc:  # noqa: BLE001 - the note is the point
            self.vault_note = [f"could not look for password manager windows: {exc}"]
            return img
        self.vault_note = [*problems, *unreadable]
        if not rects:
            return img
        picture = vault.picture_rects(rects, (self.display.x, self.display.y), img.width, self.display.width_pt)
        return vault.black_out(img, picture)

    def capture_once(self) -> Frame | None:
        t = self.clock.now()
        t0 = time.monotonic()
        img: Image.Image = self.backend.grab(self.display, self.max_edge)
        if self.mask is None:
            # No app mask: the whole display may show, so a password manager's window
            # would go with it. Blacked out here, before the change gate and the encoder
            # ever see the pixels, and only here - a masked frame already shows nothing
            # but the shared app.
            img = self._black_out_vaults(img)
        if self.mask is not None:
            # Before anything else looks at the picture: the change gate and the
            # encoder both work on what may leave, so a masked-out window can never
            # reach a frame, a diff or the model.
            img = prepare(img, None, self.mask())
        t1 = time.monotonic()
        # A backend that streams frames says when it last delivered one; a backend
        # that reads the screen when asked has nothing to say and is current by
        # construction. The difference is what decides, below, whether a look that
        # matched the last picture is a look at the screen or at a stream that stopped.
        delivered = getattr(self.backend, "delivered_monotonic", None)
        self._source_age_s = None if delivered is None else max(0.0, time.monotonic() - float(delivered))
        self.stats["grabs"] += 1
        self.stats["grab_ms"] = round((t1 - t0) * 1000, 1)
        keep, changed, score = self.gate.check(img, t)
        # The screen has been looked at, whatever the gate decided: a kept frame and
        # a matching frame are both a look at the pixels the caller will act on.
        self._looked_at = t
        if not keep:
            newest = self.ring.newest()
            if newest is not None:
                # A look that matched is a look, and it is only a verification when
                # the picture was clearly the same one. `verified_t` says "these
                # pixels are what the screen holds now", and that is a claim the
                # comparison can only make with room to spare: a score sitting near
                # the threshold is a change too small for the gate to call, and
                # calling it unchanged would let a stale map pass every staleness
                # check. The score is recorded either way, so a person reading the
                # record can see which of the two happened.
                newest.meta["looked_t"] = t
                newest.meta["looked_score"] = round(score, 2)
                if score < self.gate.threshold * SURE_BELOW and self.source_fresh():
                    newest.meta["verified_t"] = t
                elif score < self.gate.threshold * SURE_BELOW:
                    # The pixels matched, and that is all we know: the source has not
                    # delivered a frame since `source_age_s`, so this may be a still
                    # screen or the last frame before it stopped. Recorded rather than
                    # verified, and the verdict reads it back.
                    newest.meta["source_age_s"] = round(float(self._source_age_s or 0.0), 2)
            return None
        jpeg = encode_jpeg(img, self.jpeg_quality)
        self.stats["encode_ms"] = round((time.monotonic() - t1) * 1000, 1)
        self.stats["kept"] += 1
        frame = Frame(
            jpeg=jpeg,
            width=img.width,
            height=img.height,
            t=t,
            display=self.display,
            changed=changed,
            diff=round(score, 2),
            meta={"grab_ms": self.stats["grab_ms"], "encode_ms": self.stats["encode_ms"], "backend": self.backend.name},
        )
        self.ring.push(frame)
        if self.on_frame:
            self.on_frame(frame)
        return frame

    def _run(self) -> None:
        period = 1.0 / max(self.fps, 0.1)
        while not self._stop.is_set():
            start = time.monotonic()
            try:
                self.capture_once()
            except Exception as exc:
                self.stats["errors"] += 1
                self.last_error = str(exc)
                # Said once, out loud: a capture that fails every frame used to be a
                # number in a stats dict and nothing else, so a session that could not
                # photograph its own desktop reported "no frames captured" and named
                # no cause. The first failure is the one worth reading.
                if self.stats["errors"] == 1:
                    print(
                        f"capture failed on backend {getattr(self.backend, 'name', type(self.backend).__name__)} "
                        f"for display {getattr(self.display, 'id', '?')}: {type(exc).__name__}: {exc}",
                        flush=True,
                    )
                # Before the first frame there is no stale observation to act on.
                if self.on_capture_lost is not None and not self._stop.is_set() and self.ring.newest() is not None:
                    self.on_capture_lost()
                    break
            elapsed = time.monotonic() - start
            # A caller waiting for a look of its own wakes this instead of waiting
            # out the period: a click that has to know the screen now cannot spend
            # a whole frame period asleep first.
            self._wake.wait(max(0.0, period - elapsed))
            self._wake.clear()

    def start(self) -> "Capturer":
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="drishti-capture", daemon=True)
            self._thread.start()
        return self

    def source_fresh(self) -> bool:
        """Whether the frame source has delivered inside the freshness window.

        A source that reads on demand is always fresh. A stream that has not delivered
        for longer than the window cannot date a matching look, so the look is not a
        verification: the pixels may be the screen, or they may be the last frame
        before it stopped.
        """
        return self._source_age_s is None or self._source_age_s <= SOURCE_STALE_S

    @property
    def source_age_s(self) -> float | None:
        """Seconds since the frame source last delivered, or None when it reads on demand."""
        return self._source_age_s

    def verify_now(self, timeout_s: float = 1.0) -> float | None:
        """Look at the screen now, and answer when that look happened.

        A change-gated capture keeps one frame while the screen holds still, so the
        newest frame's capture time is when the picture was first kept and says
        nothing about the screen now. A caller about to act on coordinates read from
        that picture asks for this first: the capture thread takes one more look and
        the frame's verification is stamped at the time of that look.

        Returns the session time of the look, or None when no look happened inside
        the timeout. None is not "the screen has not moved": a capture thread that
        has stopped is exactly the case this must not hide, so the caller treats it
        as no evidence. A look at a stream that has stopped delivering answers None
        for the same reason - the look happened, but it dated nothing.
        """
        if self._thread is None or self._stop.is_set():
            return None
        asked = self.clock.now()
        self._wake.set()
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            looked = self._looked_at
            if looked is not None and looked >= asked:
                return looked if self.source_fresh() else None
            time.sleep(0.005)
        return None

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout=2.0)
            self._thread = None
