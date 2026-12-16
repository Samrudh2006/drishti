"""The page's frames, from one real run on a real Windows desktop.

Each frame is a full-desktop capture, taken while a real session ran: the pill is
our own indicator window on that desktop, the windows are real windows, and the
text in them is there because the product typed it.

This script only runs on Windows, because it drives a real screen. It reuses the
capture, pill and brain helpers from windows_engine_session.py, which is the
script the engine matrix already runs.

What each frame is meant to show, and what it cannot show, is written into the
report this script prints. A frame whose pill state was forced rather than
produced by a task is named as forced: the picture must not claim more than the
run did.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import asyncio
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import windows_engine_session as base  # noqa: E402 - the CI script next door

# One line per task. The brain replays the plan from its first line for every
# task it makes, so a plan that names two steps runs both twice when one
# utterance becomes two tasks: the frames then show "open Notepad" twice, which
# reads as a broken product. Each utterance gets the one line it should run.
# Every plan ends with `done`: a plan that stops without it never finishes, so the
# brain keeps running the last line and types the sentence over itself. The last
# run typed it six times and stopped on max_turns.
OPEN_PLAN = 'open "Notepad"\ndone "opened it"\n'
TYPE_PLAN = 'type "release notes, first draft"\ndone "typed the first line"\n'
# A real page with real content on it: a blank white page is a real capture of
# nothing, and the hero frame is the first thing anyone sees.
SEARCH_URL = "https://en.wikipedia.org/wiki/Hyderabad"
SEARCH_PLAN = f'open "chrome {SEARCH_URL}"\ndone "opened the page in Chrome"\n'
FAIL_PLAN = 'open "nosuchapp.exe"\ndone "opened it"\n'


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


BROWSER_CLASSES = ("Chrome_WidgetWin_1", "MozillaWindowClass")


def _user32() -> Any:
    """user32 with the argument types set, so a 64-bit handle cannot overflow."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    return user32


def _window_callback(fn: Any) -> Any:
    import ctypes
    from ctypes import wintypes

    prototype = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)
    return prototype(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)(fn)


def _window_text(user32: Any, hwnd: Any) -> str:
    import ctypes

    length = int(user32.GetWindowTextLengthW(hwnd))
    if length <= 0:
        return ""
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, length + 1)
    return buffer.value


def hide_foreign_windows(keep: tuple[str, ...] = ()) -> list[str]:
    """Minimise every window this run did not open, before the shutter.

    A frame that shows the runner's own console advertises the machine that took
    the photo, which is the one thing a real capture must never do. Only the
    windows the product opened - and the pill - may be in frame.

    An empty keep list minimises nothing. A lookup that failed would otherwise
    empty the whole desktop, and an empty desktop is a frame that lies about the
    product: a bad frame is better than a false one.
    """
    words = [word for word in keep if word]
    if not words:
        return []
    user32 = _user32()
    sw_minimize = 6
    hidden: list[str] = []

    def callback(hwnd: Any, _param: Any) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        title = _window_text(user32, hwnd)
        if not title:
            return True
        if any(word.lower() in title.lower() for word in words):
            return True
        user32.ShowWindow(hwnd, sw_minimize)
        hidden.append(title)
        return True

    user32.EnumWindows(_window_callback(callback), 0)
    return hidden


def browser_window(timeout: float = 20.0) -> str:
    """The title of the browser window that is on screen, found by window class.

    The actor's title lookup runs once, three seconds after the launch, and a
    browser can appear later than that: Chrome starts, hands off to an existing
    process, and paints after. So the window is found the way Windows names it,
    by the class Chrome and Edge both register, and the search is allowed to take
    longer than one look.
    """
    user32 = _user32()
    deadline = time.time() + timeout
    while time.time() < deadline:
        found: list[str] = []

        def callback(hwnd: Any, _param: Any) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            import ctypes

            buffer = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, buffer, 256)
            if buffer.value not in BROWSER_CLASSES:
                return True
            title = _window_text(user32, hwnd)
            if title:
                found.append(title)
            return True

        user32.EnumWindows(_window_callback(callback), 0)
        if found:
            return found[0]
        time.sleep(0.5)
    return ""


