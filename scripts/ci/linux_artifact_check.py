"""Install the Linux artifact into a throwaway home and drive a real application.

This is the check that makes "Linux ships" a fact rather than a table row. It does
not import the checkout and it does not run a module from it: it unpacks the tarball
a person downloads, runs its `install.sh` with `HOME` pointed at a temporary
directory, and then uses the launchers that installer wrote.

What it proves, in order:

1. the installer works from the tarball, with no root, and writes only inside the
   throwaway home, and the installed interpreter loads the microphone runtime;
2. the installed command runs, and `first-run` on this machine describes Linux
   truthfully - no piece says "needs Windows", and the accessibility tree is found;
3. the installed client clicks a control by its name in a real GTK application, and
   the application's own callback writes a marker file - a click that merely
   returned 0 would leave the file absent;
4. with gedit on the machine, the installed client saves a real document: the
   buffer is changed, "Save" is clicked by name, and the file on disk says so.

Run it under a session bus and a display, as the CI job does:

    dbus-run-session -- xvfb-run -a -s "-screen 0 1440x900x24" \\
        python scripts/ci/linux_artifact_check.py dist/drishti-0.1.9-linux-x86_64.tar.gz

Exit 0 is every claim proved. Exit 2 is a claim this machine could not test, named
in a COULD NOT PROVE line. Exit 1 is a claim that was tested and failed.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
from pathlib import Path

PROBE = '''\
import sys
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib

marker = sys.argv[1]
window = Gtk.Window(title="drishti artifact probe")
box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
entry = Gtk.Entry()
entry.get_accessible().set_name("Name")
button = Gtk.Button(label="Save")


def on_save(_button):
    with open(marker, "w", encoding="utf-8") as handle:
        handle.write("save pressed")
    return True


button.connect("clicked", on_save)
box.pack_start(entry, True, True, 0)
box.pack_start(button, True, True, 0)
window.add(box)
window.show_all()
entry.grab_focus()
GLib.timeout_add(120000, lambda: (Gtk.main_quit(), False)[1])
Gtk.main()
'''


def say(line: str) -> None:
    print(line, flush=True)


def run(argv: list[str], *, env: dict[str, str], timeout: float = 120.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, env=env, capture_output=True, text=True, timeout=timeout)


def start(argv: list[str], *, env: dict[str, str]) -> subprocess.Popen[bytes]:
    return subprocess.Popen(argv, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def focus(title: str, *, env: dict[str, str]) -> bool:
    """Give a window the keyboard focus, so the reader has an active window to match."""
    if shutil.which("xdotool") is None:
        return False
    found = run(["xdotool", "search", "--name", title], env=env)
    windows = [line for line in found.stdout.split() if line.strip()]
    if not windows:
        return False
    run(["xdotool", "windowactivate", windows[0]], env=env)
    time.sleep(0.5)
    return True


def ensure_window_manager() -> str:
    """Start a window manager when the display has none.

    `xdotool windowactivate` asks a window manager to raise a window, and Xvfb has
    none: without this the applications open and nothing can give them the focus the
    reader matches against. A real desktop already has one, so this does nothing there.
    """
    for candidate in ("xfwm4", "openbox", "metacity", "i3"):
        if shutil.which(candidate) is None:
            continue
        try:
            probe = subprocess.run(["xprop", "-root", "_NET_SUPPORTING_WM_CHECK"], capture_output=True, text=True)
        except OSError:
            probe = None
        if probe is not None and probe.returncode == 0 and "window id #" in probe.stdout:
            return f"{candidate} already running"
        subprocess.Popen([candidate], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(1.5)
        return f"started {candidate}"
    return "no window manager available"


def wait_for_window(title: str, *, env: dict[str, str], timeout: float = 30.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if focus(title, env=env):
            return True
        time.sleep(0.5)
    return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tarball", help="the linux tarball built by linux_package.py")
    args = parser.parse_args(argv)

    tarball = Path(args.tarball).resolve()
    if not tarball.is_file():
        say(f"FAIL: {tarball} does not exist")
        return 1
    if not os.environ.get("DISPLAY"):
        say("COULD NOT PROVE: no DISPLAY, so no desktop to drive")
        return 2
    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        say("COULD NOT PROVE: no session bus, so no accessibility bus (run under dbus-run-session)")
        return 2

    say(f"window manager: {ensure_window_manager()}")
    failures = 0
    could_not = 0
    # The installer a person runs resolves the newest release and downloads the asset
    # and `<asset>.sha256`; a release with one and not the other is a refusal. So the
    # digest beside the tarball is checked here, in the same place the tarball is.
    beside = tarball.with_name(tarball.name + ".sha256")
    if not beside.is_file():
        say(f"FAIL: {beside.name} is missing; the installer downloads it and refuses without it")
        failures += 1
    else:
        claimed = beside.read_text().split()[0] if beside.read_text().strip() else ""
        actual = __import__("hashlib").sha256(tarball.read_bytes()).hexdigest()
        if claimed != actual:
            say(f"FAIL: {beside.name} says {claimed}, the tarball hashes to {actual}")
            failures += 1
        else:
            say(f"PASS: {beside.name} names the tarball's digest")
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        with tarfile.open(tarball, "r:gz") as archive:
            archive.extractall(root, filter="data")
        unpacked = [item for item in root.iterdir() if item.is_dir()]
        if len(unpacked) != 1:
            say(f"FAIL: the tarball holds {len(unpacked)} top-level entries, expected one folder")
            return 1
        folder = unpacked[0]

        home = root / "home"
        home.mkdir()
        env = {
            **os.environ,
            "HOME": str(home),
            "XDG_DATA_HOME": str(home / ".local" / "share"),
            "XDG_CONFIG_HOME": str(home / ".config"),
            "XDG_CACHE_HOME": str(home / ".cache"),
            "PATH": f"{home / '.local' / 'bin'}:{os.environ.get('PATH', '')}",
        }

        installer = folder / "install.sh"
        if not installer.is_file():
            say("FAIL: the tarball has no install.sh")
            return 1
        installed = run([str(installer), "--no-first-run"], env=env, timeout=900)
        if installed.returncode != 0:
            say("FAIL: install.sh exited " + str(installed.returncode))
            print(installed.stdout[-2000:])
            print(installed.stderr[-2000:])
            return 1
        say(f"PASS: install.sh installed from {tarball.name} into a throwaway home")

        # Import from the interpreter installed by this exact tarball, not the
        # environment that built it. Loading PortAudio does not open a mic.
        installed_python = Path(env["XDG_DATA_HOME"]) / "drishti" / "venv" / "bin" / "python"
        audio = run([str(installed_python), "-I", "-c",
                     "import sounddevice; print(sounddevice.get_portaudio_version())"], env=env)
        if audio.returncode:
            say(f"FAIL: the installed interpreter could not load microphone audio: {audio.stderr.strip()}")
            failures += 1
        else:
            say(f"PASS: the installed interpreter imported sounddevice and loaded PortAudio {audio.stdout.strip()}")

        drishti = home / ".local" / "bin" / "drishti"
        client = home / ".local" / "bin" / "drishti-client"
        for launcher in (drishti, client):
            if not (launcher.is_file() and os.access(launcher, os.X_OK)):
                say(f"FAIL: {launcher} was not installed")
                return 1
        say("PASS: both launchers exist and are executable")

        entry = home / ".local" / "share" / "applications" / "drishti.desktop"
        icon = home / ".local" / "share" / "icons" / "hicolor" / "256x256" / "apps" / "drishti.png"
        if not entry.is_file() or not icon.is_file():
            say("FAIL: the desktop entry or the icon was not installed")
            failures += 1
        else:
            exec_line = next((line for line in entry.read_text().splitlines() if line.startswith("Exec=")), "")
            if str(client) not in exec_line:
                say(f"FAIL: the desktop entry runs {exec_line!r}, not the installed client")
                failures += 1
            else:
                say("PASS: the desktop entry points at the installed client and the icon is in place")

        version = run([str(drishti), "--version"], env=env)
        if version.returncode != 0 or "drishti" not in (version.stdout + version.stderr).lower():
            say(f"FAIL: the installed command did not run: {version.stdout!r} {version.stderr!r}")
            failures += 1
        else:
            say(f"PASS: the installed command runs ({version.stdout.strip()})")

        first_run = run([str(drishti), "first-run"], env=env, timeout=120)
        text = first_run.stdout + first_run.stderr
        if first_run.returncode != 0:
            say(f"FAIL: first-run exited {first_run.returncode}")
            failures += 1
        elif "needs Windows" in text:
            say("FAIL: first-run still tells a Linux machine it needs Windows")
            print(text)
            failures += 1
        elif not re.search(r"ok\s+element tree: AT-SPI", text):
            say("FAIL: first-run did not find the accessibility tree on a machine that has one")
            print(text)
            failures += 1
        else:
            say("PASS: first-run describes this Linux desktop truthfully")

        # 3. A real GTK application, clicked by name through the installed client.
        marker = root / "clicked.txt"
        probe = root / "probe.py"
        probe.write_text(PROBE)
        gtk_python = next(
            (
                candidate
                for candidate in ("/usr/bin/python3", shutil.which("python3") or "")
                if candidate and Path(candidate).is_file()
            ),
            "",
        )
        probe_process = None
        if not gtk_python:
            say("COULD NOT PROVE: no system python3 to run a GTK application with")
            could_not += 1
        else:
            probe_process = start([gtk_python, str(probe), str(marker)], env=env)
            if not wait_for_window("drishti artifact probe", env=env):
                say("FAIL: the GTK application never opened a window")
                failures += 1
            else:
                clicked = run([str(client), "--click-name", "Save"], env=env, timeout=120)
                out = clicked.stdout + clicked.stderr
                print(out.rstrip())
                if clicked.returncode != 0:
                    say(f"FAIL: the installed client could not click a control (exit {clicked.returncode})")
                    failures += 1
                elif not marker.is_file():
                    say("FAIL: the client reported a click and the application's callback never fired")
                    failures += 1
                else:
                    say("PASS: the installed client clicked a real control and the application acted")
        if probe_process is not None:
            probe_process.terminate()
            probe_process.wait(timeout=10)

        # 4. A real document in a real application: gedit saves when we click Save.
        if shutil.which("gedit") is None:
            say("COULD NOT PROVE: gedit is not installed, so no real document was driven")
            could_not += 1
        else:
            document = root / "document.txt"
            document.write_text("one\n")
            gedit = start(["gedit", str(document)], env=env)
            try:
                if not wait_for_window("document.txt", env=env):
                    say("FAIL: gedit never opened the document")
                    failures += 1
                else:
                    typed = run(["xdotool", "type", "--delay", "30", "typed by the check"], env=env)
                    if typed.returncode != 0:
                        say("FAIL: could not change the document's buffer, so there was nothing to save")
                        failures += 1
                    else:
                        time.sleep(0.5)
                        saved = run([str(client), "--click-name", "Save"], env=env, timeout=120)
                        print((saved.stdout + saved.stderr).rstrip())
                        time.sleep(1.0)
                        if saved.returncode != 0:
                            say(f"FAIL: clicking Save in gedit exited {saved.returncode}")
                            failures += 1
                        elif "typed by the check" not in document.read_text():
                            say("FAIL: gedit did not save; the file on disk is unchanged")
                            failures += 1
                        else:
                            say("PASS: the installed client saved a real document in gedit by clicking Save")
            finally:
                gedit.terminate()
                try:
                    gedit.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    gedit.kill()

        # The installer promises nothing outside the throwaway home.
        strays = [
            path
            for path in (Path(os.path.expanduser("~/.local/bin/drishti")), Path(os.path.expanduser("~/.local/share/drishti")))
            if path.exists()
        ]
        if strays:
            say(f"FAIL: the installer wrote outside the throwaway home: {strays}")
            failures += 1
        else:
            say("PASS: nothing was written outside the throwaway home")

    if failures:
        say(f"RESULT: {failures} claim(s) failed")
        return 1
    if could_not:
        say(f"RESULT: everything testable was proved; {could_not} claim(s) this machine could not test")
        return 2
    say("RESULT: every claim was proved")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
