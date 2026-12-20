"""Draw a figure in a real paint app, on a real desktop, and check the ink.

What this is for: his ask was "paint open CHESI oka donkey image veyyi ante em
chestadi" - open Paint and put a donkey on the canvas. The decision (which figure,
which rectangle, which lines) is `src/drishti/paint.py`. This script is the proof
that the decision reaches a real canvas: it starts the paint app, finds the page in
the captured pixels, posts the drawing as real pointer input through the platform's
own backend, and then reads the page again to see what ink landed.

    python scripts/ci/paint_donkey.py --report paint-donkey-report.txt

It runs on a windows-latest runner against MS Paint (`mspaint`) and on an X11
session against `xpaint`, because both are paint apps a person can see and neither
is our own canvas: a drawing on our own overlay would prove nothing about a foreign
window. The captures it keeps are the screen as it was, unmodified, plus one copy
with the planned strokes drawn over the result so a reader can see both at once.

Exit code is 0 only when every check passed. Each check prints PASS or FAIL with
what it observed, so a red run says which one and why.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from drishti import paint  # noqa: E402  (after the path is set)

# How long to give the app to put a page on screen. Paint starts in about a second
# on a runner and slower on a cold profile; past this it is not starting at all and
# the report should say so rather than wait out the job's timeout.
WAIT_S = 40.0

# What the app is called where, and how it is asked for a page. `xpaint` takes the
# file to open, so the X11 run hands it a white page: its own new canvas is black,
# and a black brush on a black page would be an honest nothing.
APPS = {
    "win32": "mspaint",
    "linux": "xpaint",
}


def grab(xdisplay: str | None = None) -> Any:
    """The screen as it is now."""
    from PIL import ImageGrab

    return ImageGrab.grab(xdisplay=xdisplay)


def start(app: str, page: Path | None) -> subprocess.Popen[bytes] | None:
    """Start the paint app, and return its handle when there is one to watch.

    On Windows the paint app is often an App Execution Alias, which CreateProcess
    does not resolve - only the shell does - so the shell starts it and there is no
    child to watch. The page is then found by looking at the screen rather than by
    asking the process whether it is still alive, which is what the wait below does
    anyway.
    """
    exe = shutil.which(app)
    if exe is None and sys.platform == "win32":
        subprocess.Popen(f'start "" "{app}"', shell=True)
        return None
    argv = [exe or app]
    if page is not None:
        argv.append(str(page))
    return subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# The paint window's size is the app's decision, and it decides the page's size: two runs
# of this script on the same 1920x1080 runner found a 1152x648 page in one and a 1520x709
# page in the other, and a check whose numbers move with the window is a check whose
# numbers cannot be compared between two runs. So the window is asked for one size before
# anything is measured. When it cannot be asked, the plan follows whatever page the app
# opened, which is right, and the report says the size was not pinned.
PINNED_WINDOW = (1400, 950)
# Paint's window class. The title changes with the document; the class does not.
PAINT_WINDOW_CLASS = "MSPaintApp"


def pin_window(size: tuple[int, int] = PINNED_WINDOW) -> bool:
    """Ask the paint window for one size. False when this cannot be done here.

    A False is not a failure: the plan is made on the page that is there, so a run that
    could not pin still checks the drawing. What it cannot do is produce numbers another
    run can be compared against, and the report says which happened.
    """
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.FindWindowW.restype = wintypes.HWND
    user32.FindWindowW.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR)
    user32.SetWindowPos.restype = wintypes.BOOL
    user32.SetWindowPos.argtypes = (
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    )
    hwnd = user32.FindWindowW(PAINT_WINDOW_CLASS, None)
    if not hwnd:
        return False
    # A maximised window ignores a resize, so it is restored first.
    user32.ShowWindow(hwnd, 9)
    placed = user32.SetWindowPos(hwnd, None, 0, 0, size[0], size[1], 0x0004 | 0x0040)
    if not placed:
        return False
    # The app relayouts its canvas on its own thread: measuring before that is measuring
    # the size it is leaving.
    time.sleep(0.5)
    return True


def white_page(path: Path, size: tuple[int, int]) -> Path:
    """A blank page to open, for an app whose own new canvas is not white."""
    from PIL import Image

    Image.new("RGB", size, "white").save(path)
    return path


def wait_for_page(proc: subprocess.Popen[bytes] | None, xdisplay: str | None, seconds: float = WAIT_S) -> Any:
    """The first capture that has a page in it, or the last one taken.

    A page is what `paint.canvas` finds: the biggest flat region in the picture. The
    capture is taken before the app has painted anything, which has no page in it, so
    this waits rather than capturing once and calling a slow start a failure.
    """
    deadline = time.monotonic() + seconds
    image = None
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None:
            raise SystemExit(f"the paint app exited with {proc.returncode} before showing a page")
        image = grab(xdisplay)
        rect = paint.canvas(image)
        # A page does not fill the whole capture: the app has a title bar, a toolbar
        # or a status bar around it. A capture that is one flat colour everywhere is
        # the desktop before the app painted, and taking it for a page would put the
        # drawing on the wallpaper.
        if rect is not None and rect.w * rect.h < 0.95 * image.width * image.height:
            return image
        time.sleep(0.5)
    return image


async def post(lines: list[str], size: tuple[int, int]) -> list[str]:
    """Post the drawing's lines as real input, and return the errors that came back."""
    from drishti.act.backend import live_backend
    from drishti.act.executor import Executor
    from drishti.clock import SessionClock
    from drishti.engine.commands import Command, parse_line
    from drishti.engine.types import Frame

    width, height = size
    # A frame with no display geometry maps a screenshot pixel to a point one for
    # one, which is what a capture of the whole screen is: the coordinates the plan
    # was made in are the coordinates the pointer is moved to.
    frame = Frame(jpeg=b"", width=width, height=height, t=0.0)
    executor = Executor(live_backend(), SessionClock(), live=True)
    errors: list[str] = []
    for line in lines:
        parsed = parse_line(line, width=width, height=height)
        if not isinstance(parsed, Command):
            errors.append(f"{line}: {parsed}")
            continue
        result = await executor.execute(parsed, frame)
        if result.error:
            errors.append(f"{line}: {result.error}")
    return errors


