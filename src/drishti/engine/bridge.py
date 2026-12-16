"""The arithmetic of the bridge between a command and a client.

Six small decisions the protocol makes on every line, each of them a place a
mistake is visible to the person watching:

- where a command points on the frame, so a click lands where the model meant;
- whether the frame the command was written against still shows what the model
  saw, so a stale click is caught before it lands somewhere else;
- which region a `copy` takes, and whether there is enough of it to be worth
  sending;
- the serial in a command id, so an ack can be matched to its line;
- whether a client refusal is one the planner can work around, and what to tell
  it;
- a client-clock time on the session clock, so a latency figure means something.

The command grammar itself (`drishti.engine.commands`) is still the vendored one; this
module asks it which verbs are element references and which carry coordinates,
and answers everything else itself.
"""

from __future__ import annotations

import base64
from io import BytesIO
from typing import Any, Sequence

from PIL import Image

from drishti.engine.commands import COORD_VERBS, ELEMENT_REF_VERBS

__all__ = [
    "MAX_RECOVERIES",
    "aim_point",
    "crop_png",
    "hint_for_refusal",
    "is_stale",
    "serial",
    "session_time",
]

STALE_AFTER_S = 1.5
# Around the point a command names: a click lands within a few pixels of it, so
# a change this close is a change to the thing being clicked.
AIM_MARGIN_PX = 8
MIN_CROP_PX = 2

MAX_RECOVERIES = 2

# Client refusals the planner can work around. Nothing was posted for any of
# them, so another turn is safe. A safety denial, a failed post or anything
# unknown still stops the task, and so does every refusal in Drive mode, where
# the real pointer and keyboard are in play.
REFUSAL_HINTS: dict[str, str] = {
    "no_target_app": 'no app is receiving input yet. Write open "App name" for the app you need, or click '
    "inside one of its windows first; system-wide shortcuts such as Spotlight do not work here.",
    "open_not_found": "no app or folder has that name on this computer. Use the exact app name, or do the job "
    "in an app that is already open.",
    "off_target_app": "this session is limited to one app, so another app or a folder cannot be opened. Do the "
    "task inside the shared app, or tell the user with say what you need them to share.",
    "element_disabled": "that element is disabled right now. Look at the screenshot for what must happen first.",
    "off_target_element": "that element is not in the app you are working in. Use the elements listed this turn.",
}


def aim_point(cmd: Any, frame: Any) -> dict[str, int] | None:
    """Where on the frame this command points, or None when it points nowhere.

    An element reference aims at the middle of the element, because the model
    names the box and the click has to land inside it. A coordinate command
    aims at its own numbers, with `x1`/`y1` for a drag.
    """
    if cmd.verb in ELEMENT_REF_VERBS:
        element = cmd.args["element"]
        return {
            "x": element["x"] + element["w"] // 2,
            "y": element["y"] + element["h"] // 2,
            "display": frame.meta.get("display", 0),
        }
    if cmd.verb not in COORD_VERBS:
        return None
    args = cmd.args
    return {
        "x": args.get("x", args.get("x1")),
        "y": args.get("y", args.get("y1")),
        "display": frame.meta.get("display", 0),
    }


def screen_point(aim: dict[str, int] | None, displays: Sequence[Any]) -> tuple[int, int] | None:
    """The virtual-screen pixel an aim point lands on, or None if it cannot be placed.

    A frame is one monitor, so its coordinates start at that monitor's top-left
    corner, while an overlay window is positioned in the virtual-screen space that
    spans every monitor. The monitor's own origin is added here and nowhere else:
    this is the only arithmetic between the point a click uses and the point an
    indicator is drawn at, so the two cannot drift apart.

    `scale` is deliberately not applied. The process is per-monitor DPI aware, so
    frame coordinates, display rects and injected clicks are all physical pixels
    already; multiplying by the scale factor would put the indicator somewhere
    else on a 150% display, which is the mistake this comment exists to prevent.

    None means "do not draw": no point, no monitor that matches, or a point outside
    the monitor it claims to be on.
    """
    if aim is None:
        return None
    wanted = aim.get("display", 0)
    chosen = next((d for d in displays if d.display_id == wanted), None)
    if chosen is None and len(displays) == 1:
        chosen = displays[0]  # one monitor: the number cannot mean anything else
    if chosen is None:
        return None
    x, y = aim.get("x"), aim.get("y")
    if x is None or y is None:
        return None
    if not (0 <= x < chosen.width_pt and 0 <= y < chosen.height_pt):
        return None
    return int(chosen.x) + int(x), int(chosen.y) + int(y)


