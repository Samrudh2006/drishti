"""Is the pill above the windows a person has open - and can that be proved?

Three things have been blamed for the pill not being painted over another window on a CI
runner, and no run so far has told them apart:

1. **there is no desktop to paint on.** Refuted already, and by the product's own check:
   `pill_clock_check.py` opens the real pill on the runner, grabs the whole screen twice a
   second apart, and fails unless the pictures differ where the clock is and are identical
   there with the clock frozen. It passes on the runner, which a machine with no compositor
   cannot do.
2. **`WS_EX_TOPMOST` is not enough when another window holds the foreground.** That is not
   how Windows behaves: the topmost band sits above every non-topmost window whatever holds
   the foreground. What does cover a topmost window is another topmost window raised after
   it, or a fullscreen exclusive app - so the question worth asking is which windows are
   above the pill, not which one has the focus.
3. **the picture was lying.** The pill excludes itself from every capture path
   (`WDA_EXCLUDEFROMCAPTURE`), so a screen grab shows whatever is behind it whether or not
   it is on top. `icon_entry_check` and `panel_toggle_check` do not lift that, so neither
   can see the pill at all.

So pixels alone cannot answer this, and z-order alone cannot say the pill is visible. This
check reads both, in one run, with a window that really is in front:

* it launches the installed client with `DRISHTI_PILL_CAPTURABLE=1`, which is the
  product's own evidence-only exception to the capture exclusion;
* it puts Notepad over the pill's rectangle and gives Notepad the focus;
* it reads the pill's extended style and walks the z-order from the pill upwards, which
  says whether any window above it is not itself topmost;
* it photographs the pill's rectangle, closes the client, photographs the same rectangle
  again, and requires the pixels to have changed - if the pill were behind Notepad both
  pictures would be Notepad, and this is the only part a picture can settle.

Exit 0 only when the style, the z-order and the pixels agree. Each failure is its own
sentence, because "not topmost", "topmost but under another topmost window" and "topmost
and painting nowhere" are three different defects with three different fixes.

Windows only: the window enumeration, the z-order walk, the focus and the grabs are Windows.
The judgements are pure and are tested on Linux in `tests/test_pill_stack_check.py`.
"""

from __future__ import annotations

import argparse
import ctypes
import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterable
from ctypes import wintypes
from pathlib import Path
from typing import Any

CLIENT = "drishti-client.exe"
PILL_CLASS = "DrishtiPillWindow"
NOTEPAD_CLASS = "Notepad"
# How long the icon gets to appear, and how long Notepad gets to come up.
APPEAR_S = 60.0
NOTEPAD_S = 15.0
# How much of the pill's own rectangle must change when the pill goes away. A caret or a
# clock tick is a handful of pixels; the pill is thousands, so a tenth is generous and
# still cannot be reached by something else on the desktop.
CHANGED_MIN = 0.10
# A pixel counts as changed above this difference in any channel, so JPEG-free screen
# grabs that differ by a rounding error do not read as a change.
PIXEL_DELTA = 16

GWL_EXSTYLE = -20
GW_HWNDPREV = 3
WS_EX_TOPMOST = 0x00000008
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
# A z-order walk that never ends is a bug in the walk, not a desktop 400 windows deep.
MAX_ABOVE = 400


def is_topmost(exstyle: int) -> bool:
    """Whether an extended window style says this window is in the topmost band."""
    return bool(int(exstyle) & WS_EX_TOPMOST)


