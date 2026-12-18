"""The living mark: his eye, drawn from the run's own state.

The header used to carry a still picture of his eye. A picture is the wrong face
for a thing you talk to: it says the same thing whether the microphone is open,
a step is running or nothing is happening at all. So the eye is drawn here
instead, as shapes, and every motion it makes is driven by a fact the run
actually has.

Seven states, and the rule that keeps this honest:

============  ==============================================  =====================
state         what moves                                      what drives it
============  ==============================================  =====================
`idle`        a blink every few seconds, the iris drifting     the clock, and nothing else
`listening`   the pupil dilates, the marigold ring breathes    the state, and the real microphone level
`thinking`    the iris ring turns                              the state
`acting`      one light pass across the eye, once per step     each step that actually started
`approval`    nothing: the eye stops, the ring goes amber      the question that is waiting for an answer
`done`        one blink, then it settles                       the step that actually finished
`error`       the lid narrows, the ring goes amber-red         the failure
============  ==============================================  =====================

Two rules hold that table together:

* **Nothing animates without a source.** The ring only breathes on a level that
  came from the microphone (`PillModel.level`), the sweep only runs for a step
  that has a real start time, and the blink after a task only fires when a step
  really finished. A state with no source does not move; it is still, and the
  panel says so.
* **Still costs nothing.** Idle is a scheduled blink, not a polled one: the
  blink times are a closed form of the clock (`blink_times`), so the panel can
  compute when the next frame is needed without waking up in between, and the
  picture between two blinks is byte-identical.

Everything here is pure: `pose` is a function of the model and a time, `draw`
is a function of a pose. That is what lets the seven states be tested as data,
and what lets the same drawing be rendered at 2x into the design preview.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from PIL import Image, ImageChops, ImageDraw

from .palette import CREAM, KUMKUM, MARIGOLD, rgb, rgba
from .theme import PillTheme

# The eye's seven states, in the order a person meets them.
EYE_STATES = ("idle", "listening", "thinking", "acting", "approval", "done", "error")

# Idle: a blink every few seconds, with the gap jittered so it does not read as a
# metronome. The times are a closed form of the clock rather than a running timer,
# which is what lets a still panel sleep until the next one is due.
BLINK_PERIOD = 4.4
BLINK_SPREAD = 1.9
BLINK_SECONDS = 0.18
# The first blink after the eye comes to rest, so a panel that has just appeared
# looks alive within the first second without blinking on the very first frame.
BLINK_FIRST = 1.2
# The iris looks somewhere new once per blink, and gets there in this long. A
# continuous drift is prettier and costs a frame every frame; a glance that lands
# with the blink is a still picture in between, which is what lets a resting eye
# sleep for the four seconds between two of them.
GLANCE_SECONDS = 0.35

# How long a level sample counts as the microphone's current reading. A sample
# older than this is not a level any more, and the ring stops breathing rather
# than breathing on a stale number.
LEVEL_FRESH = 0.35


def _jitter(seed: int, k: int) -> float:
    """A deterministic 0..BLINK_SPREAD offset for blink number `k`.

    Integer arithmetic, so the same seed gives the same blink times on every
    machine and in every process: a test can name the moment the eye blinks.
    """
    mixed = (seed * 2654435761 + k * 40503 + 0x9E3779B9) & 0xFFFFFFFF
    return (mixed % 1000) / 1000.0 * BLINK_SPREAD


def blink_start(seed: int, k: int) -> float:
    """When blink number `k` begins, in seconds after the state began."""
    if k <= 0:
        return BLINK_FIRST
    return BLINK_FIRST + (k - 1) * BLINK_PERIOD + _jitter(seed, k)


def blink_times(seed: int, k: int) -> tuple[float, float]:
    """The start and end of blink number `k`."""
    start = blink_start(seed, k)
    return (start, start + BLINK_SECONDS)


def blink_index(t: float, seed: int) -> int:
    """Which blink is in progress at `t` seconds, or -1 for none."""
    if t < BLINK_FIRST:
        return -1
    # Blinks are at least BLINK_PERIOD apart, so the candidate is the one the
    # clock says, and at most one before it can still be running.
    k = 1 + int((t - BLINK_FIRST) // BLINK_PERIOD)
    for candidate in (k, k - 1):
        if candidate < 0:
            continue
        start, end = blink_times(seed, candidate)
        if start <= t < end:
            return candidate
    return -1


def next_blink_at(t: float, seed: int) -> float:
    """The first blink start after `t`, in the same seconds-since-state scale."""
    k = 0 if t < BLINK_FIRST else 1 + int((t - BLINK_FIRST) // BLINK_PERIOD)
    while True:
        start = blink_start(seed, k)
        if start > t:
            return start
        k += 1


def blink_openness(t: float, seed: int, *, explicit_at: float | None = None, now: float | None = None) -> float:
    """How far the lid is open at `t` seconds into the state: 1 open, 0 shut.

    `explicit_at` is a blink the run asked for (a finished step, a completed
    task), in the same monotonic scale as `now`; it outranks the schedule for its
    own 180 ms so the blink lands when the thing actually finished.
    """
    if explicit_at is not None and now is not None:
        age = now - explicit_at
        if 0.0 <= age < BLINK_SECONDS:
            return _closed_shape(age / BLINK_SECONDS)
    k = blink_index(t, seed)
    if k < 0:
        return 1.0
    start, _ = blink_times(seed, k)
    return _closed_shape(max(0.0, min(1.0, (t - start) / BLINK_SECONDS)))


def beat_at(t: float, seed: int) -> int:
    """Which blink is the latest one at or before `t`, by the schedule's own times.

    The beat cannot be computed from the nominal period alone: each blink is
    jittered, so the ideal index and the schedule disagree by up to one beat, and
    a glance keyed off the ideal one lands on the wrong side of a blink. This walks
    the candidate until the schedule agrees with it.
    """
    if t < BLINK_FIRST:
        return 0
    k = 1 + int((t - BLINK_FIRST) // BLINK_PERIOD)
    while k > 0 and blink_start(seed, k) > t:
        k -= 1
    while blink_start(seed, k + 1) <= t:
        k += 1
    return k


def glance(t: float, seed: int) -> tuple[float, float]:
    """Where the iris is looking at `t`, in -1..1 across the eye.

    Each beat has a target of its own, derived from the seed and the beat's number,
    and the eye eases to it in the same moment it blinks. Between beats the answer
    is a constant, so nothing is painted.
    """

    def target(index: int) -> tuple[float, float]:
        mixed = (seed * 2246822519 + index * 3266489917) & 0xFFFFFFFF
        return (((mixed % 2001) / 1000.0 - 1.0) * 0.9, (((mixed >> 11) % 2001) / 1000.0 - 1.0) * 0.5)

    k = beat_at(t, seed)
    if k <= 0:
        return target(0)
    start = blink_start(seed, k) + BLINK_SECONDS * 0.5
    if t < start:
        return target(k - 1)
    share = min(1.0, (t - start) / GLANCE_SECONDS)
    before, after = target(k - 1), target(k)
    ease = 1.0 - math.cos(share * math.pi / 2)
    return (before[0] + (after[0] - before[0]) * ease, before[1] + (after[1] - before[1]) * ease)


def _glancing(t: float, seed: int) -> bool:
    """Whether the iris is on its way somewhere at `t`."""
    k = beat_at(t, seed)
    if k <= 0:
        return False
    start = blink_start(seed, k) + BLINK_SECONDS * 0.5
    return start <= t < start + GLANCE_SECONDS


def _closed_shape(u: float) -> float:
    """A blink's own curve: shut fast, open slower, never a straight line."""
    if u <= 0.0:
        return 1.0
    if u >= 1.0:
        return 1.0
    down = math.sin(math.pi * u)
    # `math.pow`, not `down ** 0.85`: a float raised to a float is typed as possibly
    # complex in the typeshed that ships with the mypy ci pins, so the power is `Any`
    # and the return below stops being a float. `math.pow` is a float in every stub
    # and is the same number.
    return max(0.0, 1.0 - math.pow(down, 0.85))


