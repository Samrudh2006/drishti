"""Frame space and screen space, and the one conversion between them.

The model writes coordinates in FRAME space: the picture it was shown, which the
capture caps at `max_edge`. The client acts in SCREEN space: the display's own
pixels. Those are the same numbers only when the frame was not downscaled, which
is why a 640x360 fixture frame never shows the difference and a 1920x1080 laptop
always does: at the cap, a click at the centre of the frame (640, 360) is a click
at (960, 540) on the screen, and without this conversion it lands 320 px left and
180 px high of where the model meant.

The invariant, so nobody has to work it out again:

- everything the model writes is frame space, because the frame is what it saw;
- everything the client supplies by name - element centres, window rects, the
  display's own size - is already screen space, and is never converted here.

The conversion is per axis, because a frame capped on one edge can have a
different ratio on the other, and it rounds to nearest and clamps to the display,
so no click can land outside the screen it was aimed at.
"""

from __future__ import annotations

from typing import Any


# The two spaces, named. A number means nothing without one, and two paths that
# each work out which space they are in is how a 960x540 capture of a 1920x1080
# desktop ended up with the pointer and the element table disagreeing about the
# same pixels: one multiplied, the other dropped.
FRAME = "frame"
SCREEN = "screen"


def origin_for(display: Any) -> tuple[float, float]:
    """The display's top-left corner in the desktop's space, or (0, 0) when it says nothing.

    A frame is one monitor and starts at that monitor's own corner; the desktop is
    the space the monitors are placed in, and a monitor that is not the first does
    not start at (0, 0). Windows and X11 both publish that corner (`rcMonitor`,
    `xrandr`'s monitor rect), it is already carried on `DisplayGeometry`, and this
    is the only place it is read - so a frame point and a desktop point cannot be
    the same number on one monitor and a different one on another.
    """
    if display is None:
        return 0.0, 0.0
    try:
        return float(getattr(display, "x", 0.0) or 0.0), float(getattr(display, "y", 0.0) or 0.0)
    except (TypeError, ValueError):
        return 0.0, 0.0


def convert(
    x: Any,
    y: Any,
    *,
    space_from: str,
    space_to: str,
    frame: Any,
    display: Any,
    clamp_to_display: bool = False,
) -> tuple[int, int]:
    """One point from one space to the other. The only conversion there is.

    Both directions live here so the two cannot drift: a caller says which space
    its numbers are in, and the arithmetic is in one place with one test. A
    conversion with nothing to scale by (no display record and no scale on the
    frame) is the identity, which is the honest answer rather than a guess.
    """
    if space_from == space_to:
        return int(x), int(y)
    scale = scale_for(frame, display)
    if scale is None:
        return int(x), int(y)
    scale_x, scale_y = scale
    origin_x, origin_y = origin_for(display)
    if space_from == FRAME and space_to == SCREEN:
        screen_x, screen_y = float(x) * scale_x, float(y) * scale_y
        if clamp_to_display:
            # A point outside the monitor cannot be clicked, so it is clamped to the
            # monitor the frame belongs to - before the origin is added, because the
            # frame's extent is that monitor's and not the desktop's.
            display_w = int(getattr(display, "width_pt", 0) or 0)
            display_h = int(getattr(display, "height_pt", 0) or 0)
            if display_w > 0:
                screen_x = min(max(screen_x, 0.0), display_w - 1)
            if display_h > 0:
                screen_y = min(max(screen_y, 0.0), display_h - 1)
        return round(screen_x + origin_x), round(screen_y + origin_y)
    if space_from == SCREEN and space_to == FRAME:
        if scale_x <= 0 or scale_y <= 0:
            return int(x), int(y)
        return round((float(x) - origin_x) / scale_x), round((float(y) - origin_y) / scale_y)
    raise ValueError(f"no conversion from {space_from!r} to {space_to!r}")


def scale_for(frame: Any, display: Any) -> tuple[float, float] | None:
    """Screen pixels per frame pixel, per axis, or None when there is nothing to scale.

    When the display record is missing, the frame's own `meta["scale"]` is used: the
    capture knows what it downscaled by, and it is the only thing that knows. Returning
    None here is what made a 960x540 capture of a 1920x1080 desktop look like a 1:1
    frame: every element within a pixel of the right or bottom edge was then "outside
    the frame" and dropped, and a pointer was given frame numbers as though they were
    screen numbers, so its strokes landed at half distance. Three symptoms, one cause,
    found on a Windows runner on 19 December.
    """
    if frame is None:
        return None
    if display is None:
        meta = getattr(frame, "meta", None)
        own = meta.get("scale") if isinstance(meta, dict) else None
        if isinstance(own, (int, float)) and not isinstance(own, bool) and float(own) > 0:
            return float(own), float(own)
        return None
    frame_w = getattr(frame, "width", 0) or 0
    frame_h = getattr(frame, "height", 0) or 0
    display_w = getattr(display, "width_pt", 0) or 0
    display_h = getattr(display, "height_pt", 0) or 0
    if min(frame_w, frame_h, display_w, display_h) <= 0:
        return None
    return float(display_w) / float(frame_w), float(display_h) / float(frame_h)


