"""One GTK window with the labels a case names, saved as a picture plus its own truth.

The eval needs a screen that is drawn the way a real application draws one - a toolkit's
fonts, antialiasing, borders, a title bar - and it needs to know, for every control, the
rectangle that control occupies. So the window draws itself, waits until it is mapped and
laid out, screenshots its own surface with GDK, and writes the picture and the rectangles
side by side.

    python evals/indic_ocr/fixture.py CASE.json OUT.png OUT.json

CASE.json: {"title": "...", "heading": "...", "note": "...", "rows": [[label, label, label], ...]}
Every label in `rows` is a button, and the buttons of one row share a line, which is what a
toolbar looks like and what makes the run splitter do its work.

Needs GTK 3 and a display (Xvfb is enough), and the Noto fonts for the three scripts.
"""

from __future__ import annotations

import json
import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")

from gi.repository import Gdk, GLib, Gtk  # noqa: E402

# One family per script, so a label is drawn in the font the script needs rather than in
# whatever the desktop's default is. The names are the Noto families Debian ships.
FAMILIES = {"telugu": "Noto Sans Telugu", "devanagari": "Noto Sans Devanagari", "latin": "DejaVu Sans"}

CSS = """
window {{ background-color: #f5f5f7; }}
button {{ font-family: "Noto Sans Telugu", "Noto Sans Devanagari", "DejaVu Sans"; font-size: {body}pt;
         min-height: {height}px; min-width: 120px; padding: 6px 14px; }}
label.heading {{ font-family: "Noto Sans Telugu", "Noto Sans Devanagari", "DejaVu Sans";
                font-size: {heading}pt; font-weight: bold; color: #1c1c22; }}
label.note {{ font-family: "DejaVu Sans"; font-size: 10pt; color: #55555f; }}
"""


def build(case: dict, out_png: str, out_json: str) -> int:
    # The label size is the variable this eval sweeps: a control's name at 15pt is a
    # generous screen, and 11pt is an ordinary one. The reader's accuracy is a function of
    # glyph height, so a number without the size it was measured at says very little.
    body = int(case.get("font_pt", 15))
    provider = Gtk.CssProvider()
    provider.load_from_data(
        CSS.format(body=body, height=max(26, body * 2 + 4), heading=body + 4).encode()
    )
    Gtk.StyleContext.add_provider_for_screen(
        Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )

    window = Gtk.Window(title=case.get("title", "Drishti eval"))
    window.set_default_size(1024, 640)
    window.move(40, 40)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
    box.set_border_width(28)
    window.add(box)

    heading = Gtk.Label(label=case.get("heading", ""))
    heading.get_style_context().add_class("heading")
    heading.set_halign(Gtk.Align.START)
    box.add(heading)

    truth: list[dict] = []
    for row_labels in case["rows"]:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        for label in row_labels:
            button = Gtk.Button(label=label)
            row.add(button)
            truth.append({"label": label, "widget": button})
        box.add(row)

    note = Gtk.Label(label=case.get("note", ""))
    note.get_style_context().add_class("note")
    note.set_halign(Gtk.Align.START)
    box.add(note)

    window.show_all()

    def shoot() -> bool:
        width, height = window.get_size()
        gdk_window = window.get_window()
        if gdk_window is None:
            return False
        pixbuf = Gdk.pixbuf_get_from_window(gdk_window, 0, 0, width, height)
        if pixbuf is None:
            return False
        pixbuf.savev(out_png, "png", [], [])
        controls = []
        for item in truth:
            widget = item["widget"]
            allocation = widget.get_allocation()
            origin = widget.translate_coordinates(window, 0, 0)
            controls.append(
                {
                    "label": item["label"],
                    "x": int(origin[0]),
                    "y": int(origin[1]),
                    "w": int(allocation.width),
                    "h": int(allocation.height),
                }
            )
        with open(out_json, "w", encoding="utf-8") as handle:
            json.dump({"case": case, "size": [width, height], "controls": controls}, handle, ensure_ascii=False, indent=1)
        Gtk.main_quit()
        return False

    GLib.timeout_add(400, shoot)
    Gtk.main()
    return 0


def main(argv: list[str]) -> int:
    if len(argv) != 4:
        print(__doc__)
        return 2
    with open(argv[1], encoding="utf-8") as handle:
        case = json.load(handle)
    return build(case, argv[2], argv[3])


if __name__ == "__main__":
    sys.exit(main(sys.argv))
