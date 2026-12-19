"""The floating icon: what it says at rest, what a press does, and where it sits.

He asked for the app's face on the machine to be a small floating icon, with the whole
product reachable from it, instead of a browser tab. The window itself already exists
(`pill.win.PillWindow`, a layered always-on-top strip that the listening indicator
draws). What did not exist is the part that decides what the icon says when nothing is
happening, what pressing it does, and where it stays between runs.

That part is here, and it is pure: no window, no display, no Windows. Three questions,
three functions, so the answers can be tested on a machine that cannot draw a pixel:

* `face_for` - which face the icon wears at rest. The no-model state is not an error
  case: on a fresh install it is the first thing anyone sees, so it is the main screen.
* `pressed` - what a press means. With no model there is nothing to do but set one up,
  so a press opens setup rather than looking broken.
* `snap_to_edge` and `restore` - where the icon sits: against the nearest screen edge,
  and where the person left it, clamped to the screen that exists now so a saved spot on
  a monitor that has been unplugged cannot put the icon off-screen.

What is not here: the wiring into the client's main thread, and any screenshot. Both are
in the report as the remaining work, because neither can be done honestly from a box with
no Windows and no display.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from drishti.failures import row as failure_row

# The face the icon wears when there is nothing to do and nothing missing.
READY = "idle"
# The face it wears when there is no model to think with. The first screen of every
# fresh install, not an edge case.
NO_MODEL = "no-model"
# While a request is running, and while it is stopped by the person.
WORKING = "acting"
STOPPED = "stopped"

LABELS: dict[str, str] = {
    READY: "ready",
    NO_MODEL: "no model yet",
    WORKING: "working",
    STOPPED: "stopped",
}

# Amber, not red: a missing model is something to do, not something broken.
COLORS: dict[str, str] = {
    READY: "#3a3f47",
    NO_MODEL: "#b7791f",
    WORKING: "#b7791f",
    STOPPED: "#8b3a3a",
}

# The eye is a drag handle on Windows, not a setup button. The words are the
# `no_model` row's title and fix, so the icon and the failure table cannot tell a
# person two different things about the same state.
_NO_MODEL = failure_row("no_model")
NO_MODEL_LINE = f"{_NO_MODEL.title}. {_NO_MODEL.fix}"

MARGIN = 24


def face_for(*, model_ready: bool, busy: bool = False, stopped: bool = False) -> str:
    """Which face the icon wears: the missing model wins over everything else.

    A person who has no model cannot run anything, so "working" would be a lie and
    "ready" would be a worse one. Stopped outranks busy for the same reason: a stop the
    person asked for is the fact they need to see.
    """
    if not model_ready:
        return NO_MODEL
    if stopped:
        return STOPPED
    return WORKING if busy else READY


def label(face: str) -> str:
    return LABELS.get(face, face)


def color(face: str) -> str:
    return COLORS.get(face, COLORS[READY])


def pressed(face: str) -> str:
    """What a press on the icon means, as the thing to open.

    `setup` when there is no model - the icon is the way in, so a press on a fresh
    install opens the setup surface rather than a page that says nothing can run.
    `listen` otherwise: the icon is the pill's entry point, so a press is how a person
    starts talking without reaching for the keys.
    """
    return "setup" if face == NO_MODEL else "listen"


def snap_to_edge(
    x: int, y: int, width: int, height: int, screen_width: int, screen_height: int, *, margin: int = MARGIN
) -> tuple[int, int]:
    """The nearest screen edge, keeping the icon wholly on the screen.

    Nearest by distance to the four edges, so a drop near the top-left stays top-left
    rather than jumping to whichever edge is checked first. The result is clamped even
    when the screen is smaller than the icon plus its margin, which is what a scaled
    display at 200 percent can do to a 96-pixel strip.
    """
    left, right = x, max(0, screen_width - width - x)
    top, bottom = y, max(0, screen_height - height - y)
    nearest = min((left, "left"), (right, "right"), (top, "top"), (bottom, "bottom"))
    edge = nearest[1]
    if edge in ("left", "right"):
        x = margin if edge == "left" else screen_width - width - margin
        y = min(max(y, margin), max(margin, screen_height - height - margin))
    else:
        y = margin if edge == "top" else screen_height - height - margin
        x = min(max(x, margin), max(margin, screen_width - width - margin))
    return x, y


def store(state_dir: Path) -> Path:
    """Where the icon's spot is kept: the person's own state folder, beside the markers."""
    return state_dir / "pill-position.json"


def remember(path: Path, x: int, y: int) -> bool:
    """Save where the icon was put. A folder that cannot be written is not a failure."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"x": int(x), "y": int(y)}), encoding="utf-8")
        return True
    except OSError:
        return False


def restore(path: Path, width: int, height: int, screen_width: int, screen_height: int) -> tuple[int, int] | None:
    """Where the icon was left, clamped to the screen that exists now.

    None when nothing was saved or what was saved cannot be read: the caller then uses
    its own default corner rather than a spot invented from a broken file. A saved spot
    on a monitor that has since been unplugged is clamped, not restored as-is, because an
    icon at x=3000 on a 1920-wide screen is an icon nobody can see or press.
    """
    try:
        saved: Any = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(saved, dict):
        return None
    x, y = saved.get("x"), saved.get("y")
    if not isinstance(x, int) or not isinstance(y, int):
        return None
    x = min(max(x, 0), max(0, screen_width - width))
    y = min(max(y, 0), max(0, screen_height - height))
    return x, y
