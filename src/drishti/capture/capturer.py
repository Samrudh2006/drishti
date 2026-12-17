"""Continuous change-gated capture loop on a background thread."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

from PIL import Image

from drishti.clock import SessionClock
from drishti.engine.types import DisplayGeometry, Frame
from .gate import ChangeGate, encode_jpeg
from .mask import prepare
from .ring import FrameRing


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
        self._thread: threading.Thread | None = None
        self.stats: dict[str, float] = {"grabs": 0, "kept": 0, "errors": 0, "grab_ms": 0.0, "encode_ms": 0.0}
        self.last_error: str | None = None

    def capture_once(self) -> Frame | None:
        t = self.clock.now()
        t0 = time.monotonic()
        img: Image.Image = self.backend.grab(self.display, self.max_edge)
        if self.mask is not None:
            # Before anything else looks at the picture: the change gate and the
            # encoder both work on what may leave, so a masked-out window can never
            # reach a frame, a diff or the model.
            img = prepare(img, None, self.mask())
        t1 = time.monotonic()
        self.stats["grabs"] += 1
        self.stats["grab_ms"] = round((t1 - t0) * 1000, 1)
        keep, changed, score = self.gate.check(img, t)
        if not keep:
            # The screen still matches the newest kept frame: record that so the
            # observation clock measures real staleness, not gate hold time.
            newest = self.ring.newest()
            if newest is not None:
                newest.meta["verified_t"] = t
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
            self._stop.wait(max(0.0, period - elapsed))

    def start(self) -> "Capturer":
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="drishti-capture", daemon=True)
            self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2.0)
            self._thread = None