@dataclass(frozen=True)
class Pose:
    """One frame of the eye, as numbers. Everything the drawing needs, and no clock."""

    state: str = "idle"
    # 0 shut, 1 open. The blink and the error's narrowed lid both land here.
    open: float = 1.0
    # -1..1: the upper lid's asymmetry. Negative lifts the outer edge (a squint
    # toward the middle), which is how the error state narrows without closing.
    tilt: float = 0.0
    # The iris's offset, as a fraction of the box's half-width and half-height.
    look: tuple[float, float] = (0.0, 0.0)
    # Pupil radius, as a fraction of the iris's own radius.
    pupil: float = 0.55
    # How bright the iris is: 1 is his leaf, above 1 is the lit iris of a turn.
    iris: float = 1.0
    # The ring around the iris: opacity, colour, how far its dashes have turned,
    # whether it is dashed at all, and how much the real microphone level widens it.
    ring: float = 0.0
    ring_colour: tuple[int, int, int, int] = rgba(MARIGOLD, 255)
    ring_spin: float = 0.0
    ring_dashed: bool = False
    ring_level: float = 0.0
    # The acting sweep: where the light is across the eye, 0..1, or None for no pass.
    sweep: float | None = None
    # The catchlight's brightness, 0..1: the pulse an action lifts.
    glow: float = 1.0
    # Whether the picture will differ a frame from now. Set by `pose`, and the one
    # thing the frame clock reads: a still pose is a clock that stops.
    moving: bool = False


