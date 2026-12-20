"""A real GTK window with one control per verb, and a log of what it saw.

Run with an interpreter that has python3-gi (the system one), not the project's:
this is the *other* application - the thing being driven - and it has to be a
separate process for the proof to mean anything.

    python3 tests/gtk_verbs_app.py LOG PNG TITLE [--enable-after MS] [--second-after MS]

Every event the window receives is appended to LOG as one JSON object per line,
flushed as it happens, so a driver can read what the application saw without
asking it anything. PNG is where the drawing area writes the stroke it received.

The controls are placed with a Gtk.Fixed so a driver can aim at a known pixel:
the window's own origin comes from the X server, and each control's rectangle
inside the window is logged at "layout".
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
import time

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_foreign("cairo")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

LOG_PATH = sys.argv[1]
PNG_PATH = sys.argv[2]
TITLE = sys.argv[3]
ENABLE_AFTER_MS = 0
SECOND_AFTER_MS = 0
TEXT_AFTER_MS = 0
TEXT = ""
TRIGGER: Path | None = None
for flag, value in zip(sys.argv[4::2], sys.argv[5::2]):
    if flag == "--enable-after":
        ENABLE_AFTER_MS = int(value)
    elif flag == "--second-after":
        SECOND_AFTER_MS = int(value)
    elif flag == "--text-after":
        TEXT_AFTER_MS = int(value)
    elif flag == "--text":
        TEXT = value
    elif flag == "--trigger":
        TRIGGER = Path(value)

_log = open(LOG_PATH, "a", buffering=1, encoding="utf-8")  # noqa: SIM115 - one log for the process's life
_started = time.monotonic()


def log(event: str, **fields: object) -> None:
    now = time.monotonic()
    record = {"event": event, "t": round(now - _started, 4), "monotonic": now}
    record.update(fields)
    _log.write(json.dumps(record) + "\n")


window = Gtk.Window(title=TITLE)
window.set_default_size(560, 400)
window.move(160, 120)
fixed = Gtk.Fixed()
window.add(fixed)

save = Gtk.Button(label="Save")
save.set_size_request(120, 40)
fixed.put(save, 20, 20)
save.connect("clicked", lambda *_: log("clicked", label="Save"))

late = Gtk.Button(label="Late")
late.set_size_request(120, 40)
late.set_sensitive(False)
fixed.put(late, 160, 20)
late.connect("clicked", lambda *_: log("clicked", label="Late"))

entry = Gtk.Entry()
entry.set_size_request(300, 40)
fixed.put(entry, 20, 300)
entry.connect("changed", lambda widget: log("entry", text=widget.get_text()))


def on_key(widget: Gtk.Widget, event: Gdk.Event) -> bool:
    log(
        "key",
        keyval=Gdk.keyval_name(event.keyval),
        state=int(event.state),
        text=entry.get_text(),
    )
    return False


area = Gtk.DrawingArea()
area.set_size_request(300, 200)
fixed.put(area, 20, 80)
area.add_events(
    Gdk.EventMask.BUTTON_PRESS_MASK
    | Gdk.EventMask.BUTTON_RELEASE_MASK
    | Gdk.EventMask.POINTER_MOTION_MASK
)
path: list[list[float]] = []
held = False

KINDS = {
    Gdk.EventType.BUTTON_PRESS: "press",
    Gdk.EventType.BUTTON_RELEASE: "release",
    Gdk.EventType.DOUBLE_BUTTON_PRESS: "double",
    Gdk.EventType.TRIPLE_BUTTON_PRESS: "triple",
    Gdk.EventType.MOTION_NOTIFY: "motion",
}


def on_area(widget: Gtk.Widget, event: Gdk.Event) -> bool:
    """Record what this window's own event handlers received.

    A Gdk.Event is a union, so the fields live on the member struct: `event.button`
    is the Gdk.EventButton, not the button number. The coordinates arrive relative to
    this widget, so the widget's own place in the window is added back: a driver aims
    with window pixels and has to be able to compare them.
    """
    global held
    left = widget.get_allocation().x
    top = widget.get_allocation().y
    kind = KINDS.get(event.type)
    if kind is None:
        return False
    if kind == "motion":
        point = event.motion
        wx, wy = round(point.x + left, 1), round(point.y + top, 1)
        if held:
            path.append([wx, wy])
        log("motion", x=wx, y=wy, held=held)
        area.queue_draw()
        return True
    press = event.button
    px, py = round(press.x + left, 1), round(press.y + top, 1)
    if kind in {"press", "double", "triple"}:
        log(kind, button=int(press.button), x=px, y=py)
        if press.button == 1:
            held = True
            path.append([px, py])
        elif press.button == 3:
            menu = Gtk.Menu()
            item = Gtk.MenuItem(label="Open")
            item.connect("activate", lambda *_: log("menu_item", label="Open"))
            menu.append(item)
            menu.show_all()
            menu.popup_at_pointer(event)
            log("menu", shown=True, x=px, y=py)
            GLib.timeout_add(700, lambda: (menu.popdown(), False)[1])
        return True
    log(kind, button=int(press.button), x=px, y=py)
    if press.button == 1:
        held = False
        area.queue_draw()
        # The stroke as this window received it, in a file the driver can read.
        GLib.timeout_add(120, lambda: (save_png(), False)[1])
    return True


area.connect("event", on_area)


def on_area_draw(widget: Gtk.Widget, cr: object) -> bool:
    cr.set_source_rgb(1, 1, 1)  # type: ignore[attr-defined]
    cr.paint()  # type: ignore[attr-defined]
    cr.set_source_rgb(0, 0, 0)  # type: ignore[attr-defined]
    cr.set_line_width(3)  # type: ignore[attr-defined]
    if path:
        left, top = area.get_allocation().x, area.get_allocation().y
        cr.move_to(path[0][0] - left, path[0][1] - top)  # type: ignore[attr-defined]
        for x, y in path[1:]:
            cr.line_to(x - left, y - top)  # type: ignore[attr-defined]
        cr.stroke()  # type: ignore[attr-defined]
    return False


area.connect("draw", on_area_draw)


def save_png() -> None:
    """The stroke this window received, painted into a file the driver can read."""
    import cairo

    allocation = area.get_allocation()
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, allocation.width, allocation.height)
    cr = cairo.Context(surface)
    cr.set_source_rgb(1, 1, 1)
    cr.paint()
    cr.set_source_rgb(0, 0, 0)
    cr.set_line_width(3)
    if path:
        left, top = area.get_allocation().x, area.get_allocation().y
        cr.move_to(path[0][0] - left, path[0][1] - top)
        for x, y in path[1:]:
            cr.line_to(x - left, y - top)
        cr.stroke()
    surface.write_to_png(PNG_PATH)
    log("png", path=PNG_PATH, points=len(path))
    path.clear()


scroller = Gtk.ScrolledWindow()
scroller.set_size_request(200, 200)
scroller.set_policy(Gtk.PolicyType.ALWAYS, Gtk.PolicyType.ALWAYS)
fixed.put(scroller, 340, 80)
tall = Gtk.Label(label="\n".join(f"row {n} " + "wide column " * 12 for n in range(200)))
tall.set_xalign(0)
scroller.add(tall)


def on_scroll(adjustment: Gtk.Adjustment, axis: str) -> None:
    log("scroll", axis=axis, value=round(adjustment.get_value(), 2))


scroller.get_vadjustment().connect("value-changed", on_scroll, "y")
scroller.get_hadjustment().connect("value-changed", on_scroll, "x")
scroller.add_events(Gdk.EventMask.SCROLL_MASK)
scroller.connect("scroll-event", lambda widget, event: (log("scroll_event", direction=int(event.scroll.direction), x=round(event.scroll.x, 1), y=round(event.scroll.y, 1)), False)[1])

entry.connect("key-press-event", on_key)
entry.connect("activate", lambda *_: log("activate", text=entry.get_text()))

second: Gtk.Window | None = None


def open_second() -> bool:
    global second
    second = Gtk.Window(title="Drishti delayed window")
    second.set_default_size(200, 120)
    second.move(760, 120)
    second.add(Gtk.Label(label="arrived"))
    second.show_all()
    log("second_window", title="Drishti delayed window")
    return False


def arrive_text() -> bool:
    entry.set_text(TEXT)
    log("text_arrived", text=TEXT)
    return False


def enable_late() -> bool:
    late.set_sensitive(True)
    log("enabled", label="Late")
    return False


def on_layout() -> bool:
    for name, widget in (("save", save), ("late", late), ("area", area), ("scroller", scroller), ("entry", entry)):
        allocation = widget.get_allocation()
        log(
            "layout",
            widget=name,
            x=allocation.x,
            y=allocation.y,
            w=allocation.width,
            h=allocation.height,
        )
    log("layout", widget="window", x=0, y=0, w=window.get_allocated_width(), h=window.get_allocated_height())
    return False


window.connect("map-event", lambda *_: (GLib.timeout_add(300, on_layout), False)[1])
window.connect("destroy", lambda *_: Gtk.main_quit())
window.show_all()
entry.grab_focus()
def schedule_changes() -> bool:
    if TRIGGER and not TRIGGER.exists():
        return True
    if ENABLE_AFTER_MS:
        GLib.timeout_add(ENABLE_AFTER_MS, enable_late)
    if SECOND_AFTER_MS:
        GLib.timeout_add(SECOND_AFTER_MS, open_second)
    if TEXT_AFTER_MS:
        GLib.timeout_add(TEXT_AFTER_MS, arrive_text)
    return False


if TRIGGER:
    GLib.timeout_add(20, schedule_changes)
else:
    schedule_changes()
log("late_state", enabled=late.get_sensitive())
GLib.timeout_add(120_000, lambda: (Gtk.main_quit(), False)[1])
log("started", title=TITLE, pid=__import__("os").getpid())
Gtk.main()
save_png()
log("ended")