def covering(above: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """The windows above the pill that can actually hide it.

    A window above it in the z-order hides it when it is visible and is not itself
    topmost - a topmost window above a topmost window is the other topmost case, and the
    caller is told about it separately rather than counted as a cover.
    """
    return [window for window in above if window.get("visible") and not window.get("topmost")]


def judgement(topmost: bool, above: list[dict[str, Any]], changed: float) -> tuple[bool, str]:
    """The whole verdict, from the three facts, in one sentence.

    Pure on purpose: the three defects have three different fixes, and which one this run
    found is the only thing anybody needs from it.
    """
    if not topmost:
        return False, "the pill's window is not topmost, so nothing keeps it above a browser"
    hidden = covering(above)
    if hidden:
        names = ", ".join(f"{window.get('class') or '?'} (hwnd {window.get('hwnd')})" for window in hidden[:5])
        return False, f"the pill is topmost but {len(hidden)} non-topmost window(s) are above it: {names}"
    if changed < CHANGED_MIN:
        return (
            False,
            f"the pill is topmost and nothing covers it, but only {changed:.1%} of its own rectangle "
            "changed when it went away, so its pixels are not on the screen it claims",
        )
    return True, (
        f"the pill is topmost, no non-topmost window is above it, and {changed:.1%} of its own "
        "rectangle changed when it went away: it is painted over the window in front"
    )


def changed_fraction(before: Any, after: Any, *, delta: int = PIXEL_DELTA) -> float:
    """How much of a rectangle changed between two grabs, as a fraction of its pixels.

    Two pictures of the same rectangle with the pill in front of one of them and gone from
    the other. A pixel counts as changed when any channel moved by more than `delta`, which
    is above the rounding a screen grab can pick up on a still desktop.
    """
    from PIL import ImageChops

    if before.size != after.size:
        raise ValueError(f"the two grabs are different sizes: {before.size} and {after.size}")
    difference = ImageChops.difference(before.convert("RGB"), after.convert("RGB")).convert("L")
    changed = sum(count for value, count in enumerate(difference.histogram()) if value > delta)
    total = before.size[0] * before.size[1]
    return changed / total if total else 0.0


# -- the Windows half ------------------------------------------------------


def pill_windows() -> list[tuple[int, str]]:
    """Every visible top-level window whose class is the pill's."""
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    found: list[tuple[int, str]] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)  # type: ignore[misc]
    def each(hwnd: int, _param: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        buffer = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, buffer, 256)
        if buffer.value.startswith(PILL_CLASS):
            found.append((int(hwnd), buffer.value))
        return True

    user32.EnumWindows(each, 0)
    return found


def rect_of(hwnd: int) -> tuple[int, int, int, int] | None:
    """A window's rectangle as (left, top, width, height), or None when it cannot be read."""
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    box = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(box)):
        return None
    width, height = int(box.right - box.left), int(box.bottom - box.top)
    if width <= 0 or height <= 0:
        return None
    return int(box.left), int(box.top), width, height


def facts(hwnd: int) -> tuple[bool, list[dict[str, Any]]]:
    """The pill's own style, and every window above it in the z-order."""
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    style = int(user32.GetWindowLongW(hwnd, GWL_EXSTYLE))
    above: list[dict[str, Any]] = []
    current = hwnd
    for _ in range(MAX_ABOVE):
        current = int(user32.GetWindow(current, GW_HWNDPREV) or 0)
        if not current:
            break
        buffer = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(current, buffer, 256)
        above.append(
            {
                "hwnd": current,
                "class": buffer.value,
                "visible": bool(user32.IsWindowVisible(current)),
                "topmost": is_topmost(int(user32.GetWindowLongW(current, GWL_EXSTYLE))),
            }
        )
    return is_topmost(style), above


def grab(rect: tuple[int, int, int, int]) -> Any:
    from PIL import ImageGrab

    left, top, width, height = rect
    return ImageGrab.grab(bbox=(left, top, left + width, top + height))


def notepad_windows() -> list[int]:
    """Every visible top-level window whose class is Notepad's."""
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    found: list[int] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)  # type: ignore[misc]
    def each(candidate: int, _param: int) -> bool:
        buffer = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(candidate, buffer, 256)
        if buffer.value == NOTEPAD_CLASS and user32.IsWindowVisible(candidate):
            found.append(int(candidate))
        return True

    user32.EnumWindows(each, 0)
    return found