def capture(out: Path, name: str, keep: tuple[str, ...] = ()) -> dict[str, Any]:
    """Save the whole desktop, unmodified, and say whether it is a real picture."""
    hidden = hide_foreign_windows(keep)
    frame = base.capture_desktop(size=None)
    path = out / name
    saved = base.save_frame(frame, path)
    return {
        "file": name,
        "saved": bool(saved),
        "bytes": path.stat().st_size if path.exists() else 0,
        **({"minimised": hidden} if hidden else {}),
    }


class LivePill:
    """The pill on the desktop, painted from the session's own events.

    Its running step is a line the engine sent and its tick is the client's
    acknowledgement, so the frame shows what the task did. When the pill cannot be
    opened on this machine, every method is a no-op and the report says so.
    """

    def __init__(self) -> None:
        from drishti.pill.feed import PillFeed
        from drishti.pill.win import open_pill

        self.feed = PillFeed()
        self.window = open_pill()
        self.notes: list[str] = []
        if self.window is None:
            self.notes.append("the pill window could not be opened on this machine")

    def paint(self) -> None:
        if self.window is None:
            return
        from drishti.pill import draw

        try:
            self.window.show(draw.render(self.feed.model))
        except Exception as exc:  # a pill that will not paint must not end the run
            self.notes.append(f"paint failed: {type(exc).__name__}: {exc}")

    def watch(self, harness: Any, stop: threading.Event) -> None:
        """Repaint whenever the session sends a line or the client answers one."""
        seen_commands = 0
        seen_steps = 0
        seen_plans = 0
        while not stop.is_set():
            commands = harness.result.commands
            steps = harness.result.steps
            plans = harness.result.plans
            changed = False
            while seen_plans < len(plans):
                # A plan the engine showed before acting: the pill displays the
                # model's own steps, with nothing marked running yet.
                self.feed.plan_shown([str(item) for item in plans[seen_plans].get("steps") or []])
                seen_plans += 1
                changed = True
            while seen_commands < len(commands):
                self.feed.command(str(commands[seen_commands].get("line", "")))
                seen_commands += 1
                changed = True
            while seen_steps < len(steps):
                self.feed.result(bool(steps[seen_steps].get("ok")))
                seen_steps += 1
                changed = True
            if changed:
                self.paint()
            time.sleep(0.05)

    def close(self) -> None:
        if self.window is not None:
            try:
                self.window.close()
            except Exception:
                pass


def stop(proc: subprocess.Popen[bytes] | None, log: Any) -> None:
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
    if log is not None:
        log.close()