def state_for(model: Any) -> str:
    """The eye's state, from the facts the model actually holds.

    Every phase of the model maps to exactly one of the seven, and `fetch` - a
    download, which is work in flight and not a task step - shares the acting
    eye for the same reason the row marks give it the working drawing. `say` is
    the eye at rest looking at you: the panel's own word ("Your turn") carries
    that state, and an animation invented for it would be motion with no fact
    behind it.
    """
    if getattr(model, "question", ""):
        return "approval"
    phase = getattr(model, "phase", "hold")
    if phase == "listen":
        return "listening"
    if phase in ("confirm", "say"):
        return "thinking"
    if phase == "plan":
        worst = model.worst()
        if worst == "failed":
            return "error"
        if worst == "done":
            return "done"
        return "acting"
    if phase == "fetch":
        return "acting"
    if phase == "error":
        return "error"
    return "idle"


def _ease(value: float, seconds: float, elapsed: float) -> float:
    """A value that arrives over `seconds` instead of snapping to it."""
    if seconds <= 0:
        return value
    share = max(0.0, min(1.0, elapsed / seconds))
    return value * (1.0 - math.cos(share * math.pi / 2))


def running_step(model: Any) -> Any:
    """The step the panel is showing as running, or None."""
    for step in getattr(model, "steps", ()) or ():
        if step.state == "running":
            return step
    return None


