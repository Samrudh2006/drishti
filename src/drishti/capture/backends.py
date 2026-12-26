"""Screen grab backends. Each returns a PIL image already at the target size.

- ScreenCaptureKit (macOS 14+): SCScreenshotManager with an SCContentFilter
  that can exclude apps by bundle id. The GPU scales to the target size, so a
  5K display costs about the same as a 1280 px one.
- mss: portable fallback (CGWindowListCreateImage on macOS). Scales on CPU.
"""

from __future__ import annotations

import sys
import threading
import time
from collections.abc import Callable
from typing import Any

from PIL import Image

from drishti.engine.types import DisplayGeometry
from .gate import downscale, fit_size


class CaptureError(RuntimeError):
    pass


def _cgimage_to_pil(cgimage: Any) -> Image.Image:
    import Quartz as Q

    w = Q.CGImageGetWidth(cgimage)
    h = Q.CGImageGetHeight(cgimage)
    bpr = Q.CGImageGetBytesPerRow(cgimage)
    data = Q.CGDataProviderCopyData(Q.CGImageGetDataProvider(cgimage))
    img = Image.frombuffer("RGBA", (w, h), bytes(data), "raw", "BGRA", bpr, 1)
    return img.convert("RGB")


def _wait(fn: Callable[..., Any], timeout: float = 5.0) -> Any:
    """Call an ObjC API that takes a completion handler; block for its result."""
    done = threading.Event()
    box: dict[str, Any] = {}

    def handler(*args: Any) -> None:
        box["args"] = args
        done.set()

    fn(handler)
    if not done.wait(timeout):
        raise CaptureError("ScreenCaptureKit timed out")
    return box["args"]


class SCKBackend:
    name = "screencapturekit"

    def __init__(self, exclude_bundle_ids: list[str] | None = None, shows_cursor: bool = True):
        import ScreenCaptureKit  # noqa: F401  (import check)

        self.exclude = set(exclude_bundle_ids or [])
        self.shows_cursor = shows_cursor
        self._filter: Any = None
        self._filter_display: int | None = None
        self._filter_at = 0.0

    def _content(self) -> Any:
        import ScreenCaptureKit as SCK

        content, error = _wait(
            lambda h: (
                SCK.SCShareableContent.getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_(
                    False, True, h
                )
            )
        )
        if content is None:
            raise CaptureError(f"no shareable content (Screen Recording permission?): {error}")
        return content

    def _get_filter(self, display: DisplayGeometry) -> Any:
        import ScreenCaptureKit as SCK

        now = time.monotonic()
        if self._filter is not None and self._filter_display == display.display_id and now - self._filter_at < 5.0:
            return self._filter
        content = self._content()
        sc_display = next((d for d in content.displays() if int(d.displayID()) == display.display_id), None)
        if sc_display is None:
            raise CaptureError(f"display {display.display_id} not shareable")
        apps = [a for a in content.applications() if a.bundleIdentifier() in self.exclude]
        self._filter = SCK.SCContentFilter.alloc().initWithDisplay_excludingApplications_exceptingWindows_(
            sc_display, apps, []
        )
        self._filter_display = display.display_id
        self._filter_at = now
        return self._filter

    def grab(self, display: DisplayGeometry, max_edge: int) -> Image.Image:
        import ScreenCaptureKit as SCK

        filt = self._get_filter(display)
        w, h = fit_size(int(display.width_pt * display.scale), int(display.height_pt * display.scale), max_edge)
        cfg = SCK.SCStreamConfiguration.alloc().init()
        cfg.setWidth_(w)
        cfg.setHeight_(h)
        cfg.setShowsCursor_(self.shows_cursor)
        cfg.setScalesToFit_(True)
        image, error = _wait(
            lambda hnd: SCK.SCScreenshotManager.captureImageWithFilter_configuration_completionHandler_(filt, cfg, hnd)
        )
        if image is None:
            raise CaptureError(f"capture failed: {error}")
        return _cgimage_to_pil(image)


class MSSBackend:
    name = "mss"

    def __init__(self) -> None:
        import mss

        # An mss object is an open connection to the display server, and opening one
        # is the expensive half of a grab: 2.95 ms for a grab that opens its own,
        # 0.32 ms for the same grab on a connection already open (40 grabs each, X11
        # at 1920x1080, scripts/ci/measure_latency.py's plan phase). Every frame paid
        # it again.
        #
        # The connection is kept per thread rather than shared, because an mss object
        # is thread-affine on Windows: the capture thread owns its GDI device context,
        # and a one-shot capture on another thread must not take it from the loop that
        # streams frames. One per thread that captures, opened on its first grab and
        # closed when that thread's state is freed.
        self._mss = mss.MSS
        self._sessions = threading.local()

    def _session(self) -> Any:
        """This thread's connection, opened once."""
        session = getattr(self._sessions, "session", None)
        if session is None:
            session = self._mss()
            self._sessions.session = session
        return session

    def close(self) -> None:
        """Close this thread's connection. Called by `Capturer.stop()` and at exit."""
        session = getattr(self._sessions, "session", None)
        self._sessions.session = None
        if session is not None:
            try:
                session.close()
            except Exception:  # a connection that is already gone has nothing to close
                pass

    def grab(self, display: DisplayGeometry, max_edge: int) -> Image.Image:
        region = {
            "left": int(display.x),
            "top": int(display.y),
            "width": int(display.width_pt),
            "height": int(display.height_pt),
        }
        try:
            shot = self._session().grab(region)
        except Exception:
            # A connection outlives the state it was opened in: a screen that locked, a
            # display that changed, an X server that restarted. Those healed by
            # themselves while every grab opened its own; a kept one does not, so a
            # failed grab drops it and tries once more on a fresh connection. A second
            # failure is the real one and is raised as it is.
            self.close()
            shot = self._session().grab(region)
        # ScreenShot.bgra copies the whole buffer. Pillow can read raw directly
        # and still give us an independent RGB image.
        pixels = getattr(shot, "raw", None)
        if pixels is None:
            pixels = shot.bgra
        img = Image.frombytes("RGB", shot.size, pixels, "raw", "BGRX")
        return downscale(img, max_edge)


def make_backend(prefer: str = "auto", exclude_bundle_ids: list[str] | None = None) -> Any:
    errors: list[str] = []
    if sys.platform == "darwin":
        # Password managers are excluded by default, and an explicit list adds to them.
        from drishti.capture import vault

        exclude_bundle_ids = vault.default_excludes(exclude_bundle_ids)
    if prefer == "ladder":
        # Drishti's own Windows capture ladder (PrintWindow -> BitBlt -> DXGI ->
        # mss). Opt-in: "auto" still picks the backend that works today, so the
        # ladder is never the reason capture stops working.
        from drishti.capture.win_capture import default_ladder

        return default_ladder()
    if sys.platform == "win32":
        if exclude_bundle_ids:
            raise CaptureError("--exclude-app requires macOS. Windows captures the entire selected display.")
        if prefer in ("sck", "screencapturekit"):
            raise CaptureError("sck is macOS-only; use --capture-backend mss on Windows")
        if prefer == "auto":
            prefer = "mss"
    if prefer in ("auto", "sck", "screencapturekit"):
        try:
            return SCKBackend(exclude_bundle_ids)
        except Exception as exc:  # pyobjc missing or macOS < 14
            errors.append(f"sck: {exc}")
    if prefer in ("auto", "mss"):
        try:
            return MSSBackend()
        except Exception as exc:
            errors.append(f"mss: {exc}")
    raise CaptureError("; ".join(errors) or f"unknown capture backend {prefer}")