def notepad_over(rect: tuple[int, int, int, int], timeout: float = NOTEPAD_S) -> int:
    """Start Notepad, put it over the pill's rectangle, and give it the focus.

    A window in front is the case a person is in. Notepad rather than a synthetic window
    because it is the app this suite already drives, and because its white page makes a
    pill behind it unmistakable in a picture.
    """
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    subprocess.Popen(["notepad.exe"])  # noqa: S603,S607 - a fixed name, the app the suite drives
    left, top, width, height = rect
    deadline = time.monotonic() + timeout
    hwnd = 0
    while time.monotonic() < deadline:
        time.sleep(0.25)
        found = notepad_windows()
        if found:
            hwnd = found[0]
            break
    if not hwnd:
        return 0
    # A margin, so the pill's rectangle is inside Notepad rather than on its edge.
    margin = 40
    user32.SetWindowPos(
        hwnd, 0, left - margin, top - margin, width + margin * 2, height + margin * 2, SWP_NOACTIVATE | SWP_SHOWWINDOW
    )
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.8)  # let it paint and take the foreground
    return hwnd


def wait_for(predicate: Callable[[], Any], timeout: float, interval: float = 0.25) -> Any:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        answer = predicate()
        if answer:
            return answer
        time.sleep(interval)
    return None


def stop(image: str) -> None:
    subprocess.run(["taskkill", "/IM", image, "/T", "/F"], capture_output=True, timeout=60)


def check(exe: Path, out: Path) -> int:
    out.mkdir(parents=True, exist_ok=True)
    if not exe.is_file():
        print(f"FAIL: there is no client at {exe}")
        return 1
    state = out / "state"
    state.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "DRISHTI_STATE_DIR": str(state), "DRISHTI_PILL_CAPTURABLE": "1"}
    running = subprocess.Popen([str(exe)], env=env)  # noqa: S603 - the path was checked above
    other = 0
    try:
        shown = wait_for(pill_windows, APPEAR_S)
        if not shown:
            print(f"FAIL: no {PILL_CLASS} window appeared within {APPEAR_S:.0f} s")
            return 1
        hwnd, klass = shown[0]
        rect = rect_of(hwnd)
        if rect is None:
            print(f"FAIL: the pill window {hwnd} is there but its rectangle cannot be read")
            return 1
        print(f"the pill is on screen: {klass} (hwnd {hwnd}, rect {rect})")
        other = notepad_over(rect)
        if not other:
            print("FAIL: notepad could not be started, so no window was ever in front")
            return 1
        # Whether Notepad really holds the foreground is a separate fact from where it
        # sits, and Windows refuses the call from a process that is not in front. The
        # z-order answer below holds either way; only the focus half of the case is lost,
        # and a run that lost it says so rather than quietly proving the easier thing.
        front = int(ctypes.windll.user32.GetForegroundWindow() or 0)  # type: ignore[attr-defined]
        if front == other:
            print("notepad holds the foreground, so the pill has to stay above the app in front")
        else:
            print(f"note: the foreground is hwnd {front}, not notepad ({other}); the z-order is still read")
        topmost, above = facts(hwnd)
        print(f"the pill's extended style says topmost: {topmost}")
        print(f"windows above it in the z-order: {len(above)}")
        for window in above[:10]:
            print(
                f"  hwnd {window['hwnd']} class {window['class']!r} "
                f"visible {window['visible']} topmost {window['topmost']}"
            )
        before = grab(rect)
        before.save(out / "pill-in-front.png")
        stop(CLIENT)
        wait_for(lambda: running.poll() is not None, 20.0)
        # The window has to be gone before the second picture, or it is a picture of the
        # same thing: the client is asked to stop, and its window is waited for.
        wait_for(lambda: not pill_windows(), 10.0)
        after = grab(rect)
        after.save(out / "pill-gone.png")
        changed = changed_fraction(before, after)
        print(f"the pill's own rectangle changed by {changed:.1%} when the pill went away")
        ok, sentence = judgement(topmost, above, changed)
        print(("PASS: " if ok else "FAIL: ") + sentence)
        return 0 if ok else 1
    finally:
        if other:
            subprocess.run(["taskkill", "/IM", "notepad.exe", "/F"], capture_output=True, timeout=30)
        stop(CLIENT)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", default=f"dist/{CLIENT}", help="the packaged client to launch")
    parser.add_argument("--out", default="pill-stack", help="folder for the two pictures")
    args = parser.parse_args(argv)
    if sys.platform != "win32":
        print("SKIP: the pill is a Windows window; nothing to check here")
        return 0
    return check(Path(args.exe), Path(args.out))


if __name__ == "__main__":
    sys.exit(main())
