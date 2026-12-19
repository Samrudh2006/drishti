"""GTK/Pango screen generator for held-out English, Telugu and Hindi UI families."""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import os
import shutil
import time
from pathlib import Path

import gi

from capture import _is_xvfb

for library, version in (("Gtk", "3.0"), ("Gdk", "3.0"), ("Pango", "1.0"), ("PangoCairo", "1.0")):
    gi.require_version(library, version)
from gi.repository import Gdk, Gtk, Pango, PangoCairo  # noqa: E402

HERE = Path(__file__).resolve().parent
STRINGS = {
    "Workspace": ("కార్యస్థలం", "कार्यक्षेत्र"),
    "Choose a control": ("నియంత్రణను ఎంచుకోండి", "कोई नियंत्रण चुनें"),
    "Save": ("సేవ్ చేయండి", "सहेजें"),
    "Open": ("తెరవండి", "खोलें"),
    "Cancel": ("రద్దు చేయండి", "रद्द करें"),
    "Apply": ("వర్తింపజేయండి", "लागू करें"),
    "Delete": ("తొలగించండి", "हटाएँ"),
    "Search": ("వెతకండి", "खोजें"),
    "Name": ("పేరు", "नाम"),
    "Address": ("చిరునామా", "पता"),
    "Automatic": ("స్వయంచాలకం", "स्वचालित"),
    "Notifications": ("నోటిఫికేషన్లు", "सूचनाएँ"),
    "Details": ("వివరాలు", "विवरण"),
    "Recent": ("ఇటీవలివి", "हाल के"),
    "Photos": ("చిత్రాలు", "तस्वीरें"),
    "Export": ("ఎగుమతి చేయండి", "निर्यात करें"),
    "Download": ("డౌన్‌లోడ్", "डाउनलोड"),
    "Play": ("ప్లే చేయండి", "चलाएँ"),
    "Pause": ("పాజ్ చేయండి", "रोकें"),
    "Mute": ("మ్యూట్ చేయండి", "म्यूट करें"),
    "Settings": ("సెట్టింగ్‌లు", "सेटिंग्स"),
    "Expand": ("విస్తరించండి", "बड़ा करें"),
    "Triangle": ("త్రిభుజం", "त्रिभुज"),
    "Circle": ("వృత్తం", "वृत्त"),
    "Square": ("చతురస్రం", "वर्ग"),
    "Help": ("సహాయం", "मदद"),
    "Print": ("ముద్రించండి", "प्रिंट करें"),
    "Actions": ("చర్యలు", "कार्रवाइयाँ"),
    "Left": ("ఎడమ", "बायाँ"),
    "Right": ("కుడి", "दायाँ"),
    "Unavailable": ("అందుబాటులో లేదు", "उपलब्ध नहीं"),
    "Brush": ("కుంచె", "ब्रश"),
    "Layers": ("పొరలు", "परतें"),
    "Contrast": ("కాంట్రాస్ట్", "कॉन्ट्रास्ट"),
}
# Every family owns a layout; paint/style/language variations never cross its split.
# Control tuple: semantic query, role, x, y, width, height, optional state.
FAMILIES = {
    "prefs-row": (
        "train",
        "native",
        (
            ("Name", "entry", 40, 124, 360, 44),
            ("Automatic", "checkbox", 42, 202, 225, 46),
            ("Save", "button", 533, 403, 171, 48),
            ("Cancel", "button", 340, 403, 171, 48),
        ),
    ),
    "category-cards": (
        "train",
        "native",
        (
            ("Photos", "button", 33, 133, 210, 105),
            ("Recent", "button", 273, 133, 210, 105),
            ("Details", "button", 513, 133, 210, 105),
            ("Open", "button", 62, 369, 172, 53),
            ("Delete", "button", 500, 369, 180, 53, "disabled"),
        ),
    ),
    "drawing-board": (
        "train",
        "canvas",
        (
            ("Brush", "button", 45, 165, 150, 48),
            ("Search", "icon", 636, 108, 66, 55),
            ("Triangle", "shape", 350, 163, 105, 85),
            ("Circle", "shape", 509, 262, 101, 86),
            ("Layers", "button", 40, 365, 151, 48),
        ),
    ),
    "address-form": (
        "dev",
        "native",
        (
            ("Address", "entry", 205, 132, 498, 48),
            ("Name", "entry", 205, 224, 364, 48),
            ("Notifications", "checkbox", 84, 323, 250, 46),
            ("Cancel", "button", 64, 414, 174, 51),
            ("Apply", "button", 515, 414, 185, 51),
        ),
    ),
    "tool-rail": (
        "dev",
        "native",
        (
            ("Open", "button", 30, 110, 151, 52),
            ("Export", "button", 30, 190, 151, 50),
            ("Download", "button", 30, 270, 151, 51),
            ("Help", "button", 592, 137, 139, 46),
            ("Contrast", "checkbox", 258, 369, 200, 48),
        ),
    ),
    "timeline": (
        "dev",
        "canvas",
        (
            ("Play", "icon", 181, 344, 72, 61),
            ("Pause", "icon", 275, 344, 72, 61),
            ("Mute", "icon", 371, 344, 72, 61),
            ("Expand", "icon", 632, 330, 67, 65),
            ("Recent", "button", 60, 150, 181, 49),
        ),
    ),
    "search-pane": (
        "test",
        "native",
        (
            ("Search", "entry", 36, 134, 420, 49),
            ("Open", "button", 485, 130, 160, 53),
            ("Recent", "checkbox", 457, 248, 215, 49),
            ("Details", "button", 67, 374, 208, 62),
            ("Delete", "button", 548, 383, 170, 48, "disabled"),
        ),
    ),
    "paired-actions": (
        "test",
        "native",
        (
            ("Apply", "button", 80, 204, 197, 54),
            ("Apply", "button", 490, 204, 197, 54),
            ("Help", "button", 80, 326, 197, 54),
            ("Cancel", "button", 492, 326, 197, 54),
        ),
    ),
    "actions-popover": (
        "test",
        "native",
        (
            ("Actions", "button", 257, 111, 232, 49),
            ("Save", "menu", 257, 159, 232, 47),
            ("Export", "menu", 257, 209, 232, 47),
            ("Help", "menu", 257, 259, 232, 47),
            ("Open", "button", 267, 187, 180, 49, "occluded"),
            ("Cancel", "button", 511, 396, 189, 52),
        ),
    ),
    "media-strip": (
        "test",
        "canvas",
        (
            ("Play", "icon", 420, 278, 68, 72),
            ("Pause", "icon", 501, 278, 68, 72),
            ("Mute", "icon", 590, 278, 68, 72),
            ("Download", "button", 46, 403, 204, 50),
            ("Expand", "icon", -15, 158, 67, 58),
        ),
    ),
    "tooltip-editor": (
        "test",
        "canvas",
        (
            ("Layers", "button", 534, 130, 195, 48),
            ("Delete", "button", 62, 342, 165, 51, "occluded"),
            ("Brush", "button", 55, 128, 151, 47),
            ("Settings", "icon", 648, 402, 65, 54),
            ("Square", "shape", 322, 199, 100, 81),
        ),
    ),
    "canvas-map-v2": (
        "test",
        "canvas",
        (
            ("Search", "icon", 47, 287, 69, 55),
            ("Settings", "icon", 660, 115, 69, 53),
            ("Circle", "shape", 376, 167, 110, 92),
            ("Triangle", "shape", 233, 305, 110, 90),
            ("Expand", "icon", 735, 391, 85, 57, "occluded"),
            ("Photos", "button", 492, 397, 187, 52),
        ),
    ),
}
STYLES = {
    "light": ("#e8eef5", "#ffffff", "#122439", "#426783", "#647080"),
    "dark": ("#171d2a", "#2b3844", "#eef4ff", "#83b8ed", "#85929c"),
    "contrast": ("#050505", "#1b1b1b", "#fffdf0", "#fff552", "#a3a3a3"),
}
LANGS = {
    "en": (None, "DejaVu Sans"),
    "te": (0, "Noto Sans Telugu"),
    "hi": (1, "Noto Sans Devanagari"),
    "te-en": (0, "Noto Sans Telugu"),
    "hi-en": (1, "Noto Sans Devanagari"),
}
MIXED_ENGLISH = {"Save", "Search", "Download", "Play", "Photos", "Workspace", "Actions", "Help"}
VARIANTS = ((100, 96, 760, 500), (125, 120, 788, 486), (150, 144, 740, 510))