def pose(model: Any, now: float, theme: PillTheme | None = None) -> Pose:
    """The eye's frame at `now`, from the model's own state. Pure in (model, now)."""
    theme = theme or PillTheme()
    state = state_for(model)
    started = float(getattr(model, "_phase_started", now) or now)
    t = max(0.0, now - started)
    seed = int(started * 1000) & 0xFFFF
    explicit = getattr(model, "_blink_at", None)

    # The iris looks where the pointer is when the run knows where the pointer is,
    # and takes a glance of its own once per blink when it does not: a still eye is
    # a dead eye, and a glance is the clock rather than a claim about anything.
    cursor_x, cursor_y = getattr(model, "cursor", (0.0, 0.0))
    glance_x, glance_y = glance(t, seed)
    look = (
        glance_x * theme.eye_drift + cursor_x * theme.eye_cursor,
        glance_y * theme.eye_drift_y + cursor_y * theme.eye_cursor,
    )

    open_ = blink_openness(t, seed, explicit_at=explicit, now=now)
    blinking = open_ < 0.999
    pose_ = Pose(state=state, open=open_, look=look, moving=blinking or _glancing(t, seed))

    if state == "idle":
        return pose_

    if state == "listening":
        # The pupil opens on the state, and the ring breathes on the microphone.
        level = getattr(model, "level_now", lambda _now: 0.0)(now)
        return Pose(
            state=state,
            open=open_,
            look=look,
            pupil=0.55 + 0.14 * _ease(1.0, theme.eye_dilate_seconds, t) + 0.10 * level,
            iris=1.0 + 0.12 * level,
            ring=0.55 + 0.45 * level,
            ring_colour=rgba(MARIGOLD, 255),
            ring_level=level,
            moving=True,
        )

    if state == "thinking":
        return Pose(
            state=state,
            open=min(open_, 0.92),
            tilt=-0.25,
            look=(look[0] * 0.4, look[1] * 0.4 - 0.06),
            pupil=0.52,
            ring=0.85,
            ring_colour=rgba(MARIGOLD, 255),
            ring_spin=(t * theme.eye_spin) % (2 * math.pi),
            ring_dashed=True,
            moving=True,
        )

    if state == "acting":
        step = running_step(model)
        began = getattr(step, "started", None) if step is not None else None
        if began is None:
            began = getattr(model, "task_started", None)
        sweep = None
        if began is not None:
            share = (now - float(began)) / max(0.05, theme.eye_sweep_seconds)
            if 0.0 <= share < 1.0:
                sweep = share
        return Pose(
            state=state,
            open=open_,
            look=look,
            pupil=0.48,
            iris=1.08,
            ring=0.55,
            ring_colour=rgba(MARIGOLD, 255),
            sweep=sweep,
            glow=1.0 if sweep is None else 1.0 + 0.35 * math.sin(math.pi * sweep),
            moving=True,
        )

    if state == "approval":
        # Nothing moves: the eye stops and the ring goes amber, because the next
        # move is the person's, not the run's.
        return Pose(
            state=state,
            open=0.84,
            tilt=0.0,
            look=(0.0, 0.02),
            pupil=0.46,
            ring=1.0,
            ring_colour=rgba(theme.eye_approval_colour, 255),
            moving=False,
        )

    if state == "done":
        settle = max(0.0, 1.0 - t / max(0.05, theme.eye_settle_seconds))
        return Pose(
            state=state,
            open=blink_openness(t, seed, explicit_at=explicit, now=now),
            look=look,
            pupil=0.55,
            iris=1.0 + 0.10 * settle,
            ring=0.75 * settle,
            ring_colour=rgba(MARIGOLD, 255),
            glow=1.0,
            moving=blinking or settle > 0.0,
        )

    # error: the lid narrows and the ring goes amber-red. Still, because a failure
    # that keeps moving reads as work that is still going on.
    return Pose(
        state="error",
        open=min(open_, theme.eye_open_error),
        tilt=0.35,
        look=(0.0, 0.04),
        pupil=0.62,
        iris=0.88,
        ring=1.0,
        ring_colour=rgba(KUMKUM, 255),
        moving=False,
    )


def moves(p: Pose) -> bool:
    """Whether this pose will differ a frame from now.

    Not "is this pose unusual": a narrowed lid on a failure is a still picture, and
    treating it as motion is what would keep the clock painting a stopped eye sixty
    times a second. The pose says so itself, in `moving`.
    """
    return bool(p.moving)


def next_frame_at(model: Any, now: float, theme: PillTheme | None = None) -> float | None:
    """When the picture could next differ, or None when it never will again.

    This is the whole of the pill's animation policy, in one place: an active eye
    asks for the next frame immediately, a blink asks for one when it is due, a
    task's own clock asks for one on the next tick, and everything else asks for
    nothing and lets the frame clock stop.
    """
    theme = theme or PillTheme()
    p = pose(model, now, theme)
    if moves(p):
        return now
    if p.state == "idle":
        started = float(getattr(model, "_phase_started", now) or now)
        seed = int(started * 1000) & 0xFFFF
        return started + next_blink_at(now - started, seed)
    if getattr(model, "has_task", lambda: False)():
        # A task's elapsed time and its countdown change on the second, so the
        # panel repaints then and not thirty times a second in between.
        return now + 1.0
    return None


# --- the drawing -------------------------------------------------------------


def _mix(colour: tuple[int, int, int], other: tuple[int, int, int], share: float) -> tuple[int, int, int]:
    """One palette colour pulled toward another, for depth that stays in the palette."""
    return tuple(int(round(colour[i] * (1 - share) + other[i] * share)) for i in range(3))  # type: ignore[return-value]


def rgba_hex(colour: tuple[int, int, int], alpha: int = 255) -> tuple[int, int, int, int]:
    """A colour already mixed, at an alpha. `rgba` takes the palette's hex strings."""
    return (colour[0], colour[1], colour[2], max(0, min(255, alpha)))