def crop_png(frame: Any, args: dict[str, Any]) -> dict[str, Any] | None:
    """A `copy X Y W H` region as base64 PNG with its size, or None.

    None means there is nothing worth sending: the region is off the frame, or
    it is a sliver of one or two pixels, which is a bad rectangle rather than a
    picture of anything.
    """
    try:
        image = Image.open(BytesIO(frame.jpeg))
        left = max(0, args["x"])
        top = max(0, args["y"])
        right = min(image.width, args["x"] + args["w"])
        bottom = min(image.height, args["y"] + args["h"])
        if right - left < MIN_CROP_PX or bottom - top < MIN_CROP_PX:
            return None
        crop = image.crop((left, top, right, bottom)).convert("RGB")
        buffer = BytesIO()
        crop.save(buffer, "PNG")
    except Exception:
        return None
    return {"png": base64.b64encode(buffer.getvalue()).decode("ascii"), "width": crop.width, "height": crop.height}


def is_stale(cmd: Any, frame: Any, latest: Any, now: float) -> bool:
    """True when the screen moved under a command written against an older frame.

    Three things make a command safe to run anyway: the client re-reads an
    element itself before acting on it; the frame is the newest one; the frame
    is younger than the staleness window. A different display size means the
    whole screen moved. Otherwise only the pixels around the point matter: a
    clock ticking in the corner does not invalidate a click on a button.
    """
    if cmd.verb in ELEMENT_REF_VERBS:
        return False
    point = aim_point(cmd, frame)
    if not point or latest is frame or now - frame.t <= STALE_AFTER_S:
        return False
    if (frame.width, frame.height, frame.meta.get("display")) != (
        latest.width,
        latest.height,
        latest.meta.get("display"),
    ):
        return True
    if frame.jpeg == latest.jpeg:
        return False
    x, y = point["x"], point["y"]
    to_x, to_y = cmd.args.get("x2", x), cmd.args.get("y2", y)
    box = (
        min(x, to_x) - AIM_MARGIN_PX,
        min(y, to_y) - AIM_MARGIN_PX,
        max(x, to_x) + AIM_MARGIN_PX + 1,
        max(y, to_y) + AIM_MARGIN_PX + 1,
    )

    def around(image_frame: Any) -> bytes:
        with Image.open(BytesIO(image_frame.jpeg)) as image:
            return image.crop(box).tobytes()

    return around(frame) != around(latest)


def serial(cmd_id: Any) -> int:
    """`c_000000000012` -> 12; 0 for anything else (no command has run yet)."""
    if isinstance(cmd_id, str) and cmd_id.startswith("c_") and cmd_id[2:].isdigit() and len(cmd_id) <= 24:
        return int(cmd_id[2:])
    return 0


def hint_for_refusal(error: Any, mode: Any) -> str | None:
    """What to tell the planner about a refusal it can work around, else None.

    Only a mode where nothing was posted qualifies: in Drive mode the real
    pointer and keyboard are in play, so a retry is not free.
    """
    if not isinstance(error, str) or mode not in ("background", "dry-run"):
        return None
    return REFUSAL_HINTS.get(error.split(":")[0].strip())


def session_time(at: Any, frame: Any) -> float | None:
    """A client-clock time on the session clock, or None without both times.

    The offset comes from the newest frame: its client timestamp against when it
    reached the brain. On loopback that is the upload time, a few milliseconds.
    """
    client_ts = frame.meta.get("client_ts") if frame is not None else None
    if not isinstance(at, (int, float)) or not isinstance(client_ts, (int, float)):
        return None
    offset: float = at + (frame.t - client_ts)
    return offset