def keep(before: Any, after: Any, drawing: paint.Drawing, report: paint.Painted, out: Path) -> list[Path]:
    """The captures a reader can check for themselves, and the planned lines over one."""
    from PIL import ImageDraw

    out.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, image in (("before", before), ("after", after)):
        path = out / f"paint-{name}.png"
        image.save(path)
        paths.append(path)
    crop = after.crop((drawing.canvas.x, drawing.canvas.y, drawing.canvas.right, drawing.canvas.bottom))
    path = out / "paint-canvas.png"
    crop.save(path)
    paths.append(path)
    overlay = after.copy()
    draw = ImageDraw.Draw(overlay)
    for stroke in drawing.strokes:
        draw.line([(x, y) for x, y in stroke], fill=(220, 30, 30), width=1)
    if report.box is not None:
        draw.rectangle(
            (report.box.x, report.box.y, report.box.right, report.box.bottom), outline=(30, 90, 220), width=1
        )
    path = out / "paint-planned.png"
    overlay.save(path)
    paths.append(path)
    return paths


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="draw a figure in a real paint app and check the ink")
    parser.add_argument("--subject", default="donkey", help="what to draw (see drishti.paint.FIGURES)")
    parser.add_argument("--app", default=APPS.get(sys.platform, "xpaint"), help="the paint app to draw in")
    parser.add_argument("--out", default="paint-donkey", help="folder for the captures")
    parser.add_argument("--report", default="paint-donkey-report.txt", help="where to write the report")
    parser.add_argument("--wait", type=float, default=WAIT_S, help="seconds to wait for a page")
    parser.add_argument("--dry-run", action="store_true", help="plan the drawing and print the lines, posting nothing")
    args = parser.parse_args(argv)

    figure = paint.BY_NAME.get(args.subject) or paint.subject(args.subject)
    if figure is None:
        print(f"FAIL no figure for {args.subject!r}; this knows {', '.join(paint.BY_NAME)}")
        return 2

    if sys.platform == "win32":
        # DPI first, before the first capture: a process that is not DPI aware is
        # given a scaled picture while SendInput moves the pointer in physical
        # pixels, and the drawing lands somewhere else on a scaled display.
        from drishti._win32 import ensure_dpi_aware

        ensure_dpi_aware()
    xdisplay = os.environ.get("DISPLAY") if sys.platform.startswith("linux") else None
    Path(args.out).mkdir(parents=True, exist_ok=True)
    page = None
    if args.app == "xpaint":
        page = white_page(Path(args.out) / "page.png", (900, 700))
    proc = None if args.dry_run else start(args.app, page)
    pinned = False if args.dry_run else pin_window()
    before = grab(xdisplay) if args.dry_run else wait_for_page(proc, xdisplay, args.wait)
    rect = paint.canvas(before)
    if rect is None:
        print("FAIL no page found in the capture: the paint app is not showing a canvas")
        if proc is not None:
            proc.terminate()
        return 1
    drawing = paint.plan(figure, rect)
    lines = drawing.commands()
    if pinned:
        print(f"PASS the paint window is pinned at {PINNED_WINDOW[0]}x{PINNED_WINDOW[1]}")
    else:
        print("NOTE the paint window could not be pinned: the page is whatever size the app opened with")
    print(f"PASS page found at {rect.x},{rect.y} {rect.w}x{rect.h} in a {before.width}x{before.height} capture")
    print(f"PASS a {drawing.subject} planned: {drawing.segments} strokes, {len(lines)} lines")

    if args.dry_run:
        print("\n".join(lines))
        return 0

    started = time.monotonic()
    errors = asyncio.run(post(lines, (before.width, before.height)))
    posted = time.monotonic() - started
    print(f"{'PASS' if not errors else 'FAIL'} the lines were posted in {posted:.1f}s ({len(errors)} errors)")
    for line in errors[:10]:
        print(f"      {line}")
    # The app paints on its own clock: a capture taken in the same millisecond as the
    # last release can miss the final stroke.
    time.sleep(0.6)
    after = grab(xdisplay)
    report = paint.verify(before, after, drawing)
    print(f"{'PASS' if report.ok else 'FAIL'} {report.reason}")
    # A check that cannot fail is not a check: the same capture twice has to be
    # refused, or a green verdict below says nothing about the drawing.
    unchanged = paint.verify(before, before, drawing)
    print(f"{'PASS' if not unchanged.ok else 'FAIL'} the same check refuses an unchanged screen ({unchanged.reason})")
    print(
        f"      {report.drawn}/{report.segments} strokes have ink on them, {report.ink} ink pixels, "
        f"ink box {report.box.as_tuple() if report.box else None} against a planned {report.wanted.as_tuple()}, "
        f"{report.stray} pixels of ink outside the figure"
    )
    # The two numbers a wrong-place run needs side by side, in the units the plan
    # and the capture already use: one line, so a failure reads as "planned
    # (604,176,708,718), measured (199,118,1517,841)" instead of two logs lined
    # up by hand. stderr, like the brain's ink line, so it never lands in a report.
    print(
        f"ink: planned {report.wanted.as_tuple()}, measured {report.box.as_tuple() if report.box else None}",
        file=sys.stderr,
        flush=True,
    )
    if report.missing:
        print(f"      strokes with no ink: {list(report.missing)}")
    paths = keep(before, after, drawing, report, Path(args.out))
    text = [
        f"paint: {args.app} on {sys.platform}",
        f"subject: {drawing.subject}",
        f"page: {rect.as_tuple()} in a {before.width}x{before.height} capture",
        "window pinned: " + (f"yes at {PINNED_WINDOW[0]}x{PINNED_WINDOW[1]}" if pinned else "no - the page size is the app's"),
        f"strokes: {drawing.segments} in {len(lines)} lines, posted in {posted:.1f}s",
        f"posted errors: {len(errors)}",
        *(f"  {line}" for line in errors[:20]),
        f"verdict: {'PASS' if report.ok else 'FAIL'} - {report.reason}",
        f"an unchanged screen is refused: {'yes' if not unchanged.ok else 'NO - the check cannot fail'}",
        f"strokes with ink: {report.drawn}/{report.segments}",
        f"ink pixels: {report.ink}",
        f"ink outside the figure: {report.stray}",
        f"ink box: {report.box.as_tuple() if report.box else None}",
        f"planned box: {report.wanted.as_tuple()}",
        "captures: " + ", ".join(str(p) for p in paths),
    ]
    Path(args.report).write_text("\n".join(text) + "\n")
    print("\n".join(text))
    if proc is not None:
        proc.terminate()
    return 0 if report.ok and not errors and not unchanged.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