def _cubic(points: list[tuple[float, float]], steps: int = 24) -> list[tuple[float, float]]:
    """A cubic Bézier as a polyline: the lids are curves, and they have to stay curves."""
    (x0, y0), (x1, y1), (x2, y2), (x3, y3) = points
    out = []
    for index in range(steps + 1):
        u = index / steps
        v = 1 - u
        out.append(
            (
                v * v * v * x0 + 3 * v * v * u * x1 + 3 * v * u * u * x2 + u * u * u * x3,
                v * v * v * y0 + 3 * v * v * u * y1 + 3 * v * u * u * y2 + u * u * u * y3,
            )
        )
    return out


def _lids(width: float, height: float, p: Pose) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
    """The two lids as polylines, at this frame's openness."""
    open_ = max(0.0, min(1.0, p.open))
    up = 0.52 * open_
    down = 0.44 * (0.92 + 0.08 * open_)
    left = (0.015 * width, 0.5 * height)
    right = (0.985 * width, 0.5 * height)
    lift = p.tilt * 0.10 * height
    upper = _cubic(
        [
            left,
            (0.28 * width, (0.5 - up) * height + lift),
            (0.72 * width, (0.5 - up) * height - lift),
            right,
        ]
    )
    lower = _cubic(
        [
            right,
            (0.72 * width, (0.5 + down) * height),
            (0.28 * width, (0.5 + down) * height),
            left,
        ]
    )
    return upper, lower


def _opening(width: float, height: float, p: Pose) -> list[tuple[float, float]]:
    """The almond the lids make: the upper lid, then the lower lid back."""
    upper, lower = _lids(width, height, p)
    return upper + lower[1:]


def _offset_outward(points: list[tuple[float, float]], distance: float) -> list[tuple[float, float]]:
    """A polyline pushed along its own normal, which is how his accent follows the lid."""
    out = []
    for index, point in enumerate(points):
        ahead = points[min(len(points) - 1, index + 1)]
        behind = points[max(0, index - 1)]
        dx, dy = ahead[0] - behind[0], ahead[1] - behind[1]
        length = math.hypot(dx, dy) or 1.0
        nx, ny = dy / length, -dx / length
        out.append((point[0] + nx * distance, point[1] + ny * distance))
    return out


