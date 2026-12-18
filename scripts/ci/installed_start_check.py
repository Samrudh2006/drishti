"""What a person sees when they click Start Drishti, or double-click the exe.

The installer's own step started the exe, slept six seconds, printed whether it had
exited, and passed either way. That proves a process existed. It does not prove a
person saw anything, and until tonight nobody had checked: a bare launch was
background mode with no app named, `Client.open` refused that pair in words, and a
windowed build showed that sentence in a modal box and exited 1. Every person who
installed v0.1.2 met an error box first.

Two ways in, one set of facts:

* `--exe PATH` launches that client with no arguments at all - the zip's exe, which is
  what a person double-clicks before anything is installed - and judges the launch.
* with no `--exe`, the installed check launches the Start menu shortcut the way
  Explorer launches it, with no arguments, because that is the part that was wrong.

Both then require: the client is still running a few seconds later; no error box of
ours is on screen, checked by window class and by the pid that owns it, because an
error box is the failure this whole check exists to catch; and the first-run page
answers 200 with the page's own text in it.

The first version of this check then asserted a visible window titled "Drishti: first
run", and that was wrong about the product: the client is not a browser. It serves the
page on loopback and the person opens it. So this asserts what the product actually
promises, in the order a person meets it:

* the Start menu shortcut is launched the way Explorer launches it, with no
  arguments, because that is the part that was wrong;
* the client is still running a few seconds later;
* no error box is on screen, checked by window class rather than by title, because an
  error box is the failure this whole check exists to catch;
* a direct launch with a log names the first-run URL, and that URL answers 200 with
  the page's own text in the body. The token in that URL is made per run and only
  printed, so the shortcut launch cannot be asked for it; the direct launch is the
  same binary, same folder, same page.

The client serves that page for as many seconds as `--seconds` asks and then exits,
so the fetch has to happen inside that lifetime. The fifth version of this check ran
the direct launch to completion and fetched afterwards, and lost that race: the
client had exited, the port was closed, and the run failed on a connection refusal
that says nothing about Drishti. So the client is given a lifetime longer than the
whole poll, the URL is read from its log while it is running, and the fetch retries
a refusal until the window closes.

The other half of the same lesson is about what this check leaves behind. It kills the
client when it is done, and a plain `/F` kills the client only: the brain it started is
a child process and keeps running, holding files open in the install folder. The silent
uninstall in the next step then cannot delete them and reports a folder left behind,
which is this check's leftovers wearing the product's name. So the stop is a tree kill
of both images, on the way out of a pass and out of a failure alike, and the uninstall
step says which processes it had to stop before it runs.

Whether a browser opened is printed and never fails the run: a runner may have no
default browser, and that is the runner's business. If the client never tries to open
one, that is a product finding for the report, not a red step here.

When it fails it says which of those was missing, and a client that exits gets the
direct launch so the failure carries the exit code and the last lines of what it said
instead of "no window".

A warning for whoever touches this next. Four versions of this check failed on the
runner rather than on the product, and every one of them measured the environment and
called it the product: a loopback filter that skipped a socket bound to 0.0.0.0, a
netstat row that was not there, a window title the client never claimed to make, and a
dialog the runner had left open. Before adding an assertion here, ask whether it is a
fact about Drishti or a fact about the machine it is running on.

Windows only: the shortcut, the window enumeration and the screen grab are Windows.
"""

from __future__ import annotations

import argparse
import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

CLIENT = "drishti-client.exe"
# The brain the client starts. It is a child process, and it outlives a hard kill of
# its parent, so stopping the client alone leaves it holding files in the install
# folder and the uninstall that follows cannot remove them.
BRAIN = "drishti.exe"
# A line the first-run page prints, and the thing a person needs first.
PAGE_MARKER = "Ctrl"  # the page shows the hotkey; the first key is enough to prove it rendered
# The window class of a modal message box: the shape of the failure we are catching.
ERROR_BOX_CLASS = "#32770"
BROWSERS = ("chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe")