def text(locale, key):
    index, _font = LANGS[locale]
    return key if index is None or (locale.endswith("-en") and key in MIXED_ENGLISH) else STRINGS[key][index]


def color(cr, value):
    rgba = Gdk.RGBA()
    rgba.parse(value)
    cr.set_source_rgba(rgba.red, rgba.green, rgba.blue, rgba.alpha)


def glyph(cr, name, cx, cy, size, ink):
    color(cr, ink)
    cr.set_line_width(max(2, size / 5))
    if name == "Play":
        cr.move_to(cx - size / 2, cy - size)
        cr.line_to(cx + size, cy)
        cr.line_to(cx - size / 2, cy + size)
        cr.close_path()
        cr.fill()
    elif name == "Triangle":
        cr.move_to(cx, cy - size)
        cr.line_to(cx + size, cy + size)
        cr.line_to(cx - size, cy + size)
        cr.close_path()
        cr.stroke()
    elif name == "Square":
        cr.rectangle(cx - size, cy - size, 2 * size, 2 * size)
        cr.stroke()
    elif name in ("Circle", "Settings", "Search"):
        r = size * 0.7
        cr.arc(cx, cy, r, 0, 6.284)
        cr.stroke()
        if name == "Search":
            cr.move_to(cx + 0.6 * r, cy + 0.6 * r)
            cr.line_to(cx + 1.3 * r, cy + 1.3 * r)
            cr.stroke()
        elif name == "Settings":
            cr.arc(cx, cy, r / 2.5, 0, 6.284)
            cr.fill()
            for dx, dy in ((0, -1), (-1, 0), (1, 0), (0, 1)):
                cr.move_to(cx + dx * r, cy + dy * r)
                cr.line_to(cx + dx * size, cy + dy * size)
                cr.stroke()
    elif name == "Pause":
        for dx in (-size / 2, size / 2):
            cr.move_to(cx + dx, cy - size)
            cr.line_to(cx + dx, cy + size)
            cr.stroke()
    elif name == "Mute":
        cr.move_to(cx - size, cy - size / 3)
        cr.line_to(cx - size / 2, cy - size / 3)
        cr.line_to(cx, cy - size)
        cr.line_to(cx, cy + size)
        cr.line_to(cx - size / 2, cy + size / 3)
        cr.line_to(cx - size, cy + size / 3)
        cr.close_path()
        cr.fill()
        for dy in (-1, 1):
            cr.move_to(cx + size / 2, cy + dy * size / 2)
            cr.line_to(cx + size, cy - dy * size / 2)
            cr.stroke()
    elif name == "Expand":
        for dx, dy in itertools.product((-1, 1), repeat=2):
            cr.move_to(cx + dx * size / 2, cy + dy * size)
            cr.line_to(cx + dx * size, cy + dy * size)
            cr.line_to(cx + dx * size, cy + dy * size / 2)
            cr.stroke()