def draw(canvas: Any, box: tuple[float, float, float, float], p: Pose, theme: PillTheme) -> None:
    """Draw the eye into `box` on `canvas`, at the theme's scale.

    His drawing, in his colours, at every size: the cream sclera, the pine lid and
    pupil, his teal iris, the white catchlight and the marigold along the
    lower-right lid. What moves is laid on top of that body - the ring, the pass
    of light, the lid coming down - so a still frame is his eye and nothing else.

    Drawn at several times the box and reduced once, which is the only way a curve
    this small keeps an edge in a layered window: a 62 x 40 eye at 1x is a
    staircase.
    """
    target = getattr(canvas, "_image", None) or getattr(canvas, "im", None) or canvas
    x0, y0, x1, y1 = box
    width = max(1, int(round(x1 - x0)))
    height = max(1, int(round(y1 - y0)))
    ss = max(1, int(theme.eye_ss))
    big = Image.new("RGBA", (width * ss, height * ss), (0, 0, 0, 0))
    pen = ImageDraw.Draw(big)
    w, h = float(big.width), float(big.height)

    opening = _opening(w, h, p)
    mask = Image.new("L", big.size, 0)
    ImageDraw.Draw(mask).polygon(opening, fill=255)

    pine = rgb(theme.eye_lid_colour)
    teal = rgb(theme.eye_iris_colour)
    cream = rgb(CREAM)
    lid_width = max(2, int(round(theme.eye_lid * h)))

    # The body: cream inside the almond, and his iris, pupil and catchlight.
    pen.polygon(opening, fill=rgba(CREAM, 255))
    iris_cx = w / 2 + p.look[0] * w / 2
    iris_cy = h / 2 + p.look[1] * h / 2
    # When the ring is on, the iris makes room for it, exactly as it does in his
    # listen drawing: a ring outside a full-size iris is a ring the lids eat.
    iris_r = theme.eye_iris * h * (1.0 - 0.24 * max(0.0, min(1.0, p.ring)))
    pupil_r = iris_r * max(0.2, min(0.85, p.pupil))
    glint_r = max(1.0, theme.eye_glint * iris_r)
    glint = (iris_cx - 0.22 * iris_r, iris_cy - 0.26 * iris_r)

    body = Image.new("RGBA", big.size, (0, 0, 0, 0))
    paint = ImageDraw.Draw(body)
    paint.ellipse(
        (iris_cx - iris_r, iris_cy - iris_r, iris_cx + iris_r, iris_cy + iris_r),
        fill=rgba_hex(_mix(teal, cream, max(0.0, min(0.45, (p.iris - 1.0) * 0.6))), 255),
    )
    paint.ellipse(
        (iris_cx - pupil_r, iris_cy - pupil_r, iris_cx + pupil_r, iris_cy + pupil_r),
        fill=rgba_hex(_mix(pine, teal, 0.06), 255),
    )
    paint.ellipse(
        (glint[0] - glint_r, glint[1] - glint_r, glint[0] + glint_r, glint[1] + glint_r),
        fill=rgba_hex(cream, int(255 * max(0.0, min(1.0, p.glow)))),
    )
    body.putalpha(ImageChops.multiply(body.getchannel("A"), mask))
    big.alpha_composite(body)

    if p.ring > 0.01:
        # The ring around the iris: marigold while it listens and thinks, amber
        # while it waits for an answer, kumkum when it failed. It is clipped by the
        # lids, which is how his own listen drawing has it.
        ring = Image.new("RGBA", big.size, (0, 0, 0, 0))
        paint = ImageDraw.Draw(ring)
        ring_r = iris_r * theme.eye_ring
        ring_w = max(2, int(round(theme.eye_ring_width * h)))
        alpha = int(255 * max(0.0, min(1.0, p.ring)))
        colour = rgba_hex(p.ring_colour[:3], alpha)
        span = (iris_cx - ring_r, iris_cy - ring_r, iris_cx + ring_r, iris_cy + ring_r)
        if p.ring_dashed:
            # A dashed ring, turned: the only motion the thinking eye makes, and it
            # turns because the work is going round, not because a spinner looks busy.
            dash = 360 / 12
            turn = math.degrees(p.ring_spin) % 360
            for index in range(6):
                start = turn + index * dash * 2
                paint.arc(span, start, start + dash, fill=colour, width=ring_w)
        else:
            paint.ellipse(span, outline=colour, width=ring_w)
        ring.putalpha(ImageChops.multiply(ring.getchannel("A"), mask))
        big.alpha_composite(ring)

    if p.sweep is not None:
        # One pass of light, left to right, clipped to the opening: a step is being
        # done, and the light crosses the eye exactly once per step.
        band = Image.new("RGBA", big.size, (0, 0, 0, 0))
        paint = ImageDraw.Draw(band)
        centre = (-0.15 + 1.3 * p.sweep) * w
        half = 0.19 * w
        steps = 14
        for index in range(steps):
            share = index / steps
            x = centre - half + 2 * half * share
            fade = math.sin(math.pi * share)
            paint.line(
                (x, 0, x, h),
                fill=rgba(CREAM, int(78 * fade)),
                width=max(1, int(round(2 * half / steps)) + 1),
            )
        band.putalpha(ImageChops.multiply(band.getchannel("A"), mask))
        big.alpha_composite(band)

    # The lid, over everything: the eye reads as closed by a lid rather than as a
    # circle cut off by a curve. His is one band all the way round.
    pen.line(opening + [opening[0]], fill=rgba_hex(pine, 255), width=lid_width, joint="curve")

    # His marigold, along the lower-right lid: the one warm mark on a resting eye,
    # and it is his, so it is drawn where he drew it rather than mirrored.
    _, lower_lid = _lids(w, h, p)
    run = [point for point in lower_lid if point[0] >= 0.42 * w]
    if len(run) > 1:
        accent = _offset_outward(run, -0.08 * lid_width)
        pen.line(
            accent,
            fill=rgba(theme.eye_accent_colour, 255),
            width=max(2, int(round(0.60 * lid_width))),
            joint="curve",
        )

    small = big.resize((width, height), Image.Resampling.LANCZOS) if ss > 1 else big
    target.alpha_composite(small, (int(round(x0)), int(round(y0))))


def render(p: Pose, theme: PillTheme | None = None, *, size: int = 96) -> Image.Image:
    """The eye alone, large: what the design preview shows for each of the seven."""
    theme = theme or PillTheme()
    image = Image.new("RGBA", (size * 2, size), (0, 0, 0, 0))
    draw(image, (0, 0, size * 2, size), p, theme)
    return image