def windows() -> list[tuple[int, str]]:
    """Every visible top-level window, as (handle, title)."""
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    found: list[tuple[int, str]] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)  # type: ignore[misc]
    def each(hwnd: int, _param: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length:
            buffer = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buffer, length + 1)
            found.append((int(hwnd), buffer.value))
        return True

    user32.EnumWindows(each, 0)
    return found


def titled(part: str) -> list[str]:
    return [title for _handle, title in windows() if part.lower() in title.lower()]


def client_running() -> bool:
    """Whether the client process is alive, by name, without a handle to it."""
    finished = subprocess.run(
        ["tasklist", "/FI", f"IMAGENAME eq {CLIENT}", "/NH"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    return CLIENT.lower() in (finished.stdout or "").lower()


def shortcut() -> Path:
    """The Start menu entry the installer created, found rather than assumed."""
    programs = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    named = list(programs.rglob("Drishti.lnk"))
    if named:
        return named[0]
    any_named = [path for path in programs.rglob("*.lnk") if "drishti" in path.name.lower()]
    if any_named:
        return any_named[0]
    raise SystemExit(f"no Drishti shortcut under {programs}; the installer did not create one")


def grab(path: Path) -> None:
    from PIL import ImageGrab

    path.parent.mkdir(parents=True, exist_ok=True)
    ImageGrab.grab().save(path)


def direct_launch(out: Path) -> int:
    """The failure path: run the exe with a log and hand back what it said."""
    install = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Drishti"
    exe = install / CLIENT
    if not exe.is_file():
        print(f"the installed client is not at {exe}")
        return 1
    log = out / "client-direct.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    finished = subprocess.run([str(exe), "--log", str(log), "--seconds", "8"], timeout=120)
    print(f"a direct launch exited {finished.returncode}")
    if log.is_file():
        lines = log.read_text(encoding="utf-8", errors="replace").strip().splitlines()
        for line in lines[-6:]:
            print(f"  client: {line}")
    return 0


def listening(pid_text: str) -> list[int]:
    """Ports this process is listening on, from netstat. Printed, never asserted."""
    finished = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, timeout=60)
    ports: list[int] = []
    for line in (finished.stdout or "").splitlines():
        parts = line.split()
        if len(parts) < 5 or parts[-1] != pid_text:
            continue
        if parts[3].upper() != "LISTENING":
            continue
        # Any local address: the server binds broadly and checks the Host header, so a
        # row here reads 0.0.0.0:port rather than 127.0.0.1:port. Filtering for loopback
        # in the table was my mistake, not the product's - the page is reachable on
        # loopback, and the fetch below is what proves that.
        try:
            ports.append(int(parts[1].rsplit(":", 1)[1]))
        except ValueError:
            continue
    return ports


def client_pid() -> str:
    """The client's pid as a string, or empty when it is not running."""
    finished = subprocess.run(
        ["tasklist", "/FI", f"IMAGENAME eq {CLIENT}", "/FO", "CSV", "/NH"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    for line in (finished.stdout or "").splitlines():
        fields = [field.strip('"') for field in line.split('","')]
        if fields and fields[0].lower() == CLIENT.lower() and len(fields) > 1:
            return fields[1]
    return ""


def client_pids() -> set[int]:
    """Every process running the client, by name."""
    finished = subprocess.run(
        ["tasklist", "/FI", f"IMAGENAME eq {CLIENT}", "/FO", "CSV", "/NH"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    pids: set[int] = set()
    for line in (finished.stdout or "").splitlines():
        fields = [field.strip('"') for field in line.split('","')]
        if len(fields) > 1 and fields[0].lower() == CLIENT.lower():
            try:
                pids.add(int(fields[1]))
            except ValueError:
                continue
    return pids


def error_boxes(ours: set[int]) -> list[str]:
    """Message boxes belonging to the client - an error box of ours is the failure.

    A hosted runner's desktop carries windows that are not ours: the third v0.1.3 build
    failed with "a message box is on screen: ['System Properties']", which is the
    runner's own dialog. The assertion is about what Drishti puts in front of a person,
    so a box only counts when its window belongs to a process running the client.
    """
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    found: list[str] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)  # type: ignore[misc]
    def each(hwnd: int, _param: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        buffer = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, buffer, 256)
        if buffer.value != ERROR_BOX_CLASS:
            return True
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if int(owner.value) not in ours:
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        title = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, title, length + 1)
        # If this ever fires for real, the next person should not have to reproduce the
        # runner to find out what the client said: the title and the first child's text
        # go into the failure.
        body: list[str] = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)  # type: ignore[misc]
        def child(inner: int, _inner_param: int) -> bool:
            size = user32.GetWindowTextLengthW(inner)
            if size:
                text = ctypes.create_unicode_buffer(size + 1)
                user32.GetWindowTextW(inner, text, size + 1)
                if text.value.strip():
                    body.append(text.value.strip())
                    return False
            return True

        user32.EnumChildWindows(hwnd, child, 0)
        said = f": {body[0]}" if body else ""
        found.append(f"{title.value or '(untitled message box)'}{said}")
        return True

    user32.EnumWindows(each, 0)
    return found


def browser_started(before: set[int]) -> list[str]:
    """Browsers that were not running before the click. Printed, never asserted."""
    finished = subprocess.run(
        ["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=60
    )
    started: list[str] = []
    for line in (finished.stdout or "").splitlines():
        fields = [field.strip('"') for field in line.split('","')]
        if len(fields) < 2 or fields[0].lower() not in BROWSERS:
            continue
        try:
            if int(fields[1]) not in before:
                started.append(f"{fields[0]} ({fields[1]})")
        except ValueError:
            continue
    return started


def browser_pids() -> set[int]:
    finished = subprocess.run(
        ["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=60
    )
    pids: set[int] = set()
    for line in (finished.stdout or "").splitlines():
        fields = [field.strip('"') for field in line.split('","')]
        if len(fields) >= 2 and fields[0].lower() in BROWSERS:
            try:
                pids.add(int(fields[1]))
            except ValueError:
                continue
    return pids


def first_run_url(out: Path) -> str:
    """The URL a direct launch prints, and the page it answers with."""
    install = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Drishti"
    exe = install / CLIENT
    if not exe.is_file():
        return ""
    log = out / "client-direct.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    finished = subprocess.run([str(exe), "--log", str(log), "--seconds", "12"], timeout=180)
    print(f"a direct launch exited {finished.returncode}")
    if not log.is_file():
        print("  the direct launch wrote no log")
        return ""
    lines = log.read_text(encoding="utf-8", errors="replace").strip().splitlines()
    for line in lines[-8:]:
        print(f"  client: {line}")
    for line in lines:
        if "first-run page:" in line and "127.0.0.1" in line:
            return line.split("first-run page:", 1)[1].strip()
    return ""


def fetch(url: str) -> tuple[int, str]:
    import urllib.request

    try:
        with urllib.request.urlopen(url, timeout=20) as answer:  # noqa: S310 - a loopback URL we just read
            return int(answer.status), answer.read().decode("utf-8", errors="replace")
    except Exception as exc:  # noqa: BLE001 - the sentence is the point
        return 0, str(exc)


def stop_installed() -> list[str]:
    """Stop what this check started: the client and the brain it started.

    `/T` is the point. A plain `/F` on the client leaves the brain running, and the
    next step in the job - the silent uninstall - then cannot delete files the brain
    still has open, which reads as "the uninstaller left the folder behind" and is
    this check's own leftovers. Printed, so the log says what was still running.
    """
    stopped: list[str] = []
    for image in (CLIENT, BRAIN):
        finished = subprocess.run(["taskkill", "/IM", image, "/T", "/F"], capture_output=True, text=True, timeout=60)
        if "SUCCESS" in finished.stdout.upper():
            stopped.append(image)
    print(f"stopped after the check: {stopped or 'nothing was running'}")
    return stopped


def first_run_page(out: Path, exe: Path | None = None) -> tuple[str, int, str]:
    """The URL a direct launch prints, and the page it answers with while still up.

    Returns (url, status, body). An empty url means no launch named one, and the
    body carries the sentence to print. The client is stopped before this returns,
    so nothing is left running past the check's own end.

    `exe` is the client to launch: the installed one by default, or the copy a person
    would unzip when the check is run against a build (`--exe`).
    """
    if exe is None:
        exe = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Drishti" / CLIENT
    if not exe.is_file():
        return "", 0, f"the client to check is not at {exe}"
    log = out / "client-direct.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    if log.is_file():
        log.unlink()
    # Longer than the whole poll below, so the page is still being served when the
    # fetch runs. The number is the client's own lifetime flag, not a sleep.
    lifetime = 45
    running = subprocess.Popen([str(exe), "--log", str(log), "--seconds", str(lifetime)])
    try:
        url = ""
        deadline = time.monotonic() + 30.0
        while time.monotonic() < deadline:
            if log.is_file():
                for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
                    if "first-run page:" in line and "127.0.0.1" in line:
                        url = line.split("first-run page:", 1)[1].strip()
                        break
            if url or running.poll() is not None:
                break
            time.sleep(0.5)
        if log.is_file():
            lines = log.read_text(encoding="utf-8", errors="replace").strip().splitlines()
            for line in lines[-8:]:
                print(f"  client: {line}")
        if not url:
            if running.poll() is not None:
                return "", 0, f"the direct launch exited {running.returncode} and named no first-run URL on 127.0.0.1"
            return "", 0, "no direct launch named a first-run URL on 127.0.0.1 in 30 s"
        # The socket is bound before the line is written, but a refusal here is still
        # worth one retry rather than a verdict.
        status, body = 0, "not asked"
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            status, body = fetch(url)
            if status == 200:
                break
            time.sleep(1.0)
        return url, status, body
    finally:
        if running.poll() is None:
            subprocess.run(["taskkill", "/PID", str(running.pid), "/F"], capture_output=True, timeout=30)
            running.wait(timeout=30)


def check_installed(out: Path, timeout: float) -> int:
    """The four things a person meets, in the order they meet them."""
    entry = shortcut()
    print(f"shortcut: {entry}")
    browsers_before = browser_pids()
    grab(out / "0-before.png")
    os.startfile(str(entry))  # type: ignore[attr-defined]  # what Explorer does with a double-click

    # Wait for the process a person would see. The listening sockets are printed for
    # the record and are not asserted: netstat's rows are the runner's business, and
    # the proof that the page is really being served is the fetch further down, which
    # is a request to the URL the client itself printed.
    deadline = time.monotonic() + timeout
    pid = ""
    while time.monotonic() < deadline:
        pid = client_pid()
        if pid:
            break
        time.sleep(1.0)
    time.sleep(1.5)
    grab(out / "1-after.png")

    boxes = error_boxes(client_pids())
    started = browser_started(browsers_before)
    print(f"browsers opened by the click: {started or 'none'}")

    if not pid:
        print(f"FAIL: no {CLIENT} was running {timeout:.0f} s after the shortcut was launched")
        first_run_url(out)
        return 1
    if boxes:
        print(f"FAIL: a message box is on screen: {boxes}")
        first_run_url(out)
        return 1
    print(f"the client is running (pid {pid}); listening rows for it: {listening(pid) or 'none seen by netstat'}")

    # The direct launch below is a *second* client on the same machine, and the client
    # now refuses a second instance on purpose (the single-instance guard). So the one
    # the shortcut started is stopped first, and the check says so - a check that wants
    # a second client has to make room for it, or it is testing the guard by accident.
    stopped = subprocess.run(["taskkill", "/PID", pid, "/T", "/F"], capture_output=True, text=True, timeout=60)
    print(f"stopped the shortcut's client (pid {pid}): {'yes' if stopped.returncode == 0 else 'no'}")
    time.sleep(1.0)

    url, status, body = first_run_page(out)
    if not url:
        print(f"FAIL: {body}")
        return 1
    print(f"first-run page: {url}")
    if status != 200:
        print(f"FAIL: {url} answered {status or 'nothing'}: {body[:200]}")
        return 1
    if PAGE_MARKER.lower() not in body.lower():
        print(f"FAIL: {url} answered 200 but the page does not carry {PAGE_MARKER!r}: {body[:200]}")
        return 1
    print(f"PASS: the shortcut leaves a client running, no error box is on screen, and the first-run page answers 200 with {PAGE_MARKER!r} in it")
    print(f"screenshots: {out / '0-before.png'} and {out / '1-after.png'}")
    return 0


def check_exe(exe: Path, out: Path, timeout: float) -> int:
    """The same facts for a client that was built and not installed.

    The installed check proves the Start menu shortcut; this proves the binary itself,
    because the same exe is what a person who unzips the download double-clicks. It is
    launched with no arguments at all - the shortcut's launch without an installer -
    and judged on the three things a person meets: it is still running, no error box of
    ours is on screen, and the first-run page answers.

    What must not be asserted here is anything about the machine. A bare launch needs a
    brain at the address it was built with, so the step that calls this starts one; with
    no brain the client is right to say so, and that would be a fact about the runner.

    A windowed build has no stdout, so the URL it serves cannot be read from a bare
    launch. The page is fetched from a second launch of the same binary with --log, the
    way the installed check does it, and the marker for this run is not written by
    either launch: the page is not finished and neither launch says it is.
    """
    if not exe.is_file():
        print(f"FAIL: there is no client to launch at {exe}")
        return 1
    print(f"client: {exe}")
    grab(out / "0-before.png")
    running = subprocess.Popen([str(exe)])  # no arguments at all: what a double-click does
    try:
        time.sleep(timeout)
        grab(out / "1-after.png")
        # The handle, not the image name: a client left running from another step would
        # make any launch look alive, and a onefile bootloader that exits takes its child
        # with it. The image name is still read for the error box, which needs the pids.
        alive = running.poll() is None
        boxes = error_boxes(client_pids())
        if not alive:
            print(f"FAIL: a bare launch exited within {timeout:.0f} s and no client is running")
            return 1
        if boxes:
            print(f"FAIL: a message box is on screen: {boxes}")
            return 1
        print(f"the client is still running {timeout:.0f} s after a bare launch, with no message box")
    finally:
        for pid in client_pids():
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=60)
    url, status, body = first_run_page(out, exe)
    if not url:
        print(f"FAIL: {body}")
        return 1
    print(f"first-run page: {url}")
    if status != 200:
        print(f"FAIL: {url} answered {status or 'nothing'}: {body[:200]}")
        return 1
    if PAGE_MARKER.lower() not in body.lower():
        print(f"FAIL: {url} answered 200 but the page does not carry {PAGE_MARKER!r}: {body[:200]}")
        return 1
    print(f"PASS: a bare launch leaves a client running, shows no error box, and the first-run page answers 200 with {PAGE_MARKER!r} in it")
    print(f"screenshots: {out / '0-before.png'} and {out / '1-after.png'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="installed-start", help="folder for the screenshots")
    parser.add_argument("--timeout", type=float, default=60.0, help="how long to wait for the server")
    parser.add_argument(
        "--exe",
        default="",
        help="check this client instead of the installed shortcut: launched with no arguments",
    )
    args = parser.parse_args(argv)
    if sys.platform != "win32":
        print("SKIP: the shortcut, the window enumeration and the screen grab are Windows")
        return 0
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    try:
        if args.exe:
            # The wait is short on purpose: a launch that is going to die of a refusal
            # dies in the first second, and a check that waits a minute to notice costs
            # a minute of every run.
            return check_exe(Path(args.exe), out, min(args.timeout, 8.0))
        return check_installed(out, args.timeout)
    finally:
        stop_installed()


if __name__ == "__main__":
    sys.exit(main())
