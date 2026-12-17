"""What a frame may show before it leaves this machine.

Two rules, and they are the two that are easy to get wrong in a way every test
still passes:

* **Black out everything that is not the shared app.** A frame is the app's
  windows and nothing else. This is a pure function of the picture, the region and
  the mask, so both capture paths call the same one and a test can look at the
  pixels instead of at a decision.
* **A password field that cannot be ruled out is not sent.** The question only
  arises for a field, and only for a field in the app being shared: failing closed
  on the focused element of any process makes the agent blind whenever an elevated
  window has focus, which is a worse failure than the one it prevents.

The mask is load-bearing, so the test for it looks at pixels. A test that only
checks the decision would stay green with the masking call deleted.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping

from PIL import Image, ImageChops, ImageDraw

# What the masked-away part of a frame is: no colour, no content, nothing.
BLACK = (0, 0, 0)

# Roles that are a text field. The question "is this a password field" is only
# asked of one of these; a button has no secret to show.
FIELD_ROLES = ("edit", "text", "password", "field", "textbox", "spinner")


def _rects(rects: Iterable[Any] | None) -> list[tuple[int, int, int, int]]:
    """Only a (x, y, w, h) with a real area is a mask rectangle."""
    out = []
    for rect in rects or ():
        if not isinstance(rect, (list, tuple)) or len(rect) != 4:
            continue
        x, y, w, h = (int(value) for value in rect)
        if w > 0 and h > 0:
            out.append((x, y, w, h))
    return out


def prepare(image: Image.Image, region: Any = None, mask: Iterable[Any] | None = None) -> Image.Image:
    """The frame as it may leave: the shared app, and black everywhere else.

    `region` is (x0, y0, x1, y1) in the picture's own pixels - the area the app is
    allowed to occupy; None means the whole picture. `mask` is the app's windows as
    (x, y, w, h); None means the region is the whole of what may show. A mask that
    names no rectangle keeps nothing, which is the fail-closed answer: a frame with
    no windows to show is a frame of nothing.
    """
    if image.mode != "RGB":
        image = image.convert("RGB")
    out = Image.new("RGB", image.size, BLACK)
    keep = Image.new("L", image.size, 0)
    draw = ImageDraw.Draw(keep)
    if mask is None:
        # No windows named: the region is the whole of what may show.
        draw.rectangle((0, 0, image.width - 1, image.height - 1), fill=255)
    else:
        for x, y, w, h in _rects(mask):
            draw.rectangle((x, y, x + w - 1, y + h - 1), fill=255)
    if region is not None:
        # The region is a second, independent limit: what shows is the part of a
        # window that is inside it, not the union of the two.
        inside = Image.new("L", image.size, 0)
        x0, y0, x1, y1 = (int(value) for value in region)
        ImageDraw.Draw(inside).rectangle((x0, y0, x1, y1), fill=255)
        keep = ImageChops.multiply(keep, inside)
    out.paste(image, (0, 0), keep)
    return out


def is_field(role: str) -> bool:
    """Whether a role names something a person types into."""
    name = (role or "").lower()
    return any(word in name for word in FIELD_ROLES)


def secret_focus(report: Mapping[str, Any] | None, *, shared_app: str = "") -> tuple[bool, str]:
    """Whether the frame must be withheld, and why.

    `report` is what the client knows about the focused element: its role, whether
    it is a secure field, and which app owns it. `shared_app` is the app this frame
    is of, when the session shares one app.
    """
    if not isinstance(report, Mapping) or not report:
        # Nothing focused, or nothing reported. A frame of a whole desktop with no
        # field in play is not a password frame, so this is not a reason to go blind.
        return False, "nothing focused"
    app = str(report.get("app") or "")
    if shared_app and app and app != shared_app:
        # The focused element belongs to another process. It is not in this frame, so
        # it cannot be what this frame shows, and failing closed here is what makes
        # an elevated window blind the agent for the whole run.
        return False, f"the focused element is in {app}, which is not the shared app"
    secure = report.get("secure")
    if secure is True:
        return True, "the focused element is a password field, so no frame is sent"
    role = str(report.get("role") or "")
    if not is_field(role):
        return False, "the focused element is not a field"
    if secure is False:
        return False, "the focused field is not a password field"
    # The client could not say. For a field, that is the answer that withholds.
    return True, "I cannot tell whether the focused field is a password field, so no frame is sent"


def frame_for_model(
    image: Image.Image,
    *,
    region: Any = None,
    mask: Iterable[Any] | None = None,
    focus: Mapping[str, Any] | None = None,
    shared_app: str = "",
) -> Image.Image | None:
    """The frame to send, or None when it must not be sent at all.

    One call, so the two capture paths cannot drift: the password rule first (there
    is no point masking a frame that is not going), then the mask.
    """
    withhold, _ = secret_focus(focus, shared_app=shared_app)
    if withhold:
        return None
    return prepare(image, region, mask)
