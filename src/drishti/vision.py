"""One frame source, two places a frame can come from.

A screen frame and a camera frame go to the same model through the same call,
because the model does not care where the picture came from - only what is in it.
What differs is permission: a screen is what the user asked the agent to watch, a
camera is a lens pointed at their room, so it is off until it is asked for and it
goes off again when the task ends.

Three rules, all enforced here rather than trusted:

* **Never automatic.** `Camera.open()` is the only way on, it must be given a
  reason, and nothing in this module calls it on its own.
* **Visible while on.** `Camera.indicator()` is what the pill draws, and it is
  true exactly while the device is open.
* **Off when the task ends.** `Camera.close()` is idempotent, and the task runner
  closes it in a `finally`.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from PIL import Image


class CameraUnavailable(RuntimeError):
    """There is no camera, or no way to read one on this machine."""


class CameraOff(RuntimeError):
    """Something asked for a camera frame while the camera was off."""


@runtime_checkable
class VisionSource(Protocol):
    """Anything that can hand the model one frame."""

    kind: str

    def grab(self) -> Image.Image: ...

    def describe(self) -> str: ...


@dataclass
class ScreenSource:
    """The screen, through whatever backend the client already uses."""

    backend: Any
    display: Any
    max_edge: int = 1280
    kind: str = "screen"

    def grab(self) -> Image.Image:
        from drishti.capture import vault

        image: Image.Image = self.backend.grab(self.display, self.max_edge)
        # The model is on the other end of this frame, so a password manager's window is
        # blacked out before it goes. Same rule as the session's capturer.
        image, _note = vault.black_out_frame(image, self.display)
        return image

    def describe(self) -> str:
        return "the screen"


@dataclass
class Camera:
    """The webcam: explicit on, explicit off, and visible in between."""

    backend: Any = None
    device: str = ""
    max_edge: int = 1280
    kind: str = "camera"
    reason: str = ""
    frames: int = 0
    opened_at: float = 0.0
    denied: int = 0
    _open: bool = False

    # -- state -------------------------------------------------------------

    def is_on(self) -> bool:
        return self._open

    def indicator(self) -> bool:
        """What the pill draws: true exactly while the device is open."""
        return self._open

    def open(self, *, reason: str) -> None:
        """Turn the camera on, for a stated reason. Never called on its own."""
        if not reason.strip():
            raise CameraUnavailable("a camera is only opened for a stated reason")
        if self._open:
            return
        backend = self.backend or default_backend()
        backend.open(self.device)
        self.backend = backend
        self._open = True
        self.reason = reason

    def close(self) -> None:
        """Turn it off. Safe to call twice, and called in a finally by the runner."""
        if not self._open:
            return
        try:
            if self.backend is not None:
                self.backend.close()
        finally:
            self._open = False
            self.reason = ""

    def grab(self) -> Image.Image:
        if not self._open:
            raise CameraOff("the camera is off")
        image: Image.Image = self.backend.grab(self.max_edge)
        self.frames += 1
        return image

    def describe(self) -> str:
        return "the camera" + (f" ({self.reason})" if self.reason else "")


# -- backends ----------------------------------------------------------------


class FfmpegBackend:
    """One frame at a time through ffmpeg, which the tree already uses for video.

    On Windows this is DirectShow (`-f dshow`), on Linux v4l2. One process per
    frame is slow but honest: the camera is not held open between grabs, which is
    the behaviour a camera wants.
    """

    def __init__(self, device: str = "", input_format: str = "") -> None:
        self.ffmpeg = shutil.which("ffmpeg")
        self.device = device
        self.input_format = input_format or ("dshow" if _on_windows() else "v4l2")
        self._folder = ""

    def open(self, device: str = "") -> None:
        if not self.ffmpeg:
            raise CameraUnavailable("ffmpeg is not installed, so no camera can be read")
        if device:
            self.device = device
        self._folder = tempfile.mkdtemp(prefix="drishti-camera-")

    def grab(self, max_edge: int) -> Image.Image:
        if not self.ffmpeg:
            raise CameraUnavailable("ffmpeg is not installed")
        target = Path(self._folder or tempfile.mkdtemp()) / "frame.png"
        source = ["-f", self.input_format, "-i", self.device or "default"]
        command = [self.ffmpeg, "-hide_banner", "-loglevel", "error", *source, "-frames:v", "1", "-y", str(target)]
        finished = subprocess.run(command, capture_output=True, timeout=20)
        if finished.returncode != 0 or not target.exists():
            tail = (finished.stderr or b"").decode("utf-8", "replace").strip().splitlines()[-1:]
            raise CameraUnavailable(f"ffmpeg could not read the camera: {tail[0] if tail else 'no output'}")
        image = Image.open(target).convert("RGB")
        if max(image.size) > max_edge:
            image.thumbnail((max_edge, max_edge))
        return image

    def close(self) -> None:
        if self._folder:
            shutil.rmtree(self._folder, ignore_errors=True)
            self._folder = ""


class OpenCvBackend:
    """A camera through cv2, when it is installed: one open device, cheap frames."""

    def __init__(self) -> None:
        self._capture: Any = None
        self._cv2: Any = None

    def open(self, device: str = "") -> None:
        try:
            import cv2  # type: ignore[import-not-found]
        except Exception as exc:
            raise CameraUnavailable(f"opencv is not installed: {exc}") from exc
        index = int(device) if device.isdigit() else 0
        capture = cv2.VideoCapture(index)
        if not capture.isOpened():
            raise CameraUnavailable("the camera would not open")
        self._cv2 = cv2
        self._capture = capture

    def grab(self, max_edge: int) -> Image.Image:
        if self._capture is None:
            raise CameraUnavailable("the camera is not open")
        ok, frame = self._capture.read()
        if not ok:
            raise CameraUnavailable("the camera returned no frame")
        image = Image.fromarray(self._cv2.cvtColor(frame, self._cv2.COLOR_BGR2RGB))
        if max(image.size) > max_edge:
            image.thumbnail((max_edge, max_edge))
        return image

    def close(self) -> None:
        if self._capture is not None:
            self._capture.release()
            self._capture = None


def _on_windows() -> bool:
    import sys

    return sys.platform == "win32"


def default_backend() -> Any:
    """OpenCV when it is there, otherwise ffmpeg: both are permissively licensed."""
    try:
        import cv2  # noqa: F401
    except Exception:
        return FfmpegBackend()
    return OpenCvBackend()


# -- the refusal path --------------------------------------------------------

ASK_CAMERA = {
    "en": "The camera is off. Shall I turn it on for this?",
    "tenglish": "Camera off lo undi. Idi chudataniki on cheyyala?",
    "te": "కెమెరా ఆఫ్‌లో ఉంది. దీని కోసం ఆన్ చేయాలా?",
    "hi": "कैमरा बंद है। इसके लिए चालू करूँ?",
}


def ask_for_camera(language: str = "en") -> str:
    """One question, in the user's language, instead of opening a lens silently."""
    return ASK_CAMERA.get(language, ASK_CAMERA["en"])


@dataclass
class CameraUse:
    """The result of asking to use the camera: on, or a question instead."""

    ok: bool
    question: str = ""
    reason: str = ""
    camera: Camera | None = None
    opened_here: bool = False


def use_camera(camera: Camera, *, reason: str, language: str = "en", approved: bool = False) -> CameraUse:
    """Open the camera only when it was asked for, and say so when it was not.

    `approved` is the user's yes. Without it the camera stays shut and the caller
    gets the question to ask them.
    """
    if camera.is_on():
        return CameraUse(ok=True, camera=camera, reason=reason)
    if not approved:
        camera.denied += 1
        return CameraUse(ok=False, question=ask_for_camera(language), reason=reason)
    camera.open(reason=reason)
    return CameraUse(ok=True, camera=camera, reason=reason, opened_here=True)


@dataclass
class TaskCamera:
    """Closes the camera when the task ends, however the task ends."""

    camera: Camera
    opened: bool = field(default=False)

    def __enter__(self) -> Camera:
        self.opened = self.camera.is_on()
        return self.camera

    def __exit__(self, *exc: object) -> None:
        if self.opened:
            self.camera.close()
