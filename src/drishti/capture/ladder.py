"""The capture ladder: try the best call first, fall back honestly, come back up.

Windows offers several ways to read pixels off the screen, and each one fails in
its own conditions:

* PrintWindow can render a window that another window covers, which nothing else
  here can, but it works per window and some GPU-composited windows still come
  back empty.
* BitBlt (what `mss` uses) is always available and fast, but on some drivers it
  returns a black frame for hardware-accelerated content, and it cannot see a
  window that sits behind another one.
* DXGI Desktop Duplication is the fast path and it stops the moment the display
  sleeps, a secure desktop appears, or the driver resets.

So the client keeps them in one ordered list: it walks down when a rung raises
or returns a dead (black) frame, and walks back up once the top rung is worth
retrying. A dead frame is the important case, because a capture call that
"succeeds" and returns black is the failure mode that makes an agent click on
nothing.

This module is platform independent and runs everywhere: the rungs are injected,
which is what lets the whole ladder be tested on a Linux box. The ctypes rungs
themselves live in `win_capture.py`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Protocol, Sequence, runtime_checkable

from PIL import Image

from drishti.capture.gate import downscale

# One pixel at or below this luma counts as black when measuring a frame.
BLACK_LEVEL = 8
# A frame is dead when it is this dark on average AND this much of it is black.
# Both conditions, not either: a dark-mode window has a low mean and must not be
# mistaken for a dead capture.
MIN_MEAN_LUMA = 3.0
MAX_BLACK_FRACTION = 0.995
# Frames are measured on a downsampled copy: a dead frame is dead everywhere, and
# the full-resolution histogram costs real time on every frame at 4 fps.
SAMPLE_EDGE = 64


class CaptureUnavailable(RuntimeError):
    """No rung of the ladder could produce a usable frame."""


@dataclass(frozen=True)
class FrameStats:
    mean_luma: float
    black_fraction: float


@runtime_checkable
class Display(Protocol):
    """The slice of a display geometry a rung needs (the vendored DisplayGeometry)."""

    x: float
    y: float
    width_pt: float
    height_pt: float


@runtime_checkable
class Rung(Protocol):
    """One way to read the screen."""

    name: str

    def available(self) -> bool:
        """Whether this call can work at all on this machine right now."""

    def grab(self, display: Display, max_edge: int) -> Image.Image:
        """One native-resolution frame. The ladder downsizes it afterwards."""


def frame_stats(img: Image.Image, *, sample_edge: int = SAMPLE_EDGE) -> FrameStats:
    """Mean luma (0..255) and the black fraction of an image.

    Measured on a box-reduced copy. `Image.reduce` is the fast path here: on a
    1920x1080 frame it costs about 1.5 ms, against 2.9 ms for a BOX resize to the
    same size and 5.7 ms for a full-resolution histogram.
    """
    factor = max(1, min(img.width, img.height) // max(1, sample_edge))
    small = img.reduce(factor) if factor > 1 else img
    gray = small if small.mode == "L" else small.convert("L")
    hist = gray.histogram()
    total = max(1, gray.width * gray.height)
    black = sum(hist[: BLACK_LEVEL + 1]) / float(total)
    weighted = float(sum(i * count for i, count in enumerate(hist)))
    return FrameStats(mean_luma=weighted / float(total), black_fraction=black)


def is_dead_frame(
    img: Image.Image,
    *,
    min_mean_luma: float = MIN_MEAN_LUMA,
    max_black_fraction: float = MAX_BLACK_FRACTION,
) -> bool:
    """A frame that a capture call produced but that carries no picture."""
    if img.width < 2 or img.height < 2:
        return True
    stats = frame_stats(img)
    return stats.mean_luma <= min_mean_luma and stats.black_fraction >= max_black_fraction


@dataclass
class RungStats:
    attempts: int = 0
    successes: int = 0
    errors: int = 0
    dead: int = 0
    last_error: str | None = None


class CaptureLadder:
    """An ordered list of rungs that behaves like one capture backend.

    `grab()` matches what the engine's Capturer expects from a backend, so the
    ladder can be handed to it in place of `mss` without touching the loop.
    """

    def __init__(
        self,
        rungs: Sequence[Rung],
        *,
        reprobe_after: int = 60,
        dead_check: Callable[[Image.Image], bool] | None = None,
    ) -> None:
        if not rungs:
            raise ValueError("the ladder needs at least one rung")
        self._rungs: list[Rung] = list(rungs)
        self._index = 0
        self._since_success = 0
        self._reprobe_after = max(1, int(reprobe_after))
        self._stats: dict[str, RungStats] = {rung.name: RungStats() for rung in self._rungs}
        self._dead_check = dead_check or is_dead_frame
        self._served: str | None = None
        self.switches = 0
        self.grabs = 0
        # When the rung that served last actually received a frame of its own, for
        # the rungs that receive frames rather than read the screen. The capturer
        # asks for this: a ladder sitting on a duplication rung that stopped
        # delivering must not have its matching looks called verifications. None
        # means the serving rung reads on demand, so its frames are current.
        self.delivered_monotonic: float | None = None

    @property
    def current(self) -> str:
        """The rung that would serve a frame now.

        Not simply the one the ladder sits on: a rung that cannot work on this
        machine is skipped by `grab`, so reporting it as current would tell a
        doctor command that capture is running somewhere it never can. The first
        rung at or below the index that reports itself available is the honest
        answer, and with nothing available the index is all there is to say.
        """
        for rung in self._rungs[self._index :]:
            if rung.available():
                return rung.name
        return self._rungs[self._index].name

    def names(self) -> list[str]:
        return [rung.name for rung in self._rungs]

    def grab(self, display: Display, max_edge: int) -> Image.Image:
        """The first usable frame from here down the ladder, or CaptureUnavailable."""
        if self._index > 0 and self._since_success >= self._reprobe_after:
            # The better rung may have recovered (a window came back to the
            # front, the driver reset finished, the display woke up).
            self._index = 0
            self._since_success = 0
        reasons: list[str] = []
        for i in range(self._index, len(self._rungs)):
            rung = self._rungs[i]
            stats = self._stats[rung.name]
            if not rung.available():
                reasons.append(f"{rung.name}: unavailable")
                continue
            stats.attempts += 1
            try:
                img = rung.grab(display, max_edge)
            except Exception as exc:  # a rung's failure is data, not a crash
                stats.errors += 1
                stats.last_error = f"{type(exc).__name__}: {exc}"
                reasons.append(f"{rung.name}: {stats.last_error}")
                continue
            if self._dead_check(img):
                stats.dead += 1
                stats.last_error = "dead frame (black)"
                reasons.append(f"{rung.name}: dead frame (black)")
                continue
            stats.successes += 1
            if self._served is not None and self._served != rung.name:
                # The rung that serves frames actually changed, which is the
                # number worth reporting: it says how often the client had to
                # move, not how often it looked.
                self.switches += 1
            self._served = rung.name
            self.delivered_monotonic = getattr(rung, "delivered_monotonic", None)
            self._index = i
            self._since_success += 1
            self.grabs += 1
            # Same contract as the engine's own backends: the caller gets a
            # frame already capped to max_edge, whatever rung produced it.
            return downscale(img, max_edge)
        raise CaptureUnavailable("; ".join(reasons) or "no rung available")

    def describe(self) -> dict[str, object]:
        """The state a doctor command prints: where the ladder sits and why."""
        return {
            "current": self.current,
            "grabs": self.grabs,
            "switches": self.switches,
            "reprobe_after": self._reprobe_after,
            "rungs": [
                {
                    "name": rung.name,
                    "available": bool(rung.available()),
                    # A rung that says it cannot run and not why leaves the probe
                    # with nothing to act on, so a rung may explain itself.
                    "note": str(rung.note()) if hasattr(rung, "note") else "",
                    "attempts": self._stats[rung.name].attempts,
                    "successes": self._stats[rung.name].successes,
                    "errors": self._stats[rung.name].errors,
                    "dead": self._stats[rung.name].dead,
                    "last_error": self._stats[rung.name].last_error,
                }
                for rung in self._rungs
            ],
        }
