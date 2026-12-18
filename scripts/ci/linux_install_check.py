"""The installed wheel can act on a Linux desktop, checked from outside the repo.

This is the artifact check for Linux, not the source-tree one: CI installs the
wheel into a clean venv outside the checkout and runs this file, so what it
exercises is what a person gets from `pip install`.

Two things are proved here, and they are the two that make a Linux build worth
downloading: the console script runs, and a plan line becomes a click that fires
a real control's own callback. It needs an X server (CI: xvfb-run) and says so
rather than passing quietly without one.

    xvfb-run -a python scripts/ci/linux_install_check.py
"""

from __future__ import annotations

import subprocess
import sys
import time


def main() -> int:
    import drishti
    from drishti.actor_linux import LinuxActor, have_actor

    print(f"drishti {drishti.__version__} from {drishti.__file__}")
    if not have_actor():
        print("no X server with XTest: this host cannot be driven, so this check cannot run")
        return 2

    # The console script, as a person runs it.
    version = subprocess.run([sys.executable, "-m", "drishti", "--version"], capture_output=True, text=True)
    print("drishti --version:", (version.stdout or version.stderr).strip()[:80])
    if version.returncode != 0:
        print("the console script did not run")
        return 1

    import tkinter as tk

    actor = LinuxActor()
    root = tk.Tk()
    root.title("Save As")
    root.geometry("420x260+120+90")
    hits: list[float] = []
    button = tk.Button(root, text="Save", command=lambda: hits.append(time.monotonic()))
    button.place(x=40, y=40, width=160, height=48)
    try:
        root.update()
        time.sleep(0.2)
        cx = button.winfo_rootx() + button.winfo_width() // 2
        cy = button.winfo_rooty() + button.winfo_height() // 2
        actor.run({"line": f"click {cx} {cy}"})
        for _ in range(100):
            root.update()
            if hits:
                break
            time.sleep(0.02)
        if not hits:
            print("the installed build posted a click and the control did not fire")
            return 1
        print(f"the installed build clicked a real control at {cx},{cy} and its callback fired")
    finally:
        root.destroy()
        actor.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