def paint_text(cr, wording, x, y, font, ink, centered=False):
    layout = PangoCairo.create_layout(cr)
    layout.set_font_description(Pango.FontDescription.from_string(font))
    layout.set_text(wording, -1)
    w, h = layout.get_pixel_size()
    cr.move_to(x - w / 2 if centered else x, y - h / 2 if centered else y)
    color(cr, ink)
    PangoCairo.show_layout(cr, layout)


def render(family, surface, controls, lang, theme, variant, path):
    scale, dpi, base_w, base_h = variant
    w, h = round(base_w * scale / 100), round(base_h * scale / 100)
    bg, button, ink, accent, muted = STYLES[theme]
    _, face = LANGS[lang]
    point = 11 + ((base_w // 8 + len(family)) % 3)
    font = f"{face} {point}"
    Gtk.Settings.get_default().set_property("gtk-xft-dpi", dpi * 1024)
    css = Gtk.CssProvider()
    css.load_from_data(
        f"""* {{font-family: '{face}';font-size:{point}pt;color:{ink};}}
window, .bench {{background:{bg};}}
button, entry {{background:{button};background-image:none;color:{ink};border:1px solid {accent};
    border-radius:5px;box-shadow:none;text-shadow:none;padding:3px 5px;min-height:0;min-width:0;}}
button:disabled, button:disabled label {{color:{muted};}}
checkbutton check {{background:{button};border:1px solid {accent};}}
""".encode()
    )
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    win = Gtk.Window()
    win.set_decorated(False)
    win.set_resizable(False)
    win.move(0, 0)
    win.set_default_size(w, h)
    fixed = Gtk.Fixed()
    fixed.set_size_request(w, h)
    win.add(fixed)
    rows = []
    native_widgets = {}
    drawn = []

    def rect(x, y, ww, hh):
        return round(x * w / 760), round(y * h / 500), round((x + ww) * w / 760), round((y + hh) * h / 500)

    def background(_, cr):
        color(cr, bg)
        cr.paint()
        paint_text(cr, text(lang, "Workspace"), w * 0.045, h * 0.045, f"{face} Bold {point + 7}", ink)
        paint_text(cr, text(lang, "Choose a control"), w * 0.045, h * 0.14, font, ink)
        if family == "paired-actions":
            for key, xx in (("Left", 80), ("Right", 490)):
                paint_text(cr, text(lang, key), xx * w / 760, h * 0.32, font, ink)
        for key, role, state, (x1, y1, x2, y2) in drawn:
            if state == "occluded" and key == "Open":
                continue  # This control is under the foreground popover, not painted over it.
            boxw, boxh = x2 - x1, y2 - y1
            color(cr, button)
            cr.rectangle(x1 + 0.5, y1 + 0.5, boxw - 1, boxh - 1)
            cr.fill_preserve()
            color(cr, accent)
            cr.set_line_width(1)
            cr.stroke()
            if role in ("icon", "shape"):
                glyph(cr, key, (x1 + x2) / 2.0, (y1 + y2) / 2.0, boxh * (0.28 if role == "shape" else 0.21), ink)
            else:
                paint_text(cr, text(lang, key), (x1 + x2) / 2, (y1 + y2) / 2, font, ink, centered=True)
        if family == "tooltip-editor":
            x1, y1, x2, y2 = rect(50, 330, 203, 73)
            color(cr, accent)
            cr.rectangle(x1, y1, x2 - x1, y2 - y1)
            cr.fill()
            paint_text(cr, text(lang, "Unavailable"), (x1 + x2) / 2, (y1 + y2) / 2, font, bg, centered=True)
        return False

    area = Gtk.DrawingArea()
    area.set_size_request(w, h)
    area.connect("draw", background)
    fixed.put(area, 0, 0)
    for i, (key, role, x, y, ww, hh, *states) in enumerate(controls):
        state = states[0] if states else "active"
        x1, y1, x2, y2 = rect(x, y, ww, hh)
        visible = (min(x2, w) - max(x1, 0)) * (min(y2, h) - max(y1, 0)) / ((x2 - x1) * (y2 - y1))
        if state == "occluded" and key != "Expand":
            visible = 0
        row = {
            "id": str(i),
            "label": text(lang, key),
            "role": role,
            "state": "disabled" if state != "active" else state,
            "visibility": state,
            "visible_fraction": visible,
            "box": [max(x1, 0), max(y1, 0), min(x2, w), min(y2, h)],
        }
        rows.append(row)
        if surface == "canvas" or role == "menu" or state == "occluded":
            drawn.append((key, role, state, (x1, y1, x2, y2)))
            continue
        if role == "entry":
            widget = Gtk.Entry()
            widget.set_text(text(lang, key))
            widget.set_can_focus(False)
        elif role == "checkbox":
            widget = Gtk.CheckButton(label=text(lang, key))
        else:
            widget = Gtk.Button(label=text(lang, key))
        widget.set_can_focus(False)
        widget.set_sensitive(state != "disabled")
        widget.set_size_request(x2 - x1, y2 - y1)
        fixed.put(widget, x1, y1)
        native_widgets[i] = widget
    win.show_all()
    while Gtk.events_pending():
        Gtk.main_iteration_do(False)
    # Wait for the draw callback and the actual X11 backing store to commit.
    time.sleep(0.025)
    while Gtk.events_pending():
        Gtk.main_iteration_do(False)
    window = win.get_window()
    if window is None or window.get_width() != w or window.get_height() != h:
        raise RuntimeError(f"layout exceeded capture size: {family}/{lang}")
    for i, widget in native_widgets.items():
        a = widget.get_allocation()
        rows[i]["box"] = [a.x, a.y, a.x + a.width, a.y + a.height]
    pixbuf = Gdk.pixbuf_get_from_window(window, 0, 0, w, h)
    if pixbuf is None or len(set(pixbuf.get_pixels()[::31])) < 7:
        raise RuntimeError(f"blank GTK capture: {family}/{lang}")
    pixbuf.savev(str(path), "png", [], [])
    win.destroy()
    Gtk.StyleContext.remove_provider_for_screen(Gdk.Screen.get_default(), css)
    return rows, (w, h), point


def queries(rows, lang):
    groups = {}
    for c in rows:
        groups.setdefault(c["label"], []).append(c)
    result = []
    for label, group in groups.items():
        if len(group) == 2:
            result.append({"query": label, "kind": "ambiguous", "target": None, "case": "duplicate"})
            for modifier, control in zip(("Left", "Right"), group):
                result.append(
                    {
                        "query": f"{text(lang, modifier)} {label}",
                        "kind": "present",
                        "target": control["id"],
                        "case": "duplicate_disambiguated",
                    }
                )
            continue
        c = group[0]
        case = "normal"
        if c["visibility"] == "occluded":
            kind, case = "unidentifiable", "clipped_hidden" if c["visible_fraction"] else "overlay_hidden"
        elif c["visibility"] == "disabled":
            kind, case = "disabled", "disabled"
        else:
            kind = "present"
            if c["visible_fraction"] < 1:
                case = "clipped_visible"
            elif c["role"] == "icon":
                case = "icon_only"
            elif c["role"] == "menu":
                case = "open_menu"
        result.append({"query": label, "kind": kind, "target": c["id"] if kind == "present" else None, "case": case})
    result.append({"query": text(lang, "Print"), "kind": "absent", "target": None, "case": "absent"})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    display = os.environ.get("DISPLAY", "")
    if not display.startswith(":") or not any(
        p.name.isdigit() and _is_xvfb(p, display) for p in Path("/proc").iterdir()
    ):
        raise SystemExit("Use a new dedicated xvfb-run display.")
    (args.output / "png").mkdir(parents=True, exist_ok=False)
    screens = []
    families = (
        FAMILIES.items()
        if not args.smoke
        else (("paired-actions", FAMILIES["paired-actions"]), ("tooltip-editor", FAMILIES["tooltip-editor"]))
    )
    for family, (split, surface, controls) in families:
        for lang, theme, variant in itertools.product(LANGS, STYLES, VARIANTS if not args.smoke else VARIANTS[:1]):
            ident = f"{family}-{lang}-{theme}-{variant[0]}"
            relative = f"png/{ident}.png"
            path = args.output / relative
            rows, size, point = render(family, surface, controls, lang, theme, variant, path)
            # An occluded control is not an observable rectangle. Keep visibility metadata
            # only on negatives; target annotations are visible action boxes.
            annotated = [r for r in rows if r["visible_fraction"] > 0]
            screens.append(
                {
                    "id": ident,
                    "split": split,
                    "family": family,
                    "surface": surface,
                    "language": lang,
                    "theme": theme,
                    "scale_pct": variant[0],
                    "dpi": variant[1],
                    "font_pt": point,
                    "size": size,
                    "image": relative,
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                    "controls": annotated,
                    "queries": queries(rows, lang),
                }
            )
        print(f"{family}: {len(screens)} captures", flush=True)
    manifest = {"schema": 1, "dataset": "drishti-gtk-multilingual-v1", "screens": screens}
    (args.output / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    shutil.copyfile(HERE / "GTK-LICENSES.md", args.output / "DATA-LICENSES.md")
    for name in ("GTK3.txt", "NOTO.txt", "LGPL-2.1.txt"):
        shutil.copyfile(HERE / "licenses" / name, args.output / name)
    shutil.copyfile(HERE / "DEJAVU-NOTICE.txt", args.output / "DEJAVU-NOTICE.txt")


if __name__ == "__main__":
    main()