def element_tree_console(out: Path) -> dict[str, Any]:
    """Run the real element dump, then photograph its output in a real console.

    The command runs first and its own stdout is what the console shows: if the
    dump cannot read the tree (no uiautomation, no window), this frame is not
    evidence and says so instead of photographing an error.
    """
    out = out.resolve()
    dump = out / "tree.json"
    text = out / "elements.txt"
    run = subprocess.run(  # noqa: S603 - a fixed command with fixed arguments
        [sys.executable, "-m", "drishti", "elements", "--dump", str(dump), "--max-lines", "40"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    # The dump writes the tree and prints a one-line summary; the numbered
    # vocabulary the page is meant to show comes from reading that tree back.
    shown = subprocess.run(  # noqa: S603 - a fixed command with fixed arguments
        [sys.executable, "-m", "drishti", "elements", "--from-json", str(dump), "--max-lines", "40"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    text.write_text(
        (run.stdout or "") + (run.stderr or "") + "\n" + (shown.stdout or "") + (shown.stderr or ""), encoding="utf-8"
    )
    ok = (
        run.returncode == 0
        and shown.returncode == 0
        and dump.exists()
        and dump.stat().st_size > 0
        and bool((shown.stdout or "").strip())
    )
    shot: dict[str, Any] = {
        "file": "shot-06-element-tree.png",
        "window": "cmd.exe console showing the dump's own output",
        "ran": "drishti elements --dump on the live Windows UI tree, then its output shown in a console",
        "pill": "none: this frame is a console, not the pill",
        "real": "the console window is real and the text is the command's own output, not re-rendered by us",
        "exit": run.returncode,
    }
    if not ok:
        shot.update({"saved": False, "bytes": 0, "why": f"the element dump failed: {text.read_text()[:300]}"})
        return shot
    # A console of its own, made by CreateProcess rather than by `start`: start
    # re-parses the quoting, and the path it was handed came out as
    # "The filename, directory name, or volume label syntax is incorrect."
    # `type` and the path are separate arguments. As one string it contains a
    # space, so subprocess quotes the whole thing and the console is handed a
    # command line whose quotes are doubled - which Windows answers with "The
    # filename, directory name, or volume label syntax is incorrect."
    proc = subprocess.Popen(  # noqa: S603 - fixed command, fixed arguments
        ["cmd.exe", "/k", "type", str(text)],
        close_fds=True,
        cwd=str(ROOT),
        creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
    )
    time.sleep(6.0)
    shot.update(capture(out, "shot-06-element-tree.png", keep=("cmd.exe", "Administrator:")))
    proc.terminate()
    return shot


async def drive(
    url: str,
    plan_file: Path,
    utterances: tuple[str, ...],
    plans: tuple[str, ...],
    target: str,
    out: Path,
    live: Any,
) -> dict[str, Any]:
    from drishti.actor import actor_for_platform
    from drishti.harness import Harness

    actor = actor_for_platform(sys.platform)
    harness = Harness(url, mode="background", platform="windows", actor=actor, target_app=target)
    await harness.open()
    # The pill is painted from this session while it runs: a real step, a real tick.
    stop_watching = threading.Event()
    watcher = threading.Thread(target=live.watch, args=(harness, stop_watching), daemon=True)
    watcher.start()
    try:
        frame = base.capture_desktop()
        for _ in range(3):
            await harness.frame(frame, changed_rect=[0, 0, harness.size[0], harness.size[1]])
            await asyncio.sleep(0.3)
        for index, utterance in enumerate(utterances):
            write(plan_file, plans[index])
            before = len(harness.result.tasks)
            await harness.say(utterance)
            await harness.pump(
                seconds=60.0,
                stop_when=lambda res, before=before: len(res.tasks) > before and base.settled(res),
            )
        await asyncio.sleep(1.0)
        result = harness.result
        return {
            "states": result.states,
            "lines": [str(command.get("line", "")) for command in result.commands],
            "steps": result.steps,
            "errors": list(result.errors),
            "window": getattr(actor, "title", ""),
            "window_text": actor.read_text() if actor is not None else None,
            "notes": list(getattr(actor, "notes", []) or []),
        }
    finally:
        stop_watching.set()
        watcher.join(timeout=5)
        await harness.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="the page's frames from one real Windows run")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--out", default="frames-page")
    args = parser.parse_args(argv)

    if sys.platform != "win32":
        print("this script drives a real Windows desktop; it does nothing anywhere else")
        return 2

    # Evidence only: the pill keeps itself out of every capture path in use, and
    # a frame that is meant to show the product's own interface has to be the
    # one exception. Nothing else sets this.
    os.environ["DRISHTI_PILL_CAPTURABLE"] = "1"
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    report: list[str] = []
    shots: list[dict[str, Any]] = []
    plan_file = write(out / "plan.txt", OPEN_PLAN)
    brain, brain_log = base.start_brain(args.port, out / "brain.log", plan_file)
    live = LivePill()
    ok = True
    try:
        address = base.wait_for_port(args.port, brain)
        if address is None:
            print("FAIL: the brain never accepted a connection")
            return 1
        url = base.brain_url(out / "brain.log", address, args.port)

        typed = asyncio.run(
            drive(
                url,
                plan_file,
                ("open Notepad", "type release notes, first draft"),
                (OPEN_PLAN, TYPE_PLAN),
                "Notepad",
                out,
                live,
            )
        )
        report.append(f"typing: {typed}")
        shots.append(
            {
                **capture(out, "shot-01-notepad-typing.png", keep=(typed["window"], "Drishti")),
                "ran": "open Notepad, type a real line",
                "window": typed["window"],
            }
        )
        typed_shot = shots[-1]
        if not typed["window"] or "release notes" not in str(typed.get("window_text") or ""):
            typed_shot["why"] = (
                f"Notepad does not hold the typed line: window={typed['window']!r} text={typed.get('window_text')!r}"
            )

        searched = asyncio.run(drive(url, plan_file, (f"open chrome {SEARCH_URL}",), (SEARCH_PLAN,), "chrome", out, live))
        # The actor looks for the window once, three seconds in, and a browser can
        # appear after that. Find it the way Windows names it before the shutter,
        # or the frame is of whatever happened to be on the desktop.
        if not searched["window"]:
            late = browser_window()
            if late:
                searched["window"] = late
                searched["notes"].append(f"window found by class after the drive: {late!r}")
        report.append(f"searching: {searched}")
        hero = capture(out, "shot-05-hero.png", keep=(searched["window"], "Drishti"))
        hero.update(
            {
                "ran": f"open chrome {SEARCH_URL}",
                "window": searched["window"],
                "pill": f"running step from the task's own line: {live.feed.running_step()!r}; ticked: {live.feed.ticked()}",
            }
        )
        # A frame of the wrong desktop is worse than no frame: the browser drive
        # must have opened a window and finished, or this picture is not the page.
        if not searched["window"] or "done" not in [state for _, state in searched["states"]]:
            hero["why"] = (
                f"the browser drive opened no window or did not finish: {searched['states']} {searched['notes']}"
            )
        shots.append(hero)

        failed = asyncio.run(drive(url, plan_file, ("open nosuchapp.exe",), (FAIL_PLAN,), "Notepad", out, live))
        report.append(f"failure: {failed}")
        # The pill's error state, with the reason the run actually failed.
        reason = " ".join(str(item.get("message", "")) for item in failed["errors"]).strip()
        live.feed.failed(reason or "the run failed")
        live.paint()
        time.sleep(0.5)
        error_shot = capture(out, "shot-04-pill-error.png", keep=(failed["window"], "Drishti"))
        error_shot.update(
            {
                "ran": "open nosuchapp.exe, which is not on this machine: the failure is real, and the pill shows that failure's own words",
                "window": failed["window"],
            }
        )
        if not failed["errors"]:
            error_shot["why"] = "the run did not fail, so there is no error state to show"
        shots.append(error_shot)
    finally:
        live.close()

    stop(brain, brain_log)
    shots.append(element_tree_console(out))

    # No shot-02: it was the same desktop as the hero, and two names for one
    # picture is how a page ends up claiming four states it does not have.

    # No listening frame: its waveform would have to be drawn, because a runner
    # has no microphone. A drawn waveform on a page that shows real captures is
    # the one thing this run must not produce, so it is not produced at all. That
    # frame is recorded on a real laptop with a real microphone, or not shown.

    lines = ["# page frames", ""]
    for shot in shots:
        lines.append(f"- {shot.get('file')}: {shot.get('bytes', 0)} bytes, saved={shot.get('saved')}")
        for key in ("ran", "window", "pill", "real", "why", "exit"):
            if shot.get(key):
                lines.append(f"    {key}: {shot[key]}")
    lines.append("")
    lines.extend(report)
    (out / "report.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    missing = [shot["file"] for shot in shots if not shot.get("saved")]
    if missing:
        print(f"FAIL: frames that came out blank and must not be shipped: {missing}")
        ok = False
    why = [f"{shot['file']}: {shot['why']}" for shot in shots if shot.get("why")]
    if why:
        print("FAIL: frames that are not the picture they claim to be:")
        for line in why:
            print(f"  {line}")
        ok = False
    # Two names for one picture is how a page claims four states and shows one.
    hashes = {
        shot["file"]: hashlib.sha256((out / shot["file"]).read_bytes()).hexdigest()
        for shot in shots
        if (out / shot["file"]).exists()
    }
    seen: dict[str, str] = {}
    for name, digest in hashes.items():
        if digest in seen:
            print(f"FAIL: {name} is the same picture as {seen[digest]}")
            ok = False
        else:
            seen[digest] = name
    if live.window is None:
        print(f"FAIL: the pill never opened on this machine: {live.notes}")
        ok = False
    elif live.notes:
        print(f"FAIL: the pill could not paint: {live.notes}")
        ok = False
        ok = False
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