def to_screen(x: Any, y: Any, frame: Any, display: Any) -> tuple[int, int]:
    """One point in frame space as a point in screen space.

    The conversion is `convert`'s and the clamping is `convert`'s too, asked for:
    this function decides only whether a clamp is wanted. It has no arithmetic of
    its own, which is what `tests/test_one_conversion.py` pins - a path that kept a
    copy would go on working when the shared conversion was taken away, and that is
    the fault the test exists to catch.

    An identity conversion is not clamped: a click on the frame's right or bottom
    edge is a real pixel, and pulling it one pixel inward would move it.
    """
    scale = scale_for(frame, display)
    clamp = scale is not None and scale != (1.0, 1.0)
    return convert(
        x, y, space_from=FRAME, space_to=SCREEN, frame=frame, display=display, clamp_to_display=clamp
    )


def to_screen_size(w: Any, h: Any, frame: Any, display: Any) -> tuple[int, int]:
    """A width and height in frame space as a width and height in screen space.

    No clamping: a box that runs off the edge of the screen is the model's business,
    and pulling its size in would move the far edge somewhere the model never asked
    for. Only points are clamped, because a point outside the screen cannot be clicked.
    """
    scale = scale_for(frame, display)
    if scale is None:
        return int(w), int(h)
    scale_x, scale_y = scale
    return round(float(w) * scale_x), round(float(h) * scale_y)


def to_screen_length(value: Any, frame: Any, display: Any) -> int:
    """A radius in frame space as a radius in screen space.

    The smaller of the two scales, so a circle drawn on a frame that is not square
    stays inside the shape the model drew instead of bulging on one axis.
    """
    scale = scale_for(frame, display)
    if scale is None:
        return int(value)
    return round(float(value) * min(scale))


# The verbs whose arguments are a point the model wrote in frame space.
POINT_VERBS = {"click", "double", "move", "drag", "scroll"}


def scaled_command(command: Any, frame: Any, display: Any) -> Any:
    """The same command with its point arguments in screen space.

    Used by paths that parse a model line outside the engine adapter - the direct
    command lane - so they convert the same way the engine does. A command with no
    point arguments, or a frame with nothing to scale by, is returned untouched.
    """
    verb = getattr(command, "verb", "")
    if verb not in POINT_VERBS:
        return command
    args = dict(getattr(command, "args", {}) or {})
    if verb == "drag":
        args["x1"], args["y1"] = to_screen(args.get("x1", 0), args.get("y1", 0), frame, display)
        args["x2"], args["y2"] = to_screen(args.get("x2", 0), args.get("y2", 0), frame, display)
    elif "x" in args and "y" in args:
        args["x"], args["y"] = to_screen(args["x"], args["y"], frame, display)
    else:
        return command
    from drishti.engine.commands import Command

    return Command(verb=verb, args=args, raw=getattr(command, "raw", ""))


def to_frame(x: Any, y: Any, frame: Any, display: Any) -> tuple[int, int]:
    """One point in screen space as a point in frame space: the inverse of to_screen.

    The client reads its accessibility tree in screen pixels, and the model reads the
    frame, so element centres have to be expressed in the frame before they are sent.
    Without this a downscaled frame would carry element centres outside its own size
    and they would be dropped as off-frame.
    """
    scale = scale_for(frame, display)
    if scale is None:
        return int(x), int(y)
    scale_x, scale_y = scale
    frame_w = int(getattr(frame, "width", 0) or 0)
    frame_h = int(getattr(frame, "height", 0) or 0)
    origin_x, origin_y = origin_for(display)
    fx = round((float(x) - origin_x) / scale_x)
    fy = round((float(y) - origin_y) / scale_y)
    if frame_w > 0:
        fx = min(max(fx, 0), frame_w - 1)
    if frame_h > 0:
        fy = min(max(fy, 0), frame_h - 1)
    return fx, fy
