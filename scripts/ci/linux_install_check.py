"""The installed wheel can act on a Linux desktop, checked from outside the repo.

This is the artifact check for Linux, not the source-tree one: CI installs the
wheel into a clean venv outside the checkout and runs this file, so what it
exercises is what a person gets from `pip install`.

Two things are proved, and they are the two that make a Linux build worth
downloading: the console script runs, and a click that the product posts arrives
at a real window. The window is ours, made with the package's own X11 bindings,
because the check must not need a toolkit the runner may not have - and a click
the server delivers to a window we own is a stronger proof than a button's
callback, not a weaker one.

It needs an X server (CI: xvfb-run) and says so, with exit 2, rather than passing
quietly without one.
"""

from __future__ import annotations

import select
import struct
import subprocess
import sys
import time

BUTTON_PRESS = 4
BUTTON_PRESS_MASK = 1 << 2


def main() -> int:
    import drishti
    from drishti._x11 import X11Error, open_display
    from drishti.act.events import OSEvent
    from drishti.act.linux import LinuxBackend, available

    print(f"drishti {drishti.__version__} from {drishti.__file__}")
    if not available():
        print("no X server with XTest: this host cannot be driven, so this check cannot run")
        return 2

    version = subprocess.run([sys.executable, "-m", "drishti", "--version"], capture_output=True, text=True)
    print("drishti --version:", (version.stdout or version.stderr).strip()[:80])
    if version.returncode != 0:
        print("the console script did not run")
        return 1

    try:
        display = open_display()
    except X11Error as exc:
        print(f"no X server: {exc}")
        return 2
    window = display.create_window(200, 120)
    try:
        display.select_input(window, BUTTON_PRESS_MASK)
        display.map_window(window)
        time.sleep(0.3)
        left, top, width, height = display.rect(window)
        cx, cy = left + width // 2, top + height // 2
        backend = LinuxBackend(display)
        backend.post(OSEvent(kind="mouse_move", x=float(cx), y=float(cy)))
        backend.post(OSEvent(kind="mouse_down", x=float(cx), y=float(cy), button="left"))
        backend.post(OSEvent(kind="mouse_up", x=float(cx), y=float(cy), button="left"))
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            if not display.pending():
                select.select([display.connection_fd()], [], [], 0.02)
                continue
            event = display.next_event()
            if struct.unpack_from("<i", event, 0)[0] == BUTTON_PRESS:
                print(f"the installed build clicked a real window at {cx},{cy} and the server delivered it")
                return 0
        print("the click was posted and no ButtonPress arrived: the installed build cannot act here")
        return 1
    finally:
        display.destroy_window(window)
        display.close()


if __name__ == "__main__":
    raise SystemExit(main())
